"""What a commute by road means for a match. The rules are in docs/ROAD_MATCHING_INTEGRATION.md.

Only arithmetic: nothing here reads the database or asks for a route.
"""

import math
from dataclasses import dataclass
from enum import StrEnum

from django.conf import settings

from .commute_service import CommuteStatus
from .geoapify_routing import RouteStatus
from .services import calculate_distance_score, calculate_travel_radius_score, clamp_score

# Provisional limits for how far a place may be from the road that was used.
NORMAL_SNAP_METRES = 100
MAX_SNAP_METRES = 250

KM_PER_DEGREE = 111.19
# Rounding (at most 0.079 km, at the equator) and accepted snapping (0.25 km) at both ends.
WORKER_MARGIN_KM = 0.66
# A box of this size is less than 100 km across, the limit of Geoapify for walking.
LOOKUP_BOX_KM = 70
# Scores are rounded; no score is above its bound by more than this.
ROUNDING = 0.02


class CommuteState(StrEnum):
    VERIFIED = "verified"
    NO_ROUTE = "no_route"
    IMPRECISE = "imprecise"
    SNAP_UNKNOWN = "snap_unknown"
    TOO_FAR = "too_far"
    NO_CONSENT = "no_consent"
    NO_LOCATION = "no_location"
    MODE_UNSPECIFIED = "mode_unspecified"
    MODE_UNSUPPORTED = "mode_unsupported"
    BUDGET_EXHAUSTED = "budget_exhausted"
    TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"
    NOT_CHECKED = "not_checked"
    # Only in browsing.
    NOT_CALCULATED = "not_calculated"  # applied to already, or a worker who is not available
    VISITOR_LIMIT = "visitor_limit"  # too many searches from this address


_STATES = {
    RouteStatus.NO_ROUTE: CommuteState.NO_ROUTE,
    RouteStatus.BUDGET_EXHAUSTED: CommuteState.BUDGET_EXHAUSTED,
    RouteStatus.QUOTA_EXCEEDED: CommuteState.BUDGET_EXHAUSTED,
    CommuteStatus.NO_CONSENT: CommuteState.NO_CONSENT,
    CommuteStatus.NO_LOCATION: CommuteState.NO_LOCATION,
    CommuteStatus.MODE_UNSPECIFIED: CommuteState.MODE_UNSPECIFIED,
    CommuteStatus.MODE_UNSUPPORTED: CommuteState.MODE_UNSUPPORTED,
}


@dataclass(frozen=True, slots=True)
class CommuteView:
    """What may be shown. Numbers only if ``verified``."""

    state: CommuteState
    mode: str
    confidence: str | None = None  # normal or reduced
    radius: str | None = None  # inside, borderline, outside or not_set
    distance_km: float | None = None  # exact; rounded only for display
    duration_seconds: float | None = None  # without traffic; never scored


def state_of(status):
    """The state for a status without a usable distance."""

    return _STATES.get(status, CommuteState.TEMPORARILY_UNAVAILABLE)


def view(commute, mode, radius_km):
    """Judge an answer for a worker or, in browsing.py, for a place that somebody entered."""

    if commute.status is not RouteStatus.OK:
        return CommuteView(state_of(commute.status), mode)
    snap = commute.snapped_metres
    if snap is None:
        return CommuteView(CommuteState.SNAP_UNKNOWN, mode)
    if snap > MAX_SNAP_METRES:
        return CommuteView(CommuteState.IMPRECISE, mode)
    distance_km = commute.distance_metres / 1000
    if radius_km is None:
        radius = "not_set"
    elif distance_km > radius_km:
        radius = "outside"
    else:
        radius = "borderline" if radius_km - distance_km <= WORKER_MARGIN_KM else "inside"
    return CommuteView(
        CommuteState.VERIFIED, mode, "normal" if snap <= NORMAL_SNAP_METRES else "reduced", radius,
        distance_km, commute.duration_seconds,
    )


def box_km(worker, job):
    """At most the straight line between both places, 0 if one is unknown. Never a distance to show.

    On a sphere, sin2(d/2) >= cos(lat1) cos(lat2) sin2(difference of longitudes / 2), and an
    angle is at least its sine. So this holds everywhere, also across 180 degrees and near
    the poles, where ``cos(latitude) * difference`` would be too much.
    """

    if None in (worker.latitude, worker.longitude, job.latitude, job.longitude):
        return 0.0
    north, south = float(worker.latitude), float(job.latitude)
    narrowest = math.cos(math.radians(max(abs(north), abs(south))))
    half = math.radians(float(worker.longitude) - float(job.longitude)) / 2
    width = math.degrees(2 * narrowest * abs(math.sin(half)))
    return KM_PER_DEGREE * max(abs(north - south), width)


def lowest_road_km(box):
    """No verified commute of a worker can be shorter than this."""

    return max(0.0, 0.99 * box - WORKER_MARGIN_KM)


def commute_points(distance_km, radius_km):
    """Up to 27.5 points of the final score. Never more for a longer way."""

    weights = settings.RECOMMENDATION_SETTINGS
    return (
        weights["FINAL_WEIGHT_DISTANCE"] * calculate_distance_score(distance_km)
        + weights["FINAL_WEIGHT_AVAILABILITY"] / 2 * calculate_travel_radius_score(radius_km, distance_km)
    )


def other_points(result):
    """Up to 72.5 points of the final score, which do not depend on places."""

    weights = settings.RECOMMENDATION_SETTINGS
    return (
        weights["FINAL_WEIGHT_SKILL"] * result.skill.skill_score
        + weights["FINAL_WEIGHT_EXPERIENCE"] * result.experience_score
        + weights["FINAL_WEIGHT_AVAILABILITY"] / 2 * result.availability_sub_scores["wage_compatibility_score"]
        + weights["FINAL_WEIGHT_RELIABILITY"] * result.reliability_verification_score
    )


def max_commute_points():
    weights = settings.RECOMMENDATION_SETTINGS
    return 100 * (weights["FINAL_WEIGHT_DISTANCE"] + weights["FINAL_WEIGHT_AVAILABILITY"] / 2)


def score_without_commute(points):
    """The other points as a share of what they can be. Not comparable with a final score."""

    possible = 100 - max_commute_points()
    return round(clamp_score(100 * points / possible), 2) if possible > 0 else 0.0
