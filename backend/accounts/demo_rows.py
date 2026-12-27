"""Shared by the commands that write demo data."""

from django.contrib.auth import get_user_model

from jobs.models import JobPost
from profiles.models import EmployerProfile, WorkerProfile


def lock_demo_rows(users):
    """Lock what a rerun will write for these accounts, before it writes anything.

    The commands write accounts first, but recommendations/commute_service.py locks them
    last. Without its order here (workers, jobs, employers, accounts), the two could wait
    for each other, and PostgreSQL would end one of them. Needs a transaction.
    """

    for rows in (
        WorkerProfile.objects.filter(user__in=users),
        JobPost.objects.filter(employer__user__in=users),
        EmployerProfile.objects.filter(user__in=users),
        get_user_model().objects.filter(pk__in=users),
    ):
        # Only the rows themselves, not those of joined tables.
        locked = rows.select_for_update(of=("self",), no_key=True)
        list(locked.order_by("pk").values_list("pk"))
