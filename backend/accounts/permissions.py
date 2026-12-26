from rest_framework.permissions import BasePermission

from config.api_messages import message

from .models import User


class IsWorker(BasePermission):
    """Allow access only to authenticated workers."""

    message = message("workers_only")

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.WORKER
        )


class IsEmployer(BasePermission):
    """Allow access only to authenticated employers."""

    message = message("employers_only")

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.EMPLOYER
        )

      