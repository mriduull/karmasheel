import math

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsEmployer, IsWorker
from applications.commute_confirmations import is_present_employer
from config.api_errors import coded_error
from profiles.models import EmployerProfile, WorkerProfile
from recommendations.browsing import browse_from_place, browse_from_profile
from recommendations.geoapify_routing import Coordinates
from recommendations.serializers import RoadBrowseSerializer

from .permissions import IsVerifiedEmployer
from .serializers import (
    JobPostSerializer, PublicJobPostSerializer, RoadBrowseRequestSerializer, WorkerCandidateSerializer,
)
from .services import (
    filter_active_jobs, filter_active_jobs_for_worker, filter_candidate_workers_for_job,
    is_accepting_employer,
)
from .models import JobPost


def _parse_optional_float(request, param_name, *, min_value=None, max_value=None):
    """Returns (value, error_response). value is None if not supplied."""

    raw_value = request.query_params.get(param_name)

    if raw_value is None:
        return None, None

    try:
        value = float(raw_value)
    except ValueError:
        return None, coded_error(
            "query_not_number", status.HTTP_400_BAD_REQUEST, name=param_name
        )

    if not math.isfinite(value):
        return None, coded_error(
            "query_not_finite", status.HTTP_400_BAD_REQUEST, name=param_name
        )

    if min_value is not None and value < min_value:
        return None, coded_error(
            "query_too_small", status.HTTP_400_BAD_REQUEST, name=param_name, min_value=min_value
        )

    if max_value is not None and value > max_value:
        return None, coded_error(
            "query_too_large", status.HTTP_400_BAD_REQUEST, name=param_name, max_value=max_value
        )

    return value, None


def _parse_optional_int(request, param_name, *, min_value=None):
    """Return a validated integer query parameter and an optional error response."""

    raw_value = request.query_params.get(param_name)

    if raw_value in (None, ""):
        return None, None

    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return None, coded_error(
            "query_not_integer", status.HTTP_400_BAD_REQUEST, name=param_name
        )

    if min_value is not None and value < min_value:
        return None, coded_error(
            "query_too_small", status.HTTP_400_BAD_REQUEST, name=param_name, min_value=min_value
        )

    return value, None


class JobPostListCreateView(APIView):
    """List the authenticated employer's own jobs, or create a new one.

    Only verified employers may create jobs; any employer may list their
    own postings regardless of verification status.
    """

    permission_classes = [IsAuthenticated, IsEmployer]

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), IsEmployer(), IsVerifiedEmployer()]

        return super().get_permissions()

    def get(self, request):
        jobs = JobPost.objects.filter(employer__user=request.user)
        serializer = JobPostSerializer(jobs, many=True, context={"request": request})
        return Response(serializer.data)

    def post(self, request):
        employer_profile = EmployerProfile.objects.get(user=request.user)
        serializer = JobPostSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save(employer=employer_profile)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class JobPostDetailView(APIView):
    """Retrieve a single job, or update/close it as the owning employer.

    GET is public: anyone (including anonymous visitors) may retrieve an
    active job, using a public-safe representation. A closed job, or one of an
    employer who is not verified or inactive, is only retrievable by its
    owner, who sees the full representation.
    Only the owning employer may update or close a job.
    """

    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]

        return [IsAuthenticated(), IsEmployer()]

    def get_object(self, pk):
        return JobPost.objects.filter(pk=pk).select_related(
            "employer__user", "category", "subcategory"
        ).first()

    def _is_owner(self, request, job):
        return job.employer.user_id == request.user.id

    def get(self, request, pk):
        job = self.get_object(pk)

        if job is None:
            return coded_error("job_not_found", status.HTTP_404_NOT_FOUND)

        is_owner = request.user.is_authenticated and self._is_owner(request, job)

        if not is_owner and not (job.status == JobPost.Status.ACTIVE and is_accepting_employer(job.employer)):
            return coded_error("job_not_found", status.HTTP_404_NOT_FOUND)

        serializer_class = JobPostSerializer if is_owner else PublicJobPostSerializer
        serializer = serializer_class(job, context={"request": request})
        return Response(serializer.data)

    def _update(self, request, pk, partial):
        job = self.get_object(pk)

        if job is None:
            return coded_error("job_not_found", status.HTTP_404_NOT_FOUND)

        if not self._is_owner(request, job):
            return coded_error("job_update_owner_only", status.HTTP_403_FORBIDDEN)

        serializer = JobPostSerializer(job, data=request.data, partial=partial, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def put(self, request, pk):
        return self._update(request, pk, partial=False)

    def patch(self, request, pk):
        return self._update(request, pk, partial=True)

    def delete(self, request, pk):
        # Applications and their ratings cascade from JobPost at the model
        # layer. Keep deletion available for an unused posting, but never let
        # this ordinary endpoint erase hiring history. The row lock prevents
        # a concurrent application from appearing between the check and
        # deletion on databases that support SELECT FOR UPDATE.
        with transaction.atomic():
            job = (
                JobPost.objects.select_for_update()
                .filter(pk=pk)
                .select_related("employer__user")
                .first()
            )

            if job is None:
                return coded_error("job_not_found", status.HTTP_404_NOT_FOUND)

            if not self._is_owner(request, job):
                return coded_error("job_delete_owner_only", status.HTTP_403_FORBIDDEN)

            if job.applications.exists():
                return coded_error("job_has_history", status.HTTP_409_CONFLICT)

            job.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


class ActiveJobBrowseView(APIView):
    """Public active-job browsing, filtered by category, subcategory, and
    work type. No authentication is required - a registered worker's own
    coordinates and travel radius are used for distance filtering when
    they are signed in and have a profile; anonymous visitors may instead
    supply `latitude`, `longitude`, and `max_distance_km` query
    parameters, or browse without any distance filtering at all.

    With ``ROAD_MATCHING_ENABLED`` there are no straight lines and no coordinates in the URL
    (docs/ROAD_MATCHING_INTEGRATION.md, section 6): without ``max_distance_km``, all
    jobs are listed as before. With it, a worker gets another format, by road
    from their saved home. Other places are entered in ``RoadBrowseView``.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        category_id, error_response = _parse_optional_int(
            request, "category", min_value=1
        )
        if error_response is not None:
            return error_response

        subcategory_id, error_response = _parse_optional_int(
            request, "subcategory", min_value=1
        )
        if error_response is not None:
            return error_response

        work_type = request.query_params.get("work_type")
        if work_type == "":
            work_type = None
        elif work_type is not None and work_type not in JobPost.WorkType.values:
            return coded_error(
                "query_not_a_choice", status.HTTP_400_BAD_REQUEST, name="work_type"
            )

        max_distance_km, error_response = _parse_optional_float(request, "max_distance_km", min_value=0)
        if error_response is not None:
            return error_response

        if settings.ROAD_MATCHING_ENABLED:
            return self._by_road(
                request, max_distance_km, category_id=category_id, subcategory_id=subcategory_id, work_type=work_type)

        latitude, error_response = _parse_optional_float(request, "latitude", min_value=-90, max_value=90)
        if error_response is not None:
            return error_response

        longitude, error_response = _parse_optional_float(request, "longitude", min_value=-180, max_value=180)
        if error_response is not None:
            return error_response

        if (latitude is None) != (longitude is None):
            return coded_error("query_coordinates_incomplete", status.HTTP_400_BAD_REQUEST)

        if latitude is not None and longitude is not None:
            jobs = filter_active_jobs(
                category_id=category_id,
                subcategory_id=subcategory_id,
                work_type=work_type,
                latitude=latitude,
                longitude=longitude,
                max_distance_km=max_distance_km,
            )
        else:
            worker_profile = (
                WorkerProfile.objects.filter(user=request.user).first()
                if request.user.is_authenticated
                else None
            )

            if max_distance_km is not None and (
                worker_profile is None
                or worker_profile.latitude is None
                or worker_profile.longitude is None
            ):
                return coded_error("query_distance_needs_location", status.HTTP_400_BAD_REQUEST)

            if worker_profile is not None:
                jobs = filter_active_jobs_for_worker(
                    worker_profile,
                    category_id=category_id,
                    subcategory_id=subcategory_id,
                    work_type=work_type,
                    max_distance_km=max_distance_km,
                )
            else:
                jobs = filter_active_jobs(
                    category_id=category_id,
                    subcategory_id=subcategory_id,
                    work_type=work_type,
                )

        serializer = PublicJobPostSerializer(jobs, many=True, context={"request": request})
        return Response(serializer.data)


    def _by_road(self, request, max_distance_km, **filters):
        if refused := _refuse_coordinates(request):
            return refused
        if max_distance_km is None:
            jobs = filter_active_jobs(**filters)
            return Response(PublicJobPostSerializer(jobs, many=True, context={"request": request}).data)
        worker = (
            WorkerProfile.objects.filter(user=request.user, user__role=User.Role.WORKER).first()
            if request.user.is_authenticated else None
        )
        if worker is None:
            return coded_error("query_distance_needs_profile", status.HTTP_400_BAD_REQUEST)
        return Response(RoadBrowseSerializer(
            browse_from_profile(worker, max_distance_km, **filters), context={"request": request}).data)


def _refuse_coordinates(request):
    for name in ("latitude", "longitude"):
        if name in request.query_params:
            return coded_error("query_not_supported", status.HTTP_400_BAD_REQUEST, name=name)
    return None


class RoadBrowseView(APIView):
    """POST /api/jobs/browse/road/

    Jobs within a road distance of a place that is entered for this one search, for visitors and workers.
    The place is in the body, because servers log URLs. It is rounded, used once and not kept;
    the profile and the permission of a signed-in worker have nothing to do with it.
    Employers get no routing. Show ``road_browse_notice`` before sending a place here.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        if not settings.ROAD_MATCHING_ENABLED:
            return coded_error("road_browse_off", status.HTTP_503_SERVICE_UNAVAILABLE)
        if request.user.is_authenticated and not IsWorker().has_permission(request, self):
            return coded_error("workers_only", status.HTTP_403_FORBIDDEN)
        if refused := _refuse_coordinates(request):
            return refused
        serializer = RoadBrowseRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        try:
            result = browse_from_place(
                Coordinates(values["latitude"], values["longitude"]), values["mode"], values["max_distance_km"],
                BaseThrottle().get_ident(request), request.user.pk, category_id=values.get("category"),
                subcategory_id=values.get("subcategory"), work_type=values.get("work_type"))
        except PermissionDenied:  # no active worker any more since the check above
            return coded_error("workers_only", status.HTTP_403_FORBIDDEN)
        return Response(RoadBrowseSerializer(result, context={"request": request}).data)


class JobCandidatesView(APIView):
    """Available workers filtered for one of the requesting employer's own
    job posts, by subcategory and availability. Never by distance."""

    permission_classes = [IsAuthenticated, IsEmployer, IsVerifiedEmployer]

    def get(self, request, pk):
        job = JobPost.objects.filter(pk=pk).select_related("employer").first()

        if job is None:
            return coded_error("job_not_found", status.HTTP_404_NOT_FOUND)

        if job.employer.user_id != request.user.id:
            return coded_error("job_candidates_owner_only", status.HTTP_403_FORBIDDEN)

        if "max_distance_km" in request.query_params:
            return coded_error("query_not_supported", status.HTTP_400_BAD_REQUEST, name="max_distance_km")

        candidates = filter_candidate_workers_for_job(job)
        data = WorkerCandidateSerializer(candidates, many=True).data
        if not is_present_employer(job, request.user):  # lost since the checks above
            return coded_error("job_candidates_owner_only", status.HTTP_403_FORBIDDEN)
        return Response(data)
