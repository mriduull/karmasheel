from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .models import WorkerProfile
from .photo_storage import delete_photo_after_commit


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
