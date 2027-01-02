from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from . import commute_consent
from .models import WorkerProfile
from .photo_storage import delete_photo_after_commit


LOCATION = ("address", "latitude", "longitude")


def _saved(profile):
    # Locked, so that it is what the change really replaces, and a permission waits.
    rows = WorkerProfile._base_manager.select_for_update().filter(pk=profile.pk)
    return rows.values(*LOCATION, "location_revision").first()


@receiver(pre_save, sender=WorkerProfile)
def remember_location(sender, instance, raw, update_fields, **kwargs):
    touches = update_fields is None or not {*LOCATION, "location_revision"}.isdisjoint(update_fields)
    before = None if raw or not touches or instance.pk is None else _saved(instance)
    instance._location_before = before
    if before is not None:
        # Saving writes back every field. An older instance must not undo a newer count.
        instance.location_revision = before["location_revision"]


@receiver(post_save, sender=WorkerProfile)
def note_another_location(sender, instance, **kwargs):
    """Count the change and end the permission, which is for the checked location only.

    In the transaction of the change. Going back to an earlier location is one more
    change: it neither restores a permission nor makes an earlier check count again. ``QuerySet.update()`` sends no signal, so no code may use it for a location.
    """

    before = instance.__dict__.pop("_location_before", None)
    # Read again: the instance may still hold text or more digits.
    if before is not None and before != _saved(instance):
        instance.location_revision = before["location_revision"] + 1
        WorkerProfile._base_manager.filter(pk=instance.pk).update(location_revision=instance.location_revision)
        commute_consent.withdraw(instance)


@receiver(pre_delete, sender=WorkerProfile)
def delete_photo_with_profile(sender, instance, using, **kwargs):
    """Also covers deleting the account and bulk deletion in the admin."""

    # The photo may have been replaced since this instance was loaded.
    name = (
        sender._base_manager.using(using)
        .select_for_update()
        .filter(pk=instance.pk)
        .values_list("profile_photo", flat=True)
        .first()
    )
    delete_photo_after_commit(sender, name, using)
