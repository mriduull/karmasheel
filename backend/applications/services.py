"""Week 3 application-status state machine, and Week 5 ratings.

Valid transitions are enforced here rather than trusting arbitrary
serializer input. Which transitions are legal depends on which side of
the application the acting user is on: the applying worker, or the
employer who owns the job.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count
from django.utils import timezone

from accounts.models import User
from config.api_messages import message
from jobs.models import JobPost
from jobs.services import is_accepting_employer
from profiles.models import EmployerProfile, WorkerProfile

from .models import Application, Rating

WORKER_ALLOWED_TRANSITIONS = {
    Application.Status.APPLIED: {Application.Status.WITHDRAWN},
    Application.Status.SHORTLISTED: {Application.Status.WITHDRAWN},
    Application.Status.CONTACTED: {Application.Status.WITHDRAWN},
}

EMPLOYER_ALLOWED_TRANSITIONS = {
    Application.Status.APPLIED: {
        Application.Status.SHORTLISTED,
        Application.Status.CONTACTED,
        Application.Status.REJECTED,
    },
    Application.Status.SHORTLISTED: {
        Application.Status.CONTACTED,
        Application.Status.HIRED,
        Application.Status.REJECTED,
    },
    Application.Status.CONTACTED: {
        Application.Status.HIRED,
        Application.Status.REJECTED,
    },
    Application.Status.HIRED: {
        Application.Status.COMPLETED,
        Application.Status.CANCELLED,
    },
}


def check_open_for_applications(job):
    """Raise ``ValidationError`` unless workers may apply to this job now."""

    # Not told apart. Applications that exist already are not affected.
    if job.status != JobPost.Status.ACTIVE or not is_accepting_employer(job.employer):
        raise ValidationError(message("application_job_closed"))
    if job.application_deadline is not None and job.application_deadline <= timezone.now():
        raise ValidationError(message("application_deadline_passed"))


def lock_worker_and_job(worker_id, job_id):
    """Lock a worker, a job, its employer and both accounts until the transaction ends.

    In the order that ``recommendations.commute_service._locked_bases`` describes. Returns
    the worker and the job as they are then, or ``None`` for one that does not exist.
    """

    def lock(model, **where):
        # no_key: what is stored next itself refers to these rows.
        return {row.pk: row for row in model.objects.select_for_update(no_key=True).filter(**where).order_by("pk")}

    worker = lock(WorkerProfile, pk=worker_id).get(worker_id)
    job = lock(JobPost, pk=job_id).get(job_id)
    if worker is None or job is None:
        return worker, job
    employer = lock(EmployerProfile, pk=job.employer_id)[job.employer_id]
    users = lock(User, pk__in={worker.user_id, employer.user_id})
    worker.user, employer.user, job.employer = users[worker.user_id], users[employer.user_id], employer
    return worker, job


def create_application(worker_id, job_id, **values):
    """Apply to a job, if that is allowed at the moment when the application is stored.

    A change of the job or its employer either is finished before, and is then seen here,
    or waits until the application exists.
    """

    try:
        with transaction.atomic():
            worker, job = lock_worker_and_job(worker_id, job_id)
            if worker is None:
                raise ValidationError(message("worker_profile_required"))
            if job is None:
                raise ValidationError(message("application_job_closed"))
            if not worker.user.is_active or worker.user.role != User.Role.WORKER:
                raise ValidationError(message("worker_profile_required"))
            check_open_for_applications(job)
            return Application.objects.create(worker=worker, job=job, **values)
    except IntegrityError:
        # The constraint decides between simultaneous requests.
        raise ValidationError(message("application_duplicate"))


@transaction.atomic
def transition_application_status(application, new_status, *, actor):
    """Move `application` to `new_status` on behalf of `actor`.

    Raises `django.core.exceptions.ValidationError` if `actor` is not a
    participant in the application, or if the transition is not legal for
    that participant from the application's current status.
    """

    if application.pk is None:
        raise ValidationError("Cannot transition an unsaved application.")

    # Always make the decision from the latest database state and hold a row
    # lock until the write commits. Without this, two stale requests can both
    # validate from APPLIED and the later save can overwrite a terminal
    # transition made by the first request.
    try:
        locked_application = (
            Application.objects.select_for_update()
            .select_related("worker__user", "job__employer__user")
            .get(pk=application.pk)
        )
    except Application.DoesNotExist:
        raise ValidationError(message("application_gone"))

    current_status = locked_application.status

    if actor.id == locked_application.worker.user_id:
        allowed_targets = WORKER_ALLOWED_TRANSITIONS.get(current_status, set())
    elif actor.id == locked_application.job.employer.user_id:
        allowed_targets = EMPLOYER_ALLOWED_TRANSITIONS.get(current_status, set())
    else:
        raise ValidationError(message("application_not_participant"))

    if new_status not in allowed_targets:
        raise ValidationError(
            message(
                "application_transition_not_allowed",
                from_status=str(current_status),
                to_status=str(new_status),
            )
        )

    locked_application.status = new_status
    locked_application.save(update_fields=["status", "updated_at"])

    # Keep the caller's instance current because API views serialize the
    # object they passed in after this service returns.
    application.status = locked_application.status
    application.updated_at = locked_application.updated_at
    return application


# ---------------------------------------------------------------------
# Week 5 - ratings
# ---------------------------------------------------------------------

def submit_rating(application, *, reviewer, score, review_text=""):
    """Create a `Rating` from `reviewer` for the other participant of
    `application`.

    Only allowed once an application has reached `COMPLETED` - there is
    no completed engagement to rate before then. `direction` and
    `reviewed_user` are derived from which side of the application
    `reviewer` is on, never taken from client input, so a participant can
    only ever rate the other side. Raises `ValidationError` if the
    application is not completed, if `reviewer` is not a participant, or
    if that direction has already been rated for this application (the
    `unique_rating_per_application_direction` constraint is the
    authoritative guard; the pre-check here just gives a friendlier
    error than an `IntegrityError`).
    """

    if application.status != Application.Status.COMPLETED:
        raise ValidationError(message("rating_not_completed"))

    if reviewer.id == application.worker.user_id:
        direction = Rating.Direction.WORKER_TO_EMPLOYER
        reviewed_user = application.job.employer.user
    elif reviewer.id == application.job.employer.user_id:
        direction = Rating.Direction.EMPLOYER_TO_WORKER
        reviewed_user = application.worker.user
    else:
        raise ValidationError(message("application_not_participant"))

    if Rating.objects.filter(application=application, direction=direction).exists():
        raise ValidationError(message("rating_duplicate"))

    try:
        return Rating.objects.create(
            application=application,
            reviewer=reviewer,
            reviewed_user=reviewed_user,
            direction=direction,
            score=score,
            review_text=review_text,
        )
    except IntegrityError:
        raise ValidationError(message("rating_duplicate"))


def get_rating_summary(user):
    """(average_rating, rating_count) across every rating `user` has
    received, in either direction. `average_rating` is `None` (never
    invented, e.g. as 0) when `user` has no ratings yet - this is the
    cold-start case `recommendations.services` keeps isolated from."""

    aggregate = Rating.objects.filter(reviewed_user=user).aggregate(
        average_rating=Avg("score"), rating_count=Count("id")
    )

    average_rating = aggregate["average_rating"]

    return (
        round(average_rating, 2) if average_rating is not None else None,
        aggregate["rating_count"],
    )
