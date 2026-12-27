"""Ends commute confirmations when a job gets another workplace or employer.

In the transaction of the change, for the API, the admin and commands.
``QuerySet.update()`` sends no signal; what is read is then still compared with the job.
"""

from django.db.models.signals import post_save
from django.dispatch import receiver

from jobs.models import JobPost

from .commute_confirmations import end_for_changed_workplace


@receiver(post_save, sender=JobPost)
def job_saved(sender, instance, created, **kwargs):
    if not created:
        end_for_changed_workplace(instance.pk)
