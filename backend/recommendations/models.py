"""Storage of road routing (route_service.py and commute_service.py).

No table holds a coordinate, an address, a request or an answer of the provider. Points
and pairs are keyed fingerprints (HMAC). Nothing here is shown in the admin.
"""

import uuid

from django.db import models
from django.db.models import Q


class CachedRoute(models.Model):
    """The road distance from one point to another. The way back is another row."""

    class Status(models.TextChoices):
        OK = "ok"
        NO_ROUTE = "no_route"

    # Of both points, the mode, the provider and the request options.
    key = models.CharField(max_length=64, primary_key=True)
    # Of each point alone, to forget every route of a place (forget_location).
    origin_key = models.CharField(max_length=64, db_index=True)
    destination_key = models.CharField(max_length=64, db_index=True)
    status = models.CharField(max_length=8, choices=Status)
    distance_metres = models.FloatField(null=True)
    duration_seconds = models.FloatField(null=True)
    snapped_metres = models.FloatField(null=True)
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="cached_route_measured_or_unknown",
                # A comparison with NULL is unknown, which a constraint accepts.
                condition=Q(status="ok", distance_metres__isnull=False, duration_seconds__isnull=False,
                            distance_metres__gte=0, duration_seconds__gte=0)
                | Q(status="no_route", distance_metres=None, duration_seconds=None, snapped_metres=None),
            ),
        ]


class RouteRequest(models.Model):
    """One provider request and the credits it may cost. The credit ledger.

    Reserved, then authorized just before the request is sent, then finished. Each
    step happens once. Without ``authorized_at`` nothing was sent. With it but without
    ``finished_at`` the request is running, or its process died or is suspended:
    nobody knows whether it was sent, so the row is never deleted automatically.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    pair_count = models.PositiveIntegerField()
    reserved_credits = models.PositiveIntegerField()
    credits = models.PositiveIntegerField()  # what counts now
    outcome = models.CharField(max_length=32, blank=True)  # a RouteStatus
    reserved_at = models.DateTimeField()
    lease_expires_at = models.DateTimeField()
    authorized_at = models.DateTimeField(null=True)
    # Random, made when the request is authorized. Whoever knows it may finish it.
    permit = models.UUIDField(null=True, unique=True)
    finished_at = models.DateTimeField(null=True)
    # For a place that somebody entered (browsing.py), not for the home of a worker.
    for_visitor = models.BooleanField(default=False)


class VisitorSearch(models.Model):
    """One search by road from a place that somebody entered, to limit each address.

    Only a keyed fingerprint of the address, without the place or who it was. Rows are deleted
    after a day, by the next search or by ``prune_routes``.
    """

    address_key = models.CharField(max_length=64)
    searched_at = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [models.Index(fields=["address_key", "searched_at"], name="visitor_search_by_address")]


class RouteClaim(models.Model):
    """A pair that one request is looking up. Only its owner may store the result."""

    key = models.CharField(max_length=64, primary_key=True)
    origin_key = models.CharField(max_length=64, db_index=True)
    destination_key = models.CharField(max_length=64, db_index=True)
    request = models.ForeignKey(RouteRequest, on_delete=models.CASCADE, related_name="claims")


class RouteGate(models.Model):
    """A single row. Whoever updates it may change the ledger, one at a time."""

    uses = models.PositiveBigIntegerField(default=0)


class RoutingRevision(models.Model):
    """Counts the changes of a worker or a job that matter for routing.

    Kept apart from both, because saving them writes back every field and could undo
    a newer count. Without a row the revision is 0.
    """

    worker = models.OneToOneField("profiles.WorkerProfile", on_delete=models.CASCADE, null=True)
    job = models.OneToOneField("jobs.JobPost", on_delete=models.CASCADE, null=True)
    revision = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="routing_revision_of_worker_or_job",
                condition=Q(worker__isnull=False, job=None) | Q(worker=None, job__isnull=False),
            ),
        ]


class CommuteUse(models.Model):
    """That a commute of this worker to this job uses a measurement, and on what basis.

    ``CachedRoute`` holds measurements that several people may share. This row is the
    link of one worker to one of them. It is not a permission: commute_service.py
    checks the current state every time.
    """

    class Context(models.TextChoices):  # routing for employers is retired
        WORKER = "worker"

    worker = models.ForeignKey("profiles.WorkerProfile", on_delete=models.CASCADE, related_name="+")
    job = models.ForeignKey("jobs.JobPost", on_delete=models.CASCADE, related_name="+")
    context = models.CharField(max_length=8, choices=Context)
    consent = models.ForeignKey("profiles.CommuteConsent", on_delete=models.CASCADE, related_name="+")
    worker_revision = models.PositiveBigIntegerField()
    job_revision = models.PositiveBigIntegerField()
    mode = models.CharField(max_length=16)
    key = models.CharField(max_length=64, db_index=True)  # of the CachedRoute
    # A keyed fingerprint of everything above and of both exact places. Two workers at
    # the same place have different ones.
    basis = models.CharField(max_length=64)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["worker", "job", "context"], name="one_use_for_each_commute"),
        ]
