"""A worker's own statement that they can travel to the workplace of one job.

Only the worker makes it, and only by asking for it: no route, score, application or
routing permission creates, changes or ends one. It is the only thing that an employer
learns about a commute (docs/ROAD_MATCHING_INTEGRATION.md, section 5). Nothing here may
import the routing code.

It holds for one place of one job of one employer. ``signals.py`` ends it for good when
any of these changes, and a different place is never accepted when it is read.
"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from accounts.models import User
from config.api_messages import message
from jobs.models import JobPost
from jobs.services import is_accepting_employer
from profiles.models import EmployerProfile

from .models import Application, CommuteConfirmation
from .services import lock_worker_and_job

WORKPLACE = ("employer_id", "address", "latitude", "longitude")
_CURRENT = {name: F(f"job__{name}") for name in WORKPLACE}
# After these, a passed deadline no longer matters to the worker.
_RUNNING = {
    Application.Status.APPLIED, Application.Status.SHORTLISTED, Application.Status.CONTACTED,
    Application.Status.HIRED,
}


class WorkplaceChanged(Exception):
    """The job no longer has the place or the employer that the worker has seen."""


def confirmed_workers(job, worker_ids, viewer):
    """Those of these workers who have confirmed their commute to this job, where it is now.

    ``None`` if ``viewer``, a user, may not know: then not even "not confirmed" may be shown.
    Everything that anybody but the worker sees of confirmations comes from here, and it
    alone decides who that is: the present employer of the job, with an active and
    verified employer account. What else they may still do, such as ending old
    applications, does not matter. The database is asked, not the objects of the caller.
    Why the others are missing must not be told.
    """

    # Only what was confirmed to this very employer. Read before the check, so that a loss of
    # the right meanwhile is a refusal and never looks like "nobody has confirmed".
    confirmed = set(_valid().filter(
        job_id=job.pk, worker_id__in=worker_ids, employer__user_id=viewer.pk).values_list("worker_id", flat=True))
    return confirmed if is_present_employer(job, viewer) else None


def is_present_employer(job, viewer):
    """Whether this user is the active, verified employer of the job now. Asks the database.

    Whoever shows workers for a job asks this last, after the workers were read.
    """

    return JobPost.objects.filter(
        pk=job.pk, employer__user_id=viewer.pk, employer__user__is_active=True,
        employer__user__role=User.Role.EMPLOYER,
        employer__verification_status=EmployerProfile.VerificationStatus.VERIFIED,
    ).exists()


def confirm(worker_id, job_id, workplace):
    """Store that this worker can travel to ``workplace``, which must be that of the job now.

    It is what the worker was shown, by the names of ``WORKPLACE``, with the employer who will
    see it. The rows are locked in the usual order, so a job that moves or gets another
    employer at the same time is either seen here or ends the confirmation afterwards.
    Confirming again changes nothing.
    """

    with transaction.atomic():
        worker, job = lock_worker_and_job(worker_id, job_id)
        if worker is None or not worker.user.is_active or worker.user.role != User.Role.WORKER:
            raise ValidationError(message("worker_profile_required"))
        if job is None or not _is_open(worker, job):
            raise ValidationError(message("commute_confirmation_job_closed"))
        if any(workplace[name] != getattr(job, name) for name in WORKPLACE):
            raise WorkplaceChanged
        if _valid().filter(worker=worker, job=job).exists():
            return
        CommuteConfirmation.objects.update_or_create(worker=worker, job=job, defaults={
            **{name: getattr(job, name) for name in WORKPLACE},
            "confirmed_at": timezone.now(), "invalidated_at": None,
        })


def withdraw(worker_id, job_id):
    """End it and keep nothing. Always possible, whatever has become of the job."""

    CommuteConfirmation.objects.filter(worker_id=worker_id, job_id=job_id).delete()


def end_for_changed_workplace(job_id):
    """End the confirmations of a job that was saved, unless they are for its present place.

    Part of the transaction that has saved the job, whose row is locked by then.
    """

    place = JobPost.objects.filter(pk=job_id).values(*WORKPLACE).get()
    CommuteConfirmation.objects.filter(job_id=job_id, invalidated_at=None).exclude(**place).update(
        invalidated_at=timezone.now())


def describe(worker, job_id):
    """What the worker sees about one job, or ``None`` if it is hidden from them."""

    job = JobPost.objects.select_related("employer__user").filter(pk=job_id).first()
    row = CommuteConfirmation.objects.filter(worker=worker, job_id=job_id).first()
    if job is None:
        return None
    is_open = _is_open(worker, job)
    if not (is_open or row or Application.objects.filter(worker=worker, job=job).exists()
            or (job.status == JobPost.Status.ACTIVE and is_accepting_employer(job.employer))):
        return None
    return _state(job, row, is_open)


def describe_all(worker):
    """Every confirmation that the worker has not withdrawn, also for closed jobs."""

    rows = CommuteConfirmation.objects.filter(worker=worker).select_related("job__employer__user").order_by("-pk")
    return [_state(row.job, row, _is_open(worker, row.job)) for row in rows]


def _state(job, row, is_open):
    confirmed = row is not None and row.invalidated_at is None and all(
        getattr(row, name) == getattr(job, name) for name in WORKPLACE)
    status = ("commute_confirmation_active" if confirmed else
              "commute_confirmation_none" if row is None else "commute_confirmation_workplace_changed")
    return {
        "job": job.pk,
        "job_title": job.title,
        # Who sees it. Not for jobs that are hidden now, unless it is confirmed to them.
        "employer_name": _public_name(job.employer) if is_open or confirmed else None,
        "commute": "confirmed" if confirmed else "not_confirmed",
        "confirmed_at": row.confirmed_at if confirmed else None,
        "workplace_changed": row is not None and not confirmed,
        "can_confirm": is_open and not confirmed,
        # To be shown, and sent back to confirm it. Not for jobs that are hidden now.
        "workplace": {name: getattr(job, name) for name in WORKPLACE} if is_open else None,
        "message": message(status),
        "notice": message("commute_confirmation_notice"),
    }


def _public_name(employer):
    """Never the name of a person: workers do not see it elsewhere either. But two employers
    without an organization must not look the same here."""

    return employer.organization_name or f"Employer {employer.pk}"


def _valid():
    return CommuteConfirmation.objects.filter(invalidated_at=None, **_CURRENT)


def _is_open(worker, job):
    """Whether the worker may confirm now: they may apply to the job, or have done so."""

    if job.status != JobPost.Status.ACTIVE or not is_accepting_employer(job.employer):
        return False
    return job.application_deadline is None or job.application_deadline > timezone.now() or (
        Application.objects.filter(worker=worker, job=job, status__in=_RUNNING).exists())
