"""A worker's permission to have commutes worked out by an outside provider.

It has nothing to do with the browser's location permission, a saved address or a
complete profile, nor with a commute that a worker confirms to an employer: only the worker can give it, and only by agreeing to a version of
the notice (``commute_consent_notice`` in config/api_messages.json).
"""

from django.db import transaction
from django.utils import timezone

from .models import CommuteConsent, WorkerProfile

# What the worker has checked. The revision tells a location from the same one before it
# was changed and changed back. It starts again with a new profile, so ``agree`` also
# compares the id of the profile, which is never used twice.
REVIEWED = ("address", "latitude", "longitude", "location_revision")

# Raise it whenever the notice changes its meaning. Earlier permissions then no
# longer count, and workers have to be asked again.
# 2: employers can see whether a commute looks workable.
# 3: they cannot. Workers may confirm a commute themselves, without this permission
#    (applications/commute_confirmations.py).
# 4: rewritten in both languages. It says what suggestions lack without the permission,
#    no longer that refusing does not lower them.
POLICY_VERSION = 4


class OutdatedPolicy(Exception):
    """The worker agreed to another version than the current one."""


class LocationChanged(Exception):
    """The location or the whole profile is not the one that the worker checked, or none is saved."""


def agree(worker, policy_version, reviewed_location):
    """Give the permission for the saved location that the worker has checked.

    The only way for a request of a worker. The lock makes a change of the profile
    wait, so the location cannot change between the comparison and the permission.
    """

    with transaction.atomic():
        saved = WorkerProfile.objects.select_for_update().only(*REVIEWED).filter(pk=worker.pk).first()
        # None: deleted since the request loaded it.
        if saved is None or saved.pk != reviewed_location["profile_id"]:
            raise LocationChanged
        if any(getattr(saved, field) != reviewed_location[field] for field in REVIEWED):
            raise LocationChanged
        return grant(worker, policy_version)


def grant(worker, policy_version):
    """Give the permission. Giving it again changes nothing. Requests use ``agree``."""

    if policy_version != POLICY_VERSION:
        raise OutdatedPolicy
    with transaction.atomic():
        active = _locked_active(worker)
        if active is not None and active.policy_version != POLICY_VERSION:
            _end(active)
            active = None
        return active or CommuteConsent.objects.create(worker=worker, policy_version=POLICY_VERSION)


def withdraw(worker):
    """End the permission. The saved location stays as it is.

    Also called when another location is saved (signals.py).
    """

    with transaction.atomic():
        active = _locked_active(worker)
        if active is not None:
            _end(active)


def latest(worker):
    return CommuteConsent.objects.filter(worker=worker).order_by("-pk").first()


def is_valid(consent):
    return (
        consent is not None
        and consent.withdrawn_at is None
        and consent.policy_version == POLICY_VERSION
    )


def _locked_active(worker):
    # The lock of the profile also makes storing a commute wait (commute_service.py).
    WorkerProfile.objects.select_for_update().only("pk").get(pk=worker.pk)
    return CommuteConsent.objects.filter(worker=worker, withdrawn_at=None).first()


def _end(consent):
    consent.withdrawn_at = timezone.now()
    consent.save(update_fields=["withdrawn_at"])
