from django.conf import settings
from django.core.exceptions import PermissionDenied
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsEmployer, IsWorker
from config.api_errors import coded_error
from jobs.models import JobPost
from jobs.permissions import IsVerifiedEmployer
from profiles.models import WorkerProfile

from .advisory import build_opportunity_advisory, build_road_advisory
from .candidates import recommend_candidates
from .ranking import recommend_jobs
from .serializers import (
    CandidateRecommendationSerializer,
    JobRecommendationSerializer,
    OpportunityAdvisorySerializer,
    RoadOpportunityAdvisorySerializer,
    RoadRecommendationsSerializer,
)
from .services import evaluate_match, filter_candidate_jobs_for_worker


def _parse_limit(request):
    """Returns (limit, error_response). Falls back to the configured
    default when not supplied, and rejects anything outside the
    configured safe range."""

    recommendation_settings = settings.RECOMMENDATION_SETTINGS
    raw_limit = request.query_params.get("limit")

    if raw_limit is None:
        return recommendation_settings["DEFAULT_RESULT_LIMIT"], None

    try:
        limit = int(raw_limit)
    except ValueError:
        return None, coded_error("query_not_integer", status.HTTP_400_BAD_REQUEST, name="limit")

    max_limit = recommendation_settings["MAX_RESULT_LIMIT"]

    if limit < 1 or limit > max_limit:
        return None, coded_error(
            "query_out_of_range",
            status.HTTP_400_BAD_REQUEST,
            name="limit",
            min_value=1,
            max_value=max_limit,
        )

    return limit, None


class WorkerJobRecommendationsView(APIView):
    """GET /api/recommendations/jobs/

    Ranked, explainable job recommendations for the authenticated
    worker's own profile. A worker can never address another worker's
    recommendations - the worker profile is always taken from
    ``request.user``, never from a URL parameter.

    With ``ROAD_MATCHING_ENABLED``, commutes are by road and the response has another
    format (docs/ROAD_MATCHING_INTEGRATION.md).
    """

    permission_classes = [IsAuthenticated, IsWorker]

    def get(self, request):
        worker_profile = WorkerProfile.objects.filter(user=request.user).select_related("user").first()

        if worker_profile is None:
            return coded_error("worker_profile_required", status.HTTP_404_NOT_FOUND)

        limit, error_response = _parse_limit(request)

        if error_response is not None:
            return error_response

        if settings.ROAD_MATCHING_ENABLED:
            return Response(RoadRecommendationsSerializer(recommend_jobs(worker_profile, limit)).data)

        jobs = filter_candidate_jobs_for_worker(worker_profile)

        results = [evaluate_match(worker_profile, job, direction="worker_to_job") for job in jobs]
        results.sort(key=lambda result: (-result.final_score, result.job.id))
        results = results[:limit]

        serializer = JobRecommendationSerializer(results, many=True)
        return Response(serializer.data)


class JobWorkerRecommendationsView(APIView):
    """GET /api/recommendations/jobs/<job_id>/workers/

    Ranked, explainable worker-candidate recommendations for one of the
    requesting employer's own job posts. Only the verified, owning
    employer may request recommendations for a given job.

    Compatibility without the commute decides alone. Beside it is one
    word: whether the worker has confirmed the commute to this job. Nothing is routed.
    """

    permission_classes = [IsAuthenticated, IsEmployer, IsVerifiedEmployer]

    def get(self, request, job_id):
        job = JobPost.objects.filter(pk=job_id).select_related(
            "employer__user", "category", "subcategory"
        ).first()

        if job is None:
            return coded_error("job_not_found", status.HTTP_404_NOT_FOUND)

        if job.employer.user_id != request.user.id:
            return coded_error("job_recommendations_owner_only", status.HTTP_403_FORBIDDEN)

        if "max_distance_km" in request.query_params:
            return coded_error("query_not_supported", status.HTTP_400_BAD_REQUEST, name="max_distance_km")

        limit, error_response = _parse_limit(request)

        if error_response is not None:
            return error_response

        try:
            candidates = recommend_candidates(job, limit, request.user)
        except PermissionDenied:  # lost since the checks above
            return coded_error("job_recommendations_owner_only", status.HTTP_403_FORBIDDEN)
        return Response(CandidateRecommendationSerializer(candidates, many=True).data)


class OpportunityAdvisoryView(APIView):
    """GET /api/recommendations/opportunities/

    Week 5 opportunity advisory for the authenticated worker's own
    profile: jobs that are a "near miss" (final_match_score in the
    configurable inclusive range), and the required skills missing
    across those jobs, ranked by how many opportunities learning each
    one would unlock. Another format with ``ROAD_MATCHING_ENABLED``.
    """

    permission_classes = [IsAuthenticated, IsWorker]

    def get(self, request):
        worker_profile = WorkerProfile.objects.filter(user=request.user).select_related("user").first()

        if worker_profile is None:
            return coded_error("worker_profile_required", status.HTTP_404_NOT_FOUND)

        if settings.ROAD_MATCHING_ENABLED:
            return Response(RoadOpportunityAdvisorySerializer(build_road_advisory(worker_profile)).data)

        advisory = build_opportunity_advisory(worker_profile)
        serializer = OpportunityAdvisorySerializer(advisory)
        return Response(serializer.data)
