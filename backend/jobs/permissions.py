from rest_framework.permissions import BasePermission

from config.api_messages import message
from profiles.models import EmployerProfile


class IsVerifiedEmployer(BasePermission):
    """Allow access only to authenticated employers whose profile has been
    manually verified through the admin. Unverified employers must not be
    able to post jobs."""

    message = message("verified_employers_only")

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False

        return EmployerProfile.objects.filter(
            user=request.user,
            verification_status=EmployerProfile.VerificationStatus.VERIFIED,
        ).exists()
