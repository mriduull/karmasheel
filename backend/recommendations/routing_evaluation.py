"""A small, budgeted evaluation of Geoapify routing between public places in Nepal.

Run by scripts/evaluate_routing.py in a database of its own; see "Evaluation" in
docs/GEOAPIFY_ROUTING.md. All workers, employers and jobs are made up, and their
places are public landmarks. The plan is fixed. The first unexpected result ends the
run: nothing is sent twice, and nothing continues by itself.
"""

import json
import secrets
import time
from dataclasses import dataclass
from decimal import Decimal

import httpx
from django.db import connection
from django.db.models import Sum
from django.test.utils import override_settings

from accounts.models import User
from jobs.models import JobPost
from profiles import commute_consent
from profiles.models import EmployerProfile, WorkerProfile
from taxonomy.models import Category, Subcategory

from . import route_service
from .commute_service import CommuteStatus, employer_commutes, worker_commutes
from .geoapify_routing import Coordinates, RouteStatus, TravelMode, _metres_between
from .models import CommuteUse, RouteRequest

MAX_CREDITS = 50
# The ledger allows two requests in the second after a request ended.
PAUSE_SECONDS = 1.2
ANSWERS = {RouteStatus.OK, RouteStatus.NO_ROUTE}


@dataclass(frozen=True)
class Landmark:
    """A public place. Read from Wikidata and compared with OpenStreetMap on 2026-12-27."""

    name: str
    city: str
    latitude: str
    longitude: str
    wikidata: str
    osm: str
    sources_differ_metres: int

    @property
    def point(self):
        return Coordinates(float(self.latitude), float(self.longitude))


LANDMARKS = {
    "durbar": Landmark("Kathmandu Durbar Square", "Kathmandu", "27.704075", "85.307083",
                       "Q6122177", "relation/21498033", 57),
    "swayambhu": Landmark("Swayambhunath", "Kathmandu", "27.715000", "85.290000",
                          "Q12946982", "way/201223707", 39),
    "pashupati": Landmark("Pashupatinath Temple", "Kathmandu", "27.710495", "85.348645",
                          "Q380384", "way/913170315", 4),
    "boudha": Landmark("Boudhanath", "Kathmandu", "27.721389", "85.361944",
                       "Q889902", "way/56688296", 8),
    "patan": Landmark("Patan Museum", "Lalitpur", "27.673444", "85.325222",
                      "Q17013603", "node/1904110313", 11),
    "zoo": Landmark("Central Zoo", "Lalitpur", "27.673185", "85.310933",
                    "Q220043", "way/52885782", 19),
    "nyatapola": Landmark("Nyatapola Temple", "Bhaktapur", "27.671400", "85.429300",
                          "Q1513892", "way/85470341", 7),
    "changu": Landmark("Changu Narayan Temple", "Bhaktapur", "27.716389", "85.427778",
                       "Q1062150", "way/186264410", 13),
}

START, SHORT, LONG = "durbar", "swayambhu", "nyatapola"
# Not the usual scope, so that the matrix is asked for and not answered from single routes.
MATRIX_SCOPE = "evaluation"
DRIVER_HOME, DRIVER_JOBS = "zoo", ("pashupati", "changu")
EMPLOYER_JOB = "patan"
CANDIDATE_HOMES = {
    TravelMode.WALK: "zoo", TravelMode.BICYCLE: "boudha",
    TravelMode.MOTORCYCLE: "changu", TravelMode.DRIVE: "swayambhu",
}


@dataclass(frozen=True)
class Planned:
    """One HTTP request, always from one place."""

    name: str
    kind: str  # route, matrix, worker or employer
    mode: TravelMode
    origin: str
    destinations: tuple[str, ...]

    @property
    def reserved(self):
        """What the ledger reserves: one credit for each pair, and one or more for its surcharge."""

        origin = LANDMARKS[self.origin].point
        return len(self.destinations) + sum(
            route_service._surcharge_allowance((origin, LANDMARKS[name].point)) for name in self.destinations)


def planned_requests():
    modes = list(TravelMode)
    return [
        *(Planned(f"route-{mode}-{length}", "route", mode, START, (place,))
          for mode in modes for length, place in (("short", SHORT), ("long", LONG))),
        *(Planned(f"matrix-{mode}", "matrix", mode, START, (SHORT, LONG)) for mode in modes),
        Planned("worker-drive", "worker", TravelMode.DRIVE, DRIVER_HOME, DRIVER_JOBS),
        *(Planned(f"employer-{mode}", "employer", mode, home, (EMPLOYER_JOB,))
          for mode, home in CANDIDATE_HOMES.items()),
    ]


def plan_summary():
    """The whole plan as plain data. Fails if it costs more than the budget."""

    plan = planned_requests()
    reserved = sum(request.reserved for request in plan)
    if reserved > MAX_CREDITS:
        raise ValueError(f"The plan reserves {reserved} credits, more than {MAX_CREDITS}.")
    return {
        "landmarks": [
            {"id": key, "name": place.name, "city": place.city, "latitude": place.latitude,
             "longitude": place.longitude, "wikidata": place.wikidata, "openstreetmap": place.osm,
             "sources_differ_metres": place.sources_differ_metres} for key, place in LANDMARKS.items()
        ],
        "requests": [
            {"name": request.name, "mode": request.mode.value, "from": request.origin,
             "to": list(request.destinations), "reserved_credits": request.reserved} for request in plan
        ],
        "request_count": len(plan),
        "pair_count": sum(len(request.destinations) for request in plan),
        "reserved_credits": reserved,
        "maximum_credits": MAX_CREDITS,
    }


class Recorder(httpx.AsyncBaseTransport):
    """Counts and times requests, and refuses any that the plan does not expect.

    Keeps the status code and the time, never the request or the answer.
    """

    def __init__(self, make_transport):
        self.make_transport, self.allowed, self.sent = make_transport, 0, []

    # The client enters it for each request, always in a new event loop.
    async def __aenter__(self):
        self.inner = self.make_transport()
        await self.inner.__aenter__()
        return self

    async def __aexit__(self, *exc_info):
        await self.inner.__aexit__(*exc_info)

    async def handle_async_request(self, request):
        if len(self.sent) >= self.allowed:
            raise httpx.TransportError("not in the plan")
        record = {"http_status": None, "first_byte_ms": None}
        self.sent.append(record)
        started = time.perf_counter()
        response = await self.inner.handle_async_request(request)
        record.update(http_status=response.status_code, first_byte_ms=_ms(started))
        return response


def fake_answer(request):
    """Made-up answers in the form of Geoapify, for the dry run. They say nothing about roads."""

    speed = {"walk": 1.3, "bicycle": 4, "motorcycle": 8, "drive": 6}

    def numbers(origin, destination, mode):
        distance = round(1.4 * _metres_between(origin, destination))
        return {"distance": distance, "time": round(distance / speed[mode], 1)}

    if request.method == "GET":
        query = request.url.params
        ends = [Coordinates(*map(float, point.split(","))) for point in query["waypoints"].split("|")]
        line = [{"lat": end.latitude, "lon": end.longitude} for end in ends]
        return httpx.Response(200, json={"results": [
            {**numbers(*ends, query["mode"]), "mode": query["mode"], "geometry": [line]}]})
    body = json.loads(request.content)
    origins, targets = ([Coordinates(*reversed(item["location"])) for item in body[side]]
                        for side in ("sources", "targets"))
    return httpx.Response(200, json={
        "mode": body["mode"],
        **{side: [{"original_location": item["location"], "location": item["location"]} for item in body[side]]
           for side in ("sources", "targets")},
        "sources_to_targets": [
            [{"source_index": s, "target_index": t, **numbers(origin, target, body["mode"])}
             for t, target in enumerate(targets)] for s, origin in enumerate(origins)],
    })


class Stopped(Exception):
    """Something was not as planned. Nothing more may be sent."""


class Evaluation:
    """One run. ``report`` is complete at any time, also after a failure."""

    def __init__(self, api_key=None, transport=None, pause=PAUSE_SECONDS):
        """Without ``api_key`` the provider is fake. ``transport`` replaces the network in tests."""

        self.live, self.pause = api_key is not None, pause
        self.key = api_key if self.live else "dry-run-not-a-key"
        self.recorder = Recorder(
            transport or (httpx.AsyncHTTPTransport if self.live else lambda: httpx.MockTransport(fake_answer)))
        self.plan = {request.name: request for request in planned_requests()}
        self.reserved = 0
        self.report = {
            "provider": "geoapify" if self.live else "FAKE - the numbers below are made up",
            "plan": plan_summary(), "completed": False, "stopped_because": None,
            "requests": [], "checks_without_requests": [], "route_and_matrix": [], "totals": {},
        }

    def run(self):
        if connection.vendor != "sqlite" or RouteRequest.objects.exists() or User.objects.exists():
            raise RuntimeError("The evaluation needs an empty database of its own.")
        with override_settings(
            GEOAPIFY_ROUTING={"ENABLED": True, "API_KEY": self.key, "TIMEOUT_SECONDS": 10.0,
                              "MATRIX_MAX_PAIRS": 2},
            ROUTE_SERVICE={
                "HMAC_KEY": secrets.token_urlsafe(48), "ROUTE_TTL_SECONDS": 7 * 24 * 3600,
                "NO_ROUTE_TTL_SECONDS": 3600, "CREDITS_PER_DAY": MAX_CREDITS,
                "REQUESTS_PER_SECOND": 2, "MAX_CONCURRENT_REQUESTS": 1,
            },
        ):
            try:
                self._make_records()
                self._lookups()
                self.report["completed"] = True
            except Stopped as reason:
                self.report["stopped_because"] = str(reason)
            except BaseException as error:
                # Only the type: a message may quote anything.
                self.report["stopped_because"] = f"internal error: {type(error).__name__}"
                raise
            finally:
                self._compare()
                self._totals()
        return self.report

    def _make_records(self):
        """Synthetic accounts that cannot log in, at public landmarks."""

        def user(name, role):
            self.numbers += 1
            return User.objects.create_user(
                username=f"evaluation_{name}", phone_number=f"98{self.numbers:08d}", password=None, role=role)

        def place(key):
            return {"latitude": Decimal(LANDMARKS[key].latitude), "longitude": Decimal(LANDMARKS[key].longitude)}

        def worker(name, home, mode, agrees=True):
            profile = WorkerProfile.objects.create(
                user=user(name, User.Role.WORKER), transport_preference=mode, **place(home))
            if agrees:
                commute_consent.grant(profile, commute_consent.POLICY_VERSION)
            return profile

        def job(key):
            return JobPost.objects.create(
                employer=company, title="Synthetic job", description="Evaluation only", wage_amount=1,
                address=LANDMARKS[key].name, category=category, subcategory=subcategory, **place(key))

        self.numbers = 0
        self.boss = user("employer", User.Role.EMPLOYER)
        company = EmployerProfile.objects.create(user=self.boss, verification_status="VERIFIED")
        category, _ = Category.objects.get_or_create(name="Synthetic evaluation")
        subcategory, _ = Subcategory.objects.get_or_create(category=category, name="Synthetic evaluation")
        self.jobs = {key: job(key) for key in (*DRIVER_JOBS, EMPLOYER_JOB)}
        self.driver = worker("driver", DRIVER_HOME, "drive")
        self.candidates = {mode: worker(mode.value, home, mode.value) for mode, home in CANDIDATE_HOMES.items()}
        self.refused = {
            CommuteStatus.MODE_UNSUPPORTED: worker("transit", "zoo", "transit"),
            CommuteStatus.MODE_UNSPECIFIED: worker("unspecified", "zoo", "unspecified"),
            CommuteStatus.NO_CONSENT: worker("no_consent", "zoo", "walk", agrees=False),
        }

    def _lookups(self):
        for request in self.plan.values():
            self._send(request)

        # From here on, nothing may be sent.
        start, short, long = (LANDMARKS[key].point for key in (START, SHORT, LONG))
        transport = self.recorder
        for mode in TravelMode:
            self._check(f"cache-route-{mode}", lambda: [
                route_service.guarded_route(start, place, mode, transport=transport) for place in (short, long)])
        self._check("cache-matrix", lambda: self._matrix(self.plan["matrix-drive"]))
        self._check("cache-matrix-from-single-routes", lambda: route_service.guarded_matrix(
            [start], [short, long], TravelMode.DRIVE, transport=transport).routes[0])
        self._check("cache-worker", lambda: self._worker(self.plan["worker-drive"]))
        everyone = [*self.candidates.values(), *self.refused.values()]
        self._check("cache-employer-and-refusals", lambda: employer_commutes(
            self.boss, self.jobs[EMPLOYER_JOB].pk, [worker.pk for worker in everyone], transport=transport,
        ), [None] * len(self.candidates) + list(self.refused))
        for name in ("transit", "unspecified"):
            self._check(f"mode-{name}", lambda: [
                route_service.guarded_route(start, short, name, transport=transport)],
                [RouteStatus.UNSUPPORTED_MODE])
        commute_consent.withdraw(self.driver)
        self._check("consent-withdrawn", lambda: self._worker(self.plan["worker-drive"]),
                    [CommuteStatus.NO_CONSENT] * 2)
        if CommuteUse.objects.filter(worker=self.driver).exists():
            raise Stopped("consent-withdrawn: stored commutes were kept")

    def _send(self, request):
        """Send one planned request, once."""

        if self.reserved + request.reserved > MAX_CREDITS:
            raise Stopped(f"{request.name}: over the budget")
        time.sleep(self.pause)
        sent_before = len(self.recorder.sent)
        self.recorder.allowed = sent_before + 1
        self.reserved += request.reserved
        started = time.perf_counter()
        results = getattr(self, f"_{request.kind}")(request)
        lookup_ms = _ms(started)
        self.recorder.allowed = len(self.recorder.sent)
        sent = self.recorder.sent[sent_before:]
        row = {"name": request.name, "mode": request.mode.value, "from": request.origin,
               **(sent[0] if sent else {"http_status": None, "first_byte_ms": None}), "lookup_ms": lookup_ms,
               "results": [_result(request, place, result) for place, result in zip(request.destinations, results)]}
        self.report["requests"].append(row)
        if not results or any(result.status not in ANSWERS for result in results):
            statuses = sorted({str(result.status) for result in results})
            raise Stopped(f"{request.name}: {', '.join(statuses) or 'refused'}")
        if len(sent) != 1:
            raise Stopped(f"{request.name}: {len(sent)} requests instead of 1")
        if any(result.from_cache for result in results):
            raise Stopped(f"{request.name}: unexpectedly from the cache")
        if self._ledger("reserved_credits") != self.reserved:
            raise Stopped(f"{request.name}: the ledger reserved something else than planned")

    def _check(self, name, look_up, expected=None):
        """Look something up that must not send anything. ``None`` expects a cached answer."""

        started = time.perf_counter()
        results = look_up()
        milliseconds = _ms(started)
        expected = expected or [None] * len(results)
        correct = len(results) == len(expected) and all(
            (result.status in ANSWERS and result.from_cache) if status is None
            else result.status == status and result.distance_metres is None and result.duration_seconds is None
            for result, status in zip(results, expected)
        )
        correct = correct and self._ledger("reserved_credits") == self.reserved
        self.report["checks_without_requests"].append({
            "name": name, "passed": correct, "lookup_ms": milliseconds,
            "statuses": [f"{result.status}{' (cache)' if result.from_cache else ''}" for result in results]})
        if not correct:
            raise Stopped(f"{name}: not as expected")

    def _route(self, request):
        return [route_service.guarded_route(
            LANDMARKS[request.origin].point, LANDMARKS[request.destinations[0]].point, request.mode,
            transport=self.recorder)]

    def _matrix(self, request):
        matrix = route_service.guarded_matrix(
            [LANDMARKS[request.origin].point], [LANDMARKS[place].point for place in request.destinations],
            request.mode, transport=self.recorder, scope=MATRIX_SCOPE)
        return matrix.routes[0] if matrix.routes else ()

    def _worker(self, request):
        return worker_commutes(
            self.driver.user, [self.jobs[place].pk for place in request.destinations], transport=self.recorder)

    def _employer(self, request):
        return employer_commutes(
            self.boss, self.jobs[EMPLOYER_JOB].pk, [self.candidates[request.mode].pk], transport=self.recorder)

    def _compare(self):
        """The same pairs from both APIs. Percent of the single route."""

        found = {(row["name"].split("-")[0], row["mode"], result["to"]): result
                 for row in self.report["requests"] for result in row["results"]}
        for mode in TravelMode:
            for place in (SHORT, LONG):
                single, matrix = (found.get((kind, mode.value, place)) for kind in ("route", "matrix"))
                if single and matrix:
                    self.report["route_and_matrix"].append({
                        "mode": mode.value, "from": START, "to": place,
                        "same_status": single["status"] == matrix["status"],
                        **{f"{name}_difference_percent": _percent(single[name], matrix[name])
                           for name in ("distance_metres", "duration_seconds")},
                        "snapped_metres": [single["snapped_metres"], matrix["snapped_metres"]]})

    def _totals(self):
        results = [result for row in self.report["requests"] for result in row["results"]]
        times = sorted(row["lookup_ms"] for row in self.report["requests"])
        snaps = [result["snapped_metres"] for result in results if result["snapped_metres"] is not None]
        checks = self.report["checks_without_requests"]
        self.report["totals"] = {
            "requests_sent": len(self.recorder.sent), "requests_planned": len(self.plan),
            "pairs_ok": sum(result["status"] == "ok" for result in results),
            "pairs_no_route": sum(result["status"] == "no_route" for result in results),
            "pairs_failed": sum(result["status"] not in ("ok", "no_route") for result in results),
            "median_lookup_ms": times[len(times) // 2] if times else None,
            "slowest_lookup_ms": times[-1] if times else None,
            "largest_snap_metres": max(snaps, default=None),
            "checks_passed": f"{sum(check['passed'] for check in checks)} of {len(checks)}",
            "credits_reserved": self._ledger("reserved_credits"),
            # Our estimate. Only the dashboard of Geoapify shows what was billed.
            "credits_estimated": self._ledger("credits"),
        }

    def _ledger(self, column):
        return RouteRequest.objects.aggregate(total=Sum(column))["total"] or 0


def _result(request, place, result):
    distance, duration = result.distance_metres, result.duration_seconds
    straight = _metres_between(LANDMARKS[request.origin].point, LANDMARKS[place].point)
    return {
        "to": place, "status": str(result.status), "distance_metres": distance, "duration_seconds": duration,
        "snapped_metres": None if result.snapped_metres is None else round(result.snapped_metres, 1),
        "kmh": round(distance / duration * 3.6, 1) if duration else None,
        # Only to notice nonsense, such as swapped coordinates. Never a replacement for a route.
        "times_straight_line": None if distance is None else round(distance / straight, 2),
    }


def _percent(single, matrix):
    return round(100 * (matrix - single) / single, 1) if single and matrix is not None else None


def _ms(started):
    return round(1000 * (time.perf_counter() - started))
