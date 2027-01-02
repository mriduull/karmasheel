from django.db import transaction
from django.http import HttpResponse
from django.utils.text import slugify
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsEmployer, IsWorker
from config.api_errors import coded_error
from config.api_messages import message, reference

from . import commute_consent
from .models import EmployerProfile, WorkerProfile
from .photo_storage import require_no_transaction
from .photos import PhotoProcessingBusy
from .serializers import (
    CommuteConsentSerializer,
    EmployerProfileSerializer,
    PhotoServiceBusy,
    WorkerProfileSerializer,
)
from .cv_text import CV_LANGUAGES, ENGLISH, NEPALI
from .services import (
    CVRenderingUnavailable,
    render_worker_cv_html,
    render_worker_cv_pdf,
)


class WorkerProfileView(APIView):
    """Create, retrieve, or update the authenticated worker's own profile.

    Scoped entirely to `request.user`, so ownership is enforced
    structurally - there is no way to address another worker's profile
    through this endpoint.
    """

    permission_classes = [IsAuthenticated, IsWorker]

    @property
    def throttle_scope(self):
        # All writes that can submit skills share a budget. Keep reads available.
        if self.request.method in {"POST", "PUT", "PATCH"}:
            return "skill_review"
        return None

    def get_object(self):
        return WorkerProfile.objects.filter(user=self.request.user).first()

    def get(self, request):
        profile = self.get_object()

        if profile is None:
            return coded_error("worker_profile_not_created", status.HTTP_404_NOT_FOUND)

        serializer = WorkerProfileSerializer(profile, context={"request": request})
        return Response(serializer.data)

    def post(self, request):
        if self.get_object() is not None:
            return coded_error("worker_profile_exists", status.HTTP_400_BAD_REQUEST)

        serializer = WorkerProfileSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        require_no_transaction()
        serializer.save(user=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def _update(self, request, partial):
        profile = self.get_object()

        if profile is None:
            return coded_error("worker_profile_not_created", status.HTTP_404_NOT_FOUND)

        serializer = WorkerProfileSerializer(
            profile,
            data=request.data,
            partial=partial,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        require_no_transaction()
        serializer.save()
        return Response(serializer.data)

    def put(self, request):
        return self._update(request, partial=False)

    def patch(self, request):
        return self._update(request, partial=True)

    def delete(self, request):
        # WorkerProfile is the parent of every application the worker has
        # made. Its model-level CASCADE is useful for database integrity, but
        # an ordinary profile API request must not erase application and
        # rating history. Lock the profile so a concurrent application cannot
        # be inserted between the history check and deletion.
        with transaction.atomic():
            profile = (
                WorkerProfile.objects.select_for_update()
                .filter(user=request.user)
                .first()
            )

            if profile is None:
                return coded_error("worker_profile_not_found", status.HTTP_404_NOT_FOUND)

            if profile.applications.exists():
                return coded_error("worker_profile_has_history", status.HTTP_409_CONFLICT)

            profile.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


class CommuteConsentView(APIView):
    """The authenticated worker's own permission for commute routing.

    GET tells the current state and the notice, POST gives the permission for the
    version of the notice and the checked location that are sent, and DELETE withdraws it. Scoped entirely to
    `request.user`: nobody can see or change the permission of another worker.
    """

    permission_classes = [IsAuthenticated, IsWorker]

    def get(self, request):
        return self._respond(lambda profile: None)

    def post(self, request):
        serializer = CommuteConsentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            return self._respond(
                lambda profile: commute_consent.agree(profile, **serializer.validated_data),
                # The checked profile has been deleted.
                without_profile=("commute_consent_location_changed", status.HTTP_409_CONFLICT),
            )
        except commute_consent.OutdatedPolicy:
            return coded_error("commute_consent_outdated", status.HTTP_400_BAD_REQUEST)
        except commute_consent.LocationChanged:
            return coded_error("commute_consent_location_changed", status.HTTP_409_CONFLICT)

    def delete(self, request):
        return self._respond(commute_consent.withdraw)

    def _respond(self, change, without_profile=("worker_profile_required", status.HTTP_404_NOT_FOUND)):
        profile = WorkerProfile.objects.filter(user=self.request.user).first()
        if profile is None:
            return coded_error(*without_profile)
        change(profile)
        consent = commute_consent.latest(profile)
        notice = message("commute_consent_notice")
        return Response({
            "granted": commute_consent.is_valid(consent),
            "granted_policy_version": consent and consent.policy_version,
            "granted_at": consent and consent.granted_at,
            "withdrawn_at": consent and consent.withdrawn_at,
            "current_policy_version": commute_consent.POLICY_VERSION,
            "notice": notice,
            "notice_code": reference(notice),
        })


def _cv_language(request):
    """The requested CV language, English if none, or ``None`` if there is no such CV."""
    language = request.query_params.get("language", ENGLISH)
    return language if language in CV_LANGUAGES else None


class WorkerCVPreviewView(APIView):
    """HTML preview of the authenticated worker's own auto-generated CV.

    Scoped entirely to `request.user`, exactly like `WorkerProfileView` -
    there is no way to preview another worker's CV through this endpoint.
    `?language=ne` words it in Nepali; the default is English.
    """

    permission_classes = [IsAuthenticated, IsWorker]

    def get(self, request):
        language = _cv_language(request)
        if language is None:
            return coded_error("cv_language_unsupported", status.HTTP_400_BAD_REQUEST)

        profile = (
            WorkerProfile.objects.filter(user=request.user)
            .select_related("user")
            .prefetch_related("skills__subcategory")
            .first()
        )

        if profile is None:
            return coded_error("worker_profile_required", status.HTTP_404_NOT_FOUND)

        html = render_worker_cv_html(profile, language)
        response = HttpResponse(html, content_type="text/html")
        response["Cache-Control"] = "private, no-store"
        return response


class WorkerCVPdfView(APIView):
    """PDF download of the authenticated worker's own auto-generated CV.

    `?language=ne` words it in Nepali; the default is English.
    """

    permission_classes = [IsAuthenticated, IsWorker]

    def get(self, request):
        language = _cv_language(request)
        if language is None:
            return coded_error("cv_language_unsupported", status.HTTP_400_BAD_REQUEST)

        profile = (
            WorkerProfile.objects.filter(user=request.user)
            .select_related("user")
            .prefetch_related("skills__subcategory")
            .first()
        )

        if profile is None:
            return coded_error("worker_profile_required", status.HTTP_404_NOT_FOUND)

        try:
            pdf_bytes = render_worker_cv_pdf(profile, language)
        except CVRenderingUnavailable as exc:
            code = (
                "cv_pdf_nepali_unavailable"
                if language == NEPALI and exc.english_works
                else "cv_pdf_unavailable"
            )
            return coded_error(code, status.HTTP_503_SERVICE_UNAVAILABLE)
        except PhotoProcessingBusy as exc:
            raise PhotoServiceBusy from exc
        # Letters outside ASCII are left out. A worker may keep both languages.
        name = slugify(profile.user.get_display_name()) or profile.user.id
        filename = f"cv-{name}{'' if language == ENGLISH else f'-{language}'}.pdf"

        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Cache-Control"] = "private, no-store"
        return response


class EmployerProfileView(APIView):
    """Create, retrieve, or update the authenticated employer's own profile.

    Scoped entirely to `request.user`, so ownership is enforced
    structurally - there is no way to address another employer's profile
    through this endpoint.
    """

    permission_classes = [IsAuthenticated, IsEmployer]

    def get_object(self):
        return EmployerProfile.objects.filter(user=self.request.user).first()

    def get(self, request):
        profile = self.get_object()

        if profile is None:
            return coded_error("employer_profile_not_created", status.HTTP_404_NOT_FOUND)

        serializer = EmployerProfileSerializer(profile)
        return Response(serializer.data)

    def post(self, request):
        if self.get_object() is not None:
            return coded_error("employer_profile_exists", status.HTTP_400_BAD_REQUEST)

        serializer = EmployerProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def _update(self, request, partial):
        profile = self.get_object()

        if profile is None:
            return coded_error("employer_profile_not_created", status.HTTP_404_NOT_FOUND)

        serializer = EmployerProfileSerializer(profile, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def put(self, request):
        return self._update(request, partial=False)

    def patch(self, request):
        return self._update(request, partial=True)

    def delete(self, request):
        # JobPost points at EmployerProfile with CASCADE, and applications and
        # ratings cascade from each job. Permit deleting an unused profile,
        # but protect all persisted hiring history once the employer has
        # posted a job.
        with transaction.atomic():
            profile = (
                EmployerProfile.objects.select_for_update()
                .filter(user=request.user)
                .first()
            )

            if profile is None:
                return coded_error("employer_profile_not_found", status.HTTP_404_NOT_FOUND)

            if profile.job_posts.exists():
                return coded_error("employer_profile_has_history", status.HTTP_409_CONFLICT)

            profile.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)
