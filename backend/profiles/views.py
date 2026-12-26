from django.db import transaction
from django.http import HttpResponse
from django.utils.text import slugify
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsEmployer, IsWorker

from .models import EmployerProfile, WorkerProfile
from .photo_storage import require_no_transaction
from .photos import PhotoProcessingBusy
from .serializers import (
    EmployerProfileSerializer,
    PhotoServiceBusy,
    WorkerProfileSerializer,
)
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
            return Response(
                {"detail": "Worker profile not found. Submit a POST request to create one."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = WorkerProfileSerializer(profile, context={"request": request})
        return Response(serializer.data)

    def post(self, request):
        if self.get_object() is not None:
            return Response(
                {"detail": "Worker profile already exists."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = WorkerProfileSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        require_no_transaction()
        serializer.save(user=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def _update(self, request, partial):
        profile = self.get_object()

        if profile is None:
            return Response(
                {"detail": "Worker profile not found. Submit a POST request to create one."},
                status=status.HTTP_404_NOT_FOUND,
            )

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
                return Response(
                    {"detail": "Worker profile not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if profile.applications.exists():
                return Response(
                    {
                        "detail": (
                            "Worker profile cannot be deleted while application "
                            "history exists."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            profile.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkerCVPreviewView(APIView):
    """HTML preview of the authenticated worker's own auto-generated CV.

    Scoped entirely to `request.user`, exactly like `WorkerProfileView` -
    there is no way to preview another worker's CV through this endpoint.
    """

    permission_classes = [IsAuthenticated, IsWorker]

    def get(self, request):
        profile = (
            WorkerProfile.objects.filter(user=request.user)
            .select_related("user")
            .prefetch_related("skills__subcategory")
            .first()
        )

        if profile is None:
            return Response(
                {"detail": "Worker profile not found. Create your worker profile first."},
                status=status.HTTP_404_NOT_FOUND,
            )

        html = render_worker_cv_html(profile)
        response = HttpResponse(html, content_type="text/html")
        response["Cache-Control"] = "private, no-store"
        return response


class WorkerCVPdfView(APIView):
    """PDF download of the authenticated worker's own auto-generated CV."""

    permission_classes = [IsAuthenticated, IsWorker]

    def get(self, request):
        profile = (
            WorkerProfile.objects.filter(user=request.user)
            .select_related("user")
            .prefetch_related("skills__subcategory")
            .first()
        )

        if profile is None:
            return Response(
                {"detail": "Worker profile not found. Create your worker profile first."},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            pdf_bytes = render_worker_cv_pdf(profile)
        except CVRenderingUnavailable:
            return Response(
                {
                    "detail": (
                        "Your CV has Nepali or other special characters that PDF "
                        "download can't show right now. You can still view your CV "
                        "on this page."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except PhotoProcessingBusy as exc:
            raise PhotoServiceBusy from exc
        filename = f"cv-{slugify(profile.user.get_display_name()) or profile.user.id}.pdf"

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
            return Response(
                {"detail": "Employer profile not found. Submit a POST request to create one."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = EmployerProfileSerializer(profile)
        return Response(serializer.data)

    def post(self, request):
        if self.get_object() is not None:
            return Response(
                {"detail": "Employer profile already exists."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = EmployerProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def _update(self, request, partial):
        profile = self.get_object()

        if profile is None:
            return Response(
                {"detail": "Employer profile not found. Submit a POST request to create one."},
                status=status.HTTP_404_NOT_FOUND,
            )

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
                return Response(
                    {"detail": "Employer profile not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if profile.job_posts.exists():
                return Response(
                    {
                        "detail": (
                            "Employer profile cannot be deleted while job "
                            "history exists."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            profile.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)
