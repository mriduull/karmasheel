from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from config.api_messages import message, reference

from .models import Application, Rating
from .services import check_open_for_applications, create_application


class ApplicationSerializer(serializers.ModelSerializer):
    """Requester-aware read representation of an application.

    Rating state is always derived from the authenticated participant and
    the persisted per-direction Rating record. Clients therefore do not need
    to guess whether a completed application can still be rated, and cannot
    confuse the other participant's rating with their own.
    """

    job_title = serializers.CharField(source="job.title", read_only=True)
    worker_id = serializers.IntegerField(read_only=True)
    worker_username = serializers.CharField(source="worker.user.get_public_username", read_only=True)
    worker_display_name = serializers.CharField(source="worker.user.get_display_name", read_only=True)
    requester_rating_direction = serializers.SerializerMethodField()
    has_rated = serializers.SerializerMethodField()
    can_rate = serializers.SerializerMethodField()

    def _get_rating_state(self, application):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        user_id = getattr(user, "id", None)
        cache_key = (application.pk, user_id)

        if not hasattr(self, "_rating_state_cache"):
            self._rating_state_cache = {}
        if cache_key in self._rating_state_cache:
            return self._rating_state_cache[cache_key]

        direction = None
        if user_id is not None and application.worker.user_id == user_id:
            direction = Rating.Direction.WORKER_TO_EMPLOYER
        elif user_id is not None and application.job.employer.user_id == user_id:
            direction = Rating.Direction.EMPLOYER_TO_WORKER

        has_rated = False
        if direction is not None:
            # List endpoints prefetch `ratings`, so this is constant-query for
            # histories while still working for one-off create/update
            # responses where the relation has not been prefetched.
            has_rated = any(
                rating.direction == direction
                for rating in application.ratings.all()
            )

        state = {
            "direction": direction,
            "has_rated": has_rated,
            "can_rate": (
                direction is not None
                and application.status == Application.Status.COMPLETED
                and not has_rated
            ),
        }
        self._rating_state_cache[cache_key] = state
        return state

    def get_requester_rating_direction(self, application):
        return self._get_rating_state(application)["direction"]

    def get_has_rated(self, application):
        return self._get_rating_state(application)["has_rated"]

    def get_can_rate(self, application):
        return self._get_rating_state(application)["can_rate"]

    class Meta:
        model = Application
        fields = (
            "id",
            "job",
            "job_title",
            "worker_id",
            "worker_username",
            "worker_display_name",
            "status",
            "worker_note",
            "employer_note",
            "requester_rating_direction",
            "has_rated",
            "can_rate",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "job_title",
            "worker_id",
            "worker_username",
            "worker_display_name",
            "status",
            "requester_rating_direction",
            "has_rated",
            "can_rate",
            "created_at",
            "updated_at",
        )


class EmployerApplicationSerializer(ApplicationSerializer):
    """An application for the employer of its job, with ``commute``: whether this worker has
    confirmed that they can travel to this job. The same word as in recommendations, and
    information only. The context needs ``confirmed``, from ``confirmed_workers``, and
    this serializer must not be used if that is ``None``."""

    commute = serializers.SerializerMethodField()

    def get_commute(self, application):
        return "confirmed" if application.worker_id in self.context["confirmed"] else "not_confirmed"

    class Meta(ApplicationSerializer.Meta):
        fields = (*ApplicationSerializer.Meta.fields, "commute")
        read_only_fields = (*ApplicationSerializer.Meta.read_only_fields, "commute")


class ApplicationCreateSerializer(serializers.ModelSerializer):
    """Serializer used by a worker to apply to a job. `worker` is taken
    from the request context, never from client input."""

    class Meta:
        model = Application
        fields = ("id", "job", "worker_note", "status", "created_at")
        read_only_fields = ("id", "status", "created_at")

    def validate_job(self, job):
        try:
            check_open_for_applications(job)
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.error_list[0].message)

        return job

    def validate(self, attrs):
        worker_profile = self.context["worker_profile"]
        job = attrs["job"]

        if Application.objects.filter(worker=worker_profile, job=job).exists():
            raise serializers.ValidationError({"job": message("application_duplicate")})

        return attrs

    def create(self, validated_data):
        job = validated_data.pop("job")

        try:
            # Checks everything again: it may have changed since the validation.
            return create_application(self.context["worker_profile"].pk, job.pk, **validated_data)
        except DjangoValidationError as error:
            raise serializers.ValidationError({"job": error.error_list[0].message})


class WorkplaceSerializer(serializers.Serializer):
    """The place and the employer of a job as the worker was shown them."""

    employer = serializers.IntegerField(source="employer_id", min_value=1)
    address = serializers.CharField(max_length=255, trim_whitespace=False)
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6)


class CommuteConfirmSerializer(serializers.Serializer):
    workplace = WorkplaceSerializer()


class CommuteConfirmationSerializer(serializers.Serializer):
    """The worker's own view of ``commute_confirmations``. Never for an employer."""

    job = serializers.IntegerField()
    job_title = serializers.CharField()
    employer_name = serializers.CharField(allow_null=True)
    commute = serializers.CharField()  # confirmed or not_confirmed
    confirmed_at = serializers.DateTimeField(allow_null=True)
    workplace_changed = serializers.BooleanField()
    can_confirm = serializers.BooleanField()
    workplace = WorkplaceSerializer(allow_null=True)
    message = serializers.CharField()
    message_code = serializers.SerializerMethodField()
    notice = serializers.CharField()
    notice_code = serializers.SerializerMethodField()

    def get_message_code(self, state):
        return reference(state["message"])

    def get_notice_code(self, state):
        return reference(state["notice"])


class ApplicationStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Application.Status.choices)


class RatingSerializer(serializers.ModelSerializer):
    """Read representation of a submitted rating."""

    reviewer_username = serializers.CharField(source="reviewer.get_public_username", read_only=True)
    reviewed_username = serializers.CharField(source="reviewed_user.get_public_username", read_only=True)
    reviewer_display_name = serializers.CharField(source="reviewer.get_display_name", read_only=True)
    reviewed_display_name = serializers.CharField(source="reviewed_user.get_display_name", read_only=True)

    class Meta:
        model = Rating
        fields = (
            "id",
            "application",
            "direction",
            "reviewer_username",
            "reviewed_username",
            "reviewer_display_name",
            "reviewed_display_name",
            "score",
            "review_text",
            "created_at",
        )
        read_only_fields = fields


class RatingCreateSerializer(serializers.Serializer):
    """Input for submitting a rating. `reviewer`, `reviewed_user`, and
    `direction` are derived server-side by
    `applications.services.submit_rating` - never taken from client
    input - so a participant can only rate the other side of their own
    application."""

    score = serializers.IntegerField(min_value=1, max_value=5)
    review_text = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class RatingSummarySerializer(serializers.Serializer):
    average_rating = serializers.FloatField(allow_null=True)
    rating_count = serializers.IntegerField()
