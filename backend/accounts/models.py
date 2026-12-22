import re

from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom account model for workers, employers, and administrators."""

    class Role(models.TextChoices):
        WORKER = "WORKER", "Worker"
        EMPLOYER = "EMPLOYER", "Employer"

    phone_number = models.CharField(
        max_length=10,
        unique=True,
    )

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        blank=True,
        default="",
    )

    is_contact_verified = models.BooleanField(default=False)

    # createsuperuser will ask for a phone number in addition to username.
    REQUIRED_FIELDS = ["phone_number"]

    def get_public_username(self):
        """Keep legacy public identifiers without exposing embedded phone numbers."""
        if re.fullmatch(r"user-[0-9]{10}(?:-[0-9]+)?", self.username) or (
            self.phone_number and self.phone_number in self.username
        ):
            return f"account:{self.pk}"
        return self.username

    def get_display_name(self):
        full_name = self.get_full_name()
        if full_name:
            return full_name
        if self.get_public_username() != self.username or self.username.startswith("account-"):
            return f"{self.get_role_display() or 'User'} {self.pk}"
        return self.username

    def __str__(self) -> str:
        return self.username

# Create your models here.
