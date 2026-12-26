"""The only thing that an employer learns about the commute of a worker: one yes or no.

``workable`` or not. Every other reason, from "too far" to "no permission", gives the same
"no". An employer gets one answer for each worker, for the first place it was asked for
(``EmployerCommuteLabel``). Moving, copying or deleting jobs gives no second one. The
rules and what they protect against are in docs/ROAD_MATCHING_INTEGRATION.md, section 5.

The label is information only: it must never change who is listed, or in which order.

**Off** (``settings.EMPLOYER_COMMUTE_LABELS``), so everybody is "not workable" and nothing
is sent. Who is looked up depends only on the order of the list, but the lookups themselves
share credits, rate limits, matrices and stored routes. Whether one worker may be looked up
can then decide if there is an answer for another one.
"""

import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

from django.conf import settings
from django.db import Error, connection, transaction

from accounts.models import User
from jobs.models import JobPost
from jobs.services import is_accepting_employer
from profiles.commute_consent import POLICY_VERSION
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile

from . import route_service
from .commute_scoring import LOOKUP_BOX_KM, CommuteState, box_km, view
from .commute_service import JOB_GRID, _exact, _on_grid, employer_commutes
from .geoapify_routing import RouteStatus, TravelMode, _unavailable
from .models import EmployerCommuteLabel

logger = logging.getLogger(__name__)

# Only the first workers of a list are ever looked up. This must not depend on anything
# private, such as who has agreed: another worker would move up and show it.
LOOKED_UP = 25
# With a smaller radius, "workable" alone would say too much about the home.
SMALLEST_RADIUS_KM = 5
CELL = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class _Worker:
    """A worker whose commute may be looked up, as they are now."""

    row: dict
    fingerprint: str  # changes with everything of the worker that the label depends on


def commute_labels(job, workers, *, transport=None):
    """``{worker ID: whether the commute is workable}``, asking only about the first 25.

    ``job`` must belong to the employer who asks, and ``workers`` must be the ones that are
    shown anyway. Must not be called inside a transaction.
    """

    ids = [worker.pk for worker in workers]
    labels = dict.fromkeys(ids, False)
    if not (settings.ROAD_MATCHING_ENABLED and settings.EMPLOYER_COMMUTE_LABELS and ids):
        return labels
    place = _on_grid({"latitude": job.latitude, "longitude": job.longitude}, JOB_GRID)
    try:
        if place is not None and _may_look_up(job):
            _look_up(job, place, ids[:LOOKED_UP], transport)
        # The answers first: a change after that is then seen in the state of the worker.
        rows = _rows(job.employer_id, ids)
        current = _current(ids)
    except Error as error:
        logger.warning("Commute labels failed: %s", type(error).__name__)
        return labels
    for row in rows.values():
        worker = current.get(row.worker_id)
        labels[row.worker_id] = bool(
            row.workable and worker and row.worker_state == worker.fingerprint
            and place is not None and _cell(row.place) == _cell(place)
        )
    return labels


def _may_look_up(job):
    return (
        job.status == JobPost.Status.ACTIVE
        and is_accepting_employer(job.employer)
        and _unavailable(settings.GEOAPIFY_ROUTING) is None
        and route_service._unavailable_cache() is None
    )


def _look_up(job, place, ids, transport):
    # For everybody, also if nothing can be looked up: a missing row would depend on that.
    known = _rows(job.employer_id, ids)
    _claim(job.employer_id, place, [worker_id for worker_id in ids if worker_id not in known])
    # Another request may have been first, for another place.
    rows, current = _rows(job.employer_id, ids), _current(ids)
    # Asked for this very place, and not answered for the current state.
    chosen = [
        worker_id for worker_id in ids
        if worker_id in rows and worker_id in current
        and rows[worker_id].place == place and rows[worker_id].worker_state != current[worker_id].fingerprint]

    asked = []
    for worker_id in chosen:
        # So far apart that Geoapify might refuse the whole matrix. A route that is only
        # outside the radius is looked up: skipping it would show in the time of the response.
        if box_km(_Place(current[worker_id].row), job) > LOOKUP_BOX_KM:
            _answer(job.employer_id, worker_id, place, current[worker_id], False)
        else:
            asked.append(worker_id)
    if not asked:
        return
    for commute in employer_commutes(
        job.employer.user, job.pk, asked, transport=transport, workplace=place,
    ):
        if commute.status not in (RouteStatus.OK, RouteStatus.NO_ROUTE):
            continue  # nothing is known; may be asked again, for the same place
        worker = current[commute.worker_id]
        _answer(job.employer_id, commute.worker_id, place, worker, _is_workable(commute, worker.row))


def _is_workable(commute, row):
    radius_km = row["preferred_travel_radius_km"]
    seen = view(commute, row["transport_preference"], radius_km)
    limit = settings.RECOMMENDATION_SETTINGS["MAX_DISTANCE_KM"] if radius_km is None else radius_km
    return seen.state is CommuteState.VERIFIED and seen.distance_km <= limit


def _claim(employer_id, place, worker_ids):
    """Fix the place for these workers, unless one is fixed already. Before anything is sent."""

    if not worker_ids:
        return
    with transaction.atomic(durable=True):
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(f"SET LOCAL lock_timeout = {route_service.LOCK_TIMEOUT_MILLISECONDS}")
        # In the order of commute_service._locked_bases. The keys would lock them in any order.
        workers = list(WorkerProfile.objects.filter(pk__in=worker_ids)
                       .select_for_update(no_key=True).order_by("pk").values_list("pk", flat=True))
        if not EmployerProfile.objects.filter(pk=employer_id).select_for_update(no_key=True).values_list("pk"):
            return
        EmployerCommuteLabel.objects.bulk_create(
            [
                EmployerCommuteLabel(
                    employer_id=employer_id, worker_id=worker_id,
                    latitude=Decimal(str(place.latitude)), longitude=Decimal(str(place.longitude)))
                for worker_id in workers
            ],
            ignore_conflicts=True,
        )


def _answer(employer_id, worker_id, place, worker, workable):
    # One row in each transaction, so that nothing can wait in a circle.
    EmployerCommuteLabel.objects.filter(
        employer_id=employer_id, worker_id=worker_id,
        latitude=Decimal(str(place.latitude)), longitude=Decimal(str(place.longitude)),
    ).update(worker_state=worker.fingerprint, workable=workable)


def _rows(employer_id, worker_ids):
    return {row.worker_id: row for row in EmployerCommuteLabel.objects.filter(
        employer_id=employer_id, worker_id__in=worker_ids)}


def _current(worker_ids):
    """The workers whose commute may be looked up and labelled. Nobody learns why others are missing."""

    consents = dict(CommuteConsent.objects.filter(
        worker_id__in=worker_ids, withdrawn_at=None, policy_version=POLICY_VERSION,
    ).values_list("worker_id", "pk"))
    found = {}
    for row in WorkerProfile.objects.filter(
        pk__in=list(consents), is_available=True, user__is_active=True, user__role=User.Role.WORKER,
        latitude__isnull=False, longitude__isnull=False, transport_preference__in=[mode.value for mode in TravelMode],
    ).values("pk", "latitude", "longitude", "transport_preference", "preferred_travel_radius_km",
             "routingrevision__revision"):
        radius_km = row["preferred_travel_radius_km"]
        if radius_km is not None and radius_km < SMALLEST_RADIUS_KM:
            continue
        found[row["pk"]] = _Worker(row, route_service._fingerprint(
            "label", str(row["pk"]), *_exact(row), row["transport_preference"], str(radius_km),
            str(consents[row["pk"]]), str(row["routingrevision__revision"] or 0)))
    return found


class _Place:
    def __init__(self, row):
        self.latitude, self.longitude = row["latitude"], row["longitude"]


def _cell(place):
    return tuple(Decimal(str(value)).quantize(CELL, ROUND_HALF_EVEN) for value in (place.latitude, place.longitude))
