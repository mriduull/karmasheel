"""Guarded road routing: cache, credit budget and duplicate protection for Geoapify.

The only intended way to the adapters ``geoapify_routing`` and ``geoapify_matrix``.
It knows nothing about consent: for the homes of workers, call ``commute_service`` instead.
For places that visitors enter, call ``browsing``.

A lookup has four steps. ``_begin`` reads the cache, claims the missing pairs and
reserves credits in one short transaction. ``_authorize`` allows the request, once,
if the reservation is still valid. The request is then sent outside any transaction.
``_finish`` stores the result and corrects the credits, also once. Every failure of
the database before the request means that nothing is sent. The policy, and what a
suspended process can still do, is explained in docs/GEOAPIFY_ROUTING.md.
"""

import hashlib
import hmac
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import Error, connection, transaction
from django.db.models import F, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from .geoapify_matrix import _refusal, find_matrix
from .geoapify_routing import (
    COORDINATE_DECIMALS, Coordinates, RouteStatus, TravelMode, _is_valid, _metres_between,
    _unavailable, find_route,
)
from .models import CachedRoute, CommuteUse, RouteClaim, RouteGate, RouteRequest

logger = logging.getLogger(__name__)

# Part of every cache key. Change it whenever the adapters ask for something else.
PROFILE = f"geoapify|1|balanced|free_flow|metric|{COORDINATE_DECIMALS}"
WINDOW = timedelta(hours=24)
KEEP_REQUESTS = timedelta(hours=48)
# Added to the timeout: loading certificates and looking up the name take longer.
LEASE_MARGIN_SECONDS = 30
LOCK_TIMEOUT_MILLISECONDS = 3000

SURCHARGE_METRES = 500_000
# Roads are longer than the straight line, without any limit that could be proved.
ASSUMED_DETOUR = 3

# The adapter returns these only if it did not send anything. Others that sound
# alike, such as MATRIX_TOO_LARGE, may also be an answer of the provider.
NOT_SENT = {
    RouteStatus.DISABLED, RouteStatus.NOT_CONFIGURED, RouteStatus.INVALID_API_KEY,
    RouteStatus.UNSUPPORTED_MODE, RouteStatus.EMPTY_MATRIX, RouteStatus.RESERVATION_LOST,
}


@dataclass(frozen=True, slots=True)
class GuardedRoute:
    """``OK`` and ``NO_ROUTE`` are answers; with any other status nothing is known."""

    status: RouteStatus
    distance_metres: float | None = None
    duration_seconds: float | None = None
    snapped_metres: float | None = None  # as in RouteResult
    from_cache: bool = False


@dataclass(frozen=True, slots=True)
class GuardedMatrix:
    """``routes[s][d]`` leads from source ``s`` to destination ``d``.

    ``OK`` means that every pair has an answer. Otherwise pairs from the cache are
    still given, and the others have the status of the matrix. ``routes`` is empty
    if the request was refused without looking at the cache.
    """

    status: RouteStatus
    routes: tuple[tuple[GuardedRoute, ...], ...] = ()


@dataclass(frozen=True, slots=True)
class _Plan:
    request_id: object
    origins: list
    destinations: list
    missing: list
    claims: frozenset  # (key, origin key, destination key) of every missing pair
    base_credits: int


def guarded_route(origin, destination, mode, *, transport=None):
    """Return one route from the cache or from Geoapify. Never estimates or waits.

    Must not be called inside a transaction, which would hold locks during the
    request and could undo the reservation. ``transport`` replaces the network in tests.
    """

    refusal = _unavailable(settings.GEOAPIFY_ROUTING) or _unavailable_cache()
    if refusal is None and mode not in list(TravelMode):
        refusal = RouteStatus.UNSUPPORTED_MODE
    if refusal is None and not (_is_valid(origin) and _is_valid(destination)):
        refusal = RouteStatus.INVALID_COORDINATES
    if refusal:
        return GuardedRoute(refusal)

    def send(origins, destinations, not_after):
        result = find_route(origins[0], destinations[0], mode, transport=transport, not_after=not_after)
        if result.status not in (RouteStatus.OK, RouteStatus.NO_ROUTE):
            return result.status, {}
        return RouteStatus.OK, {(origins[0], destinations[0]): result}

    pair = _rounded(origin), _rounded(destination)
    return _look_up([pair], TravelMode(mode), send)[1][pair]


def guarded_matrix(
    sources, destinations, mode, *, transport=None, scope="", check=None, final_check=None, sent=None, visitor=False,
):
    """Return every route between the points, asking Geoapify only for unknown ones.

    At most one request is sent: the smallest matrix that covers all unknown pairs.
    It may contain known pairs, which are paid for as well but keep their cached
    result. The rules of ``guarded_route`` apply.

    Lookups with another ``scope`` never share results. ``check`` is called in the
    transaction that allows the request; if it returns false, nothing is sent. ``final_check``
    is the same for what the time alone can change, see ``_authorize``. ``sent`` is a list that
    gets an entry for a request that was given to the network, whatever becomes of its result:
    the status, or ``None`` if the call ended with an exception. ``visitor`` counts the request also
    towards the part of the credits that visitors may use, see ``_begin``.
    """

    sources, destinations = tuple(sources), tuple(destinations)
    refusal = _refusal(sources, destinations, mode, settings.GEOAPIFY_ROUTING) or _unavailable_cache()
    if refusal:
        return GuardedMatrix(refusal)

    def send(origins, targets, not_after):
        attempts = [] if sent is None else sent
        before = len(attempts)
        result = find_matrix(
            origins, targets, mode, transport=transport, not_after=not_after, sent=attempts)
        if len(attempts) > before:
            attempts[-1] = result.status
        return result.status, {
            (origins[pair.source_index], targets[pair.destination_index]): pair for pair in result.pairs
        }

    sources, destinations = list(map(_rounded, sources)), list(map(_rounded, destinations))
    pairs = [(origin, destination) for origin in sources for destination in destinations]
    status, routes = _look_up(list(dict.fromkeys(pairs)), TravelMode(mode), send, scope, check, final_check, visitor)
    return GuardedMatrix(status, tuple(
        tuple(routes[origin, destination] for destination in destinations) for origin in sources
    ))


def forget_location(point):
    """Delete every cached route from or to a point, and return how many there were.

    A lookup that is still running will not store its result. For Phase 3C.3, when
    a location changes or consent is withdrawn; it needs the old coordinates.
    """

    key = _point_key(_rounded(point))
    here = Q(origin_key=key) | Q(destination_key=key)
    with _gate():
        RouteClaim.objects.filter(here).delete()
        return CachedRoute.objects.filter(here).delete()[0]


def drop_unused(keys):
    """Delete those of these measurements that no commute uses any more."""

    with _gate():
        used = CommuteUse.objects.filter(key__in=keys).values("key")
        CachedRoute.objects.filter(key__in=keys).exclude(key__in=used).delete()


def prune(limit=1000):
    """Delete at most ``limit`` expired routes and as many old requests.

    Not requests that were authorized and never finished: see ``RouteRequest``.
    """

    with _gate():
        now = _now()
        # A claim ends with its request, which is deleted much later or taken over.
        deleted = []
        for expired in (
            CachedRoute.objects.filter(expires_at__lte=now).order_by("expires_at"),
            RouteRequest.objects.annotate(ended=Coalesce("finished_at", "lease_expires_at"))
            .filter(ended__lte=now - KEEP_REQUESTS, lease_expires_at__lte=now - KEEP_REQUESTS)
            .exclude(finished_at=None, authorized_at__isnull=False)
            .order_by("reserved_at"),
        ):
            chosen = list(expired.values_list("pk", flat=True)[:limit])
            expired.model.objects.filter(pk__in=chosen).delete()
            deleted.append(len(chosen))
        return tuple(deleted)


def _look_up(pairs, mode, send, scope="", check=None, final_check=None, visitor=False):
    keys = {pair: _pair_key(pair, mode, scope) for pair in pairs}
    known, plan, permit = {}, None, None
    try:
        known = _read(keys, _now())
        if len(known) == len(keys):
            return RouteStatus.OK, known
        status, known, plan = _begin(keys, visitor)
        if plan is not None:
            # Read before the lease begins, so that it never ends later than the lease.
            not_after = time.time() + _lease_seconds()
            permit = _authorize(plan, check, final_check)
            if permit is None:
                status = RouteStatus.RESERVATION_LOST
    except Error as error:
        # Only the type: the message may quote the statement.
        logger.warning("Route storage failed: %s", type(error).__name__)
        status = RouteStatus.UNAVAILABLE

    if permit is not None:
        try:
            status, answers = send(plan.origins, plan.destinations, not_after)
        except BaseException:
            _finish(plan, permit, keys, "error", {})
            raise
        _finish(plan, permit, keys, status, answers)
        if status is RouteStatus.OK:
            for pair in plan.missing:
                answer = answers[pair]
                known[pair] = GuardedRoute(
                    answer.status, answer.distance_metres, answer.duration_seconds, answer.snapped_metres
                )
    return status, {pair: known.get(pair) or GuardedRoute(status) for pair in keys}


def _begin(keys, visitor=False):
    """Reserve one request for the unknown pairs: ``(status, known routes, plan or None)``.

    The credits of visitors have a ceiling of their own inside the shared one. Nothing is set
    aside for them: others may use all credits.
    """

    policy = settings.ROUTE_SERVICE
    with _gate():
        now = _now()
        known = _read(keys, now)  # another request may just have finished
        missing = [pair for pair in keys if pair not in known]
        if not missing:
            return RouteStatus.OK, known, None
        missing_keys = [keys[pair] for pair in missing]
        claims = RouteClaim.objects.filter(key__in=missing_keys)
        if claims.filter(request__lease_expires_at__gt=now).exists():
            return RouteStatus.IN_PROGRESS, known, None

        # When a request ended, or will have ended at the latest.
        requests = RouteRequest.objects.annotate(ended=Coalesce("finished_at", "lease_expires_at"))
        if requests.filter(finished_at=None, ended__gt=now).count() >= policy["MAX_CONCURRENT_REQUESTS"]:
            return RouteStatus.BUSY, known, None
        # Requests may be sent some time after they were reserved. Counting them until
        # a second after their end keeps the rate however they are delayed.
        if requests.filter(ended__gt=now - timedelta(seconds=1)).count() >= policy["REQUESTS_PER_SECOND"]:
            return RouteStatus.RATE_LIMITED, known, None

        origins = list(dict.fromkeys(origin for origin, _ in missing))
        destinations = list(dict.fromkeys(destination for _, destination in missing))
        sent = [(origin, destination) for origin in origins for destination in destinations]
        base = max(len(origins), len(destinations)) * min(len(origins), len(destinations), 10)
        credits = base + sum(map(_surcharge_allowance, sent))
        counted = requests.filter(ended__gt=now - WINDOW)
        ceilings = [(counted, policy["CREDITS_PER_DAY"])]
        if visitor:
            ceilings.append((counted.filter(for_visitor=True), policy["VISITOR_CREDITS_PER_DAY"]))
        for spent, ceiling in ceilings:
            if (spent.aggregate(total=Sum("credits"))["total"] or 0) + credits > ceiling:
                return RouteStatus.BUDGET_EXHAUSTED, known, None

        request = RouteRequest.objects.create(
            pair_count=len(sent), reserved_credits=credits, credits=credits, reserved_at=now,
            lease_expires_at=now + timedelta(seconds=_lease_seconds()), for_visitor=visitor,
        )
        claims.delete()  # left behind by a request whose lease has ended
        claimed = frozenset((keys[pair], _point_key(pair[0]), _point_key(pair[1])) for pair in missing)
        RouteClaim.objects.bulk_create(
            RouteClaim(key=key, origin_key=origin, destination_key=destination, request=request)
            for key, origin, destination in claimed
        )
    return RouteStatus.OK, known, _Plan(request.pk, origins, destinations, missing, claimed, base)


def _authorize(plan, check=None, final_check=None):
    """Allow the request of this plan to be sent, once. Return a permit, or ``None``.

    Refused if the reservation is gone, too old, used or finished, or if its claims
    are not exactly those of the plan, or if ``check`` says no. The permit is needed to
    finish the request.

    ``check`` may lock rows, which are always locked before the gate, so that nobody
    waits at the gate for them. Nothing may lock such rows while it holds the gate.
    That wait can be long, so ``final_check`` is called at the gate, as the last thing before
    the permit. It must not lock anything.
    """

    allowed = True

    def before():
        nonlocal allowed
        allowed = check is None or check()

    with _gate(before):
        now = _now()
        unused = RouteRequest.objects.filter(pk=plan.request_id, authorized_at=None, finished_at=None)
        owned = RouteClaim.objects.filter(request_id=plan.request_id)
        permit = uuid.uuid4()
        if set(owned.values_list("key", "origin_key", "destination_key")) == plan.claims and allowed and (
            final_check is None or final_check()
        ) and (
            unused.filter(lease_expires_at__gt=now).update(
                authorized_at=now, permit=permit, lease_expires_at=now + timedelta(seconds=_lease_seconds()))
        ):
            return permit
        # It can never be authorized from now on, so nothing was or will be sent.
        if unused.update(finished_at=now, credits=0, outcome=RouteStatus.RESERVATION_LOST.value):
            owned.delete()
        return None


def _finish(plan, permit, keys, status, answers):
    """Store the answers and what the request really cost, once. Failing is safe.

    Without it, the credits stay reserved and the claims end with the lease. Without
    the permit, or if the request is already finished, nothing changes.
    """

    try:
        with _gate():
            now = _now()
            # Without isnull, a permit of None would match a request never authorized.
            request = RouteRequest.objects.get(
                pk=plan.request_id, permit=permit, permit__isnull=False, finished_at=None)
            if status in NOT_SENT:
                request.credits = 0
            elif answers:
                # More than reserved is possible, and is then counted in full. A pair
                # without a route keeps its reservation: billing it is not documented.
                request.credits = plan.base_credits + sum(
                    int(answer.distance_metres // SURCHARGE_METRES)
                    if answer.status is RouteStatus.OK else _surcharge_allowance(pair)
                    for pair, answer in answers.items()
                )
            request.finished_at, request.outcome = now, str(status)
            request.save(update_fields=["credits", "finished_at", "outcome"])

            # Not the claims that another request took over, or that forget_location deleted.
            claims = RouteClaim.objects.filter(request=request)
            owned = {claim.key: claim for claim in claims}
            CachedRoute.objects.bulk_create(
                [
                    _cached(owned[keys[pair]], answers[pair], now)
                    for pair in plan.missing if pair in answers and keys[pair] in owned
                ],
                update_conflicts=True, unique_fields=["key"],
                update_fields=["status", "distance_metres", "duration_seconds", "snapped_metres",
                               "created_at", "expires_at"],
            )
            claims.delete()
    except (Error, RouteRequest.DoesNotExist) as error:
        logger.warning("Route result was not stored: %s", type(error).__name__)


def _lease_seconds():
    return settings.GEOAPIFY_ROUTING["TIMEOUT_SECONDS"] + LEASE_MARGIN_SECONDS


def _cached(claim, answer, now):
    policy = settings.ROUTE_SERVICE
    found = answer.status is RouteStatus.OK
    seconds = policy["ROUTE_TTL_SECONDS"] if found else policy["NO_ROUTE_TTL_SECONDS"]
    return CachedRoute(
        key=claim.key, origin_key=claim.origin_key, destination_key=claim.destination_key,
        status=answer.status.value, distance_metres=answer.distance_metres,
        duration_seconds=answer.duration_seconds, snapped_metres=answer.snapped_metres,
        created_at=now, expires_at=now + timedelta(seconds=seconds),
    )


def _read(keys, now):
    rows = CachedRoute.objects.filter(expires_at__gt=now).in_bulk(list(keys.values()))
    return {
        pair: GuardedRoute(
            RouteStatus(rows[key].status), rows[key].distance_metres, rows[key].duration_seconds,
            rows[key].snapped_metres, from_cache=True,
        )
        for pair, key in keys.items() if key in rows
    }


def _surcharge_allowance(pair):
    """Credits to reserve for the distance of one pair, which is known only later.

    Enough for a road of three times the straight line plus 500 km. That is a wide
    margin and not a proof; ``_finish`` corrects the ledger in both directions.
    """

    return 1 + int(ASSUMED_DETOUR * _metres_between(*pair) // SURCHARGE_METRES)


class _gate:
    """A short transaction that only one process at a time can be in.

    ``before`` is called in the transaction, but before waiting for the others.
    """

    def __init__(self, before=None):
        self.before = before

    def __enter__(self):
        # durable: refuses to be part of another transaction.
        self.atomic = transaction.atomic(durable=True)
        self.atomic.__enter__()
        try:
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(f"SET LOCAL lock_timeout = {LOCK_TIMEOUT_MILLISECONDS}")
            if self.before:
                self.before()
            gate = RouteGate.objects.filter(pk=1)
            if not gate.update(uses=F("uses") + 1):
                RouteGate.objects.get_or_create(pk=1)
                gate.update(uses=F("uses") + 1)
        except BaseException as error:
            self.atomic.__exit__(type(error), error, error.__traceback__)
            raise

    def __exit__(self, *exc_info):
        return self.atomic.__exit__(*exc_info)


def _now():
    """The clock of the database, which all processes share."""

    if connection.vendor != "postgresql":
        return timezone.now()
    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")  # now() is when the transaction began
        return cursor.fetchone()[0]


def unavailable():
    """Why no lookup is possible at all, not even in the cache, or ``None``."""

    return _unavailable(settings.GEOAPIFY_ROUTING) or _unavailable_cache()


def _unavailable_cache():
    return None if settings.ROUTE_SERVICE["HMAC_KEY"] else RouteStatus.NOT_CONFIGURED


def _rounded(point):
    """The point as it is sent. Adding zero turns -0.0 into 0.0."""

    return Coordinates(
        round(float(point.latitude), COORDINATE_DECIMALS) + 0.0,
        round(float(point.longitude), COORDINATE_DECIMALS) + 0.0,
    )


def _fingerprint(*parts):
    # A plain hash could be reversed by trying every place in the country.
    # Without surrogatepass, undecodable bytes in it raise an error that quotes it.
    secret = settings.ROUTE_SERVICE["HMAC_KEY"].encode("utf-8", "surrogatepass")
    return hmac.new(secret, "|".join(parts).encode(), hashlib.sha256).hexdigest()


def _point_key(point):
    return _fingerprint(
        "point", f"{point.latitude:.{COORDINATE_DECIMALS}f}", f"{point.longitude:.{COORDINATE_DECIMALS}f}"
    )


def _pair_key(pair, mode, scope=""):
    parts = [scope] if scope else []
    return _fingerprint("route", PROFILE, mode.value, _point_key(pair[0]), _point_key(pair[1]), *parts)
