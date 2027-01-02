from django.conf import settings
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator, RegexValidator
from django.db import connections, models, router, transaction
from django.utils.translation import gettext_lazy as _

from .photo_storage import (
    delete_photo_after_commit,
    delete_unused_photo,
    may_have_committed,
    note_new_photo,
    report_kept_photos,
)


pan_vat_number_validator = RegexValidator(
    regex=r"^\d{9}$",
    message=_("PAN/VAT number must be exactly 9 digits."),
)


class WorkerProfile(models.Model):
    """Role-specific profile for a worker account."""

    class TransportPreference(models.TextChoices):
        """How the worker gets to work. Not every choice can be routed."""

        UNSPECIFIED = "unspecified", "Not specified"
        WALK = "walk", "Walking"
        BICYCLE = "bicycle", "Bicycle"
        MOTORCYCLE = "motorcycle", "Motorcycle"
        DRIVE = "drive", "Car"
        TRANSIT = "transit", "Public transport"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="worker_profile",
    )

    skills = models.ManyToManyField(
        "taxonomy.SkillTag",
        blank=True,
        related_name="workers",
    )

    address = models.CharField(
        max_length=255,
        blank=True,
    )

    profile_photo = models.FileField(
        upload_to="worker_profile_photos/",
        null=True,
        blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
    )

    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )

    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )

    experience_years = models.PositiveSmallIntegerField(default=0)

    is_available = models.BooleanField(default=True)

    expected_wage = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )

    preferred_travel_radius_km = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    transport_preference = models.CharField(
        max_length=16,
        choices=TransportPreference.choices,
        default=TransportPreference.UNSPECIFIED,
        db_default=TransportPreference.UNSPECIFIED,
    )

    # Counts the changes of address, latitude and longitude. Only signals.py sets it.
    # No page shows its name, so it has none that would need a translation.
    location_revision = models.PositiveIntegerField("", default=0, db_default=0, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._remember_photo()
        return instance

    def refresh_from_db(self, using=None, fields=None, from_queryset=None):
        super().refresh_from_db(using=using, fields=fields, from_queryset=from_queryset)
        if fields is None or "profile_photo" in fields:
            self._remember_photo()

    def _remember_photo(self):
        # Read past the field's descriptor, which would load a deferred value.
        self._stored_photo = str(self.__dict__.get("profile_photo") or "")

    def save(self, *args, **kwargs):
        """Save, and remove the previous photo file once the change commits.

        Another request may have replaced the photo since this instance was
        loaded. If this instance did not change the photo itself, it keeps the
        newer one rather than writing back the name of a deleted file.
        """

        update_fields = kwargs.get("update_fields")
        touches_photo = (
            "profile_photo" not in self.get_deferred_fields()
            and (update_fields is None or "profile_photo" in update_fields)
        )
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        if not touches_photo:
            # One transaction with what recommendations/signals.py does.
            with transaction.atomic(using=using):
                return super().save(*args, **kwargs)

        photo = self.profile_photo
        is_new_file = bool(photo) and not photo._committed
        commits_here = not connections[using].in_atomic_block
        finished = False
        try:
            with transaction.atomic(using=using):
                previous = None
                if self.pk is not None:
                    previous = (
                        type(self)
                        ._base_manager.using(using)
                        .select_for_update()
                        .filter(pk=self.pk)
                        .values_list("profile_photo", flat=True)
                        .first()
                    )
                previous = previous or ""
                unchanged = not is_new_file and str(photo or "") == getattr(
                    self, "_stored_photo", None
                )
                if unchanged and previous != str(photo or ""):
                    self.profile_photo = previous
                super().save(*args, **kwargs)
                current = str(self.profile_photo or "")
                if previous != current:
                    delete_photo_after_commit(type(self), previous, using)
                finished = True
        except BaseException as error:
            if is_new_file and self.profile_photo._committed:
                name = self.profile_photo.name
                if commits_here and finished and may_have_committed(error):
                    report_kept_photos([name])
                else:
                    note_new_photo(name)
                    delete_unused_photo(type(self), name, using)
                self.profile_photo = getattr(self, "_stored_photo", "")
            raise
        if is_new_file:
            note_new_photo(current)
        self._stored_photo = current

    def __str__(self) -> str:
        return f"Worker profile: {self.user.username}"


class CommuteConsent(models.Model):
    """One permission of a worker to have commutes worked out by an outside provider.

    Each permission is a new row, so a permission that was withdrawn and given again
    is not the same one. It is kept apart from the profile because saving a profile
    writes back every field, and could otherwise restore a withdrawn permission.
    Change it only through commute_consent.py.
    """

    worker = models.ForeignKey(
        WorkerProfile, on_delete=models.CASCADE, related_name="commute_consents"
    )
    policy_version = models.PositiveSmallIntegerField()
    granted_at = models.DateTimeField(auto_now_add=True)
    withdrawn_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["worker"],
                condition=models.Q(withdrawn_at=None),
                name="one_active_commute_consent",
            ),
        ]


class EmployerProfile(models.Model):
    """Role-specific profile for an employer account."""

    class VerificationStatus(models.TextChoices):
        UNVERIFIED = "UNVERIFIED", "Unverified"
        PENDING = "PENDING", "Pending"
        VERIFIED = "VERIFIED", "Verified"
        REJECTED = "REJECTED", "Rejected"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="employer_profile",
    )

    organization_name = models.CharField(
        max_length=150,
        blank=True,
    )

    address = models.CharField(
        max_length=255,
        blank=True,
    )

    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )

    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )

    pan_vat_number = models.CharField(
        max_length=9,
        blank=True,
        validators=[pan_vat_number_validator],
    )

    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.UNVERIFIED,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["pan_vat_number"],
                condition=~models.Q(pan_vat_number=""),
                name="unique_pan_vat_number_when_set",
            ),
        ]

    def __str__(self) -> str:
        if self.organization_name:
            return self.organization_name

        return f"Employer profile: {self.user.username}"
