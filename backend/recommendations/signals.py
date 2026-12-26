"""Ends stored commutes when a worker, a job or a permission changes.

Covers everything that saves or deletes a model: the API, the admin, the seed
commands and cascades, always in the transaction of the change. ``QuerySet.update()`` sends no signal; commute_service.py
notices such a change when it compares the current state.
"""

from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from jobs.models import JobPost
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile

from .commute_service import forget, invalidate
from .models import EmployerCommuteLabel

FIELDS = {
    WorkerProfile: ("latitude", "longitude", "transport_preference"),
    JobPost: ("latitude", "longitude", "status"),
}


def _values(model, instance):
    # Locked, so that the change is compared with what it really replaces.
    return model._base_manager.select_for_update().filter(pk=instance.pk).values_list(*FIELDS[model]).first()


@receiver(pre_save, sender=WorkerProfile)
@receiver(pre_save, sender=JobPost)
def remember(sender, instance, raw, update_fields, **kwargs):
    touches = update_fields is None or not set(FIELDS[sender]).isdisjoint(update_fields)
    instance._routing_before = None if raw or not touches or instance.pk is None else _values(sender, instance)


@receiver(post_save, sender=WorkerProfile)
@receiver(post_save, sender=JobPost)
def compare(sender, instance, **kwargs):
    before = instance.__dict__.pop("_routing_before", None)
    # Both are read from the database: the instance may still hold text or more digits.
    if before is not None and before != _values(sender, instance):
        invalidate(**{"worker_id" if sender is WorkerProfile else "job_id": instance.pk})


@receiver(post_save, sender=CommuteConsent)
def consent_changed(sender, instance, raw, **kwargs):
    if not raw:
        invalidate(worker_id=instance.worker_id)


@receiver(pre_delete, sender=WorkerProfile)
@receiver(pre_delete, sender=JobPost)
def deleted(sender, instance, **kwargs):
    forget(instance)


@receiver(pre_delete, sender=EmployerProfile)
def employer_deleted(sender, instance, **kwargs):
    # Locked, so that no label is added after Django has chosen the rows that it will delete.
    list(sender._base_manager.select_for_update().filter(pk=instance.pk).values_list("pk"))
    EmployerCommuteLabel.objects.filter(employer=instance).delete()
