"""Brings the decisions that people made after a backup back into the restored database.

Used by ``manage.py reconcile_restored_database``; the whole procedure is in
docs/ROAD_ROUTING_ROLLOUT.md, "Restore the database". A restored backup has forgotten every
withdrawal, deletion and removed place since it was made. ``make_plan`` compares it with a
later source, normally the damaged database, and ``apply`` writes the result.

The rule: whatever is not shown to be still wanted is taken away, hidden or left open for a
person. Nothing here gives a permission, opens an account or shows a place again.

- A consent or confirmation counts only if the source has the very same one, still valid.
- A missing row is no proof of a deletion, because rows can be lost by the damage. Only the
  history of the administration or a record of a person is. Without one, the account is blocked
  and stays an open item.
- A profile is the same only with the same ID and time of creation. A new one of the same account
  shows that the restored one was deleted, and does not stand for it.
- A row that is there is no proof either that nothing was removed after it was written. So the
  plan never says that it is complete: a person has to know until when the source is.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from django.contrib.admin.models import DELETION, LogEntry
from django.db import DatabaseError, transaction
from django.db.models import Max
from django.utils import timezone

from accounts.models import User
from applications.commute_confirmations import WORKPLACE
from applications.models import CommuteConfirmation
from jobs.models import JobPost
from profiles.models import CommuteConsent, EmployerProfile, WorkerProfile
from recommendations.models import RouteRequest

PLACE = ("address", "latitude", "longitude")
ACCOUNTS, LOCATIONS = "accounts", "locations"
DELETED, PROFILE_DELETED, REMOVED, KEPT = "deleted", "profile_deleted", "removed", "kept"
CLOSED, ACTIVE = "closed", "active"

# What a person may state, by the section of the record file. All by ID.
RECORDS = {
    "accounts": {DELETED, PROFILE_DELETED, KEPT},  # user
    "locations": {REMOVED, KEPT},  # user
    "jobs": {DELETED, CLOSED, ACTIVE, KEPT},  # job; "kept" does not say whether it was closed
}

_TABLES = {
    "users": (User, ("date_joined", "is_active")),
    "workers": (WorkerProfile, ("user_id", "created_at", "updated_at", *PLACE)),
    "employers": (EmployerProfile, ("user_id", "created_at", "updated_at", "verification_status", *PLACE)),
    "jobs": (JobPost, ("created_at", "updated_at", "status", *WORKPLACE)),
    "consents": (CommuteConsent, ("worker_id", "policy_version", "granted_at", "withdrawn_at")),
    "confirmations": (CommuteConfirmation, ("worker_id", "job_id", "confirmed_at", "invalidated_at", *WORKPLACE)),
}


class RecordError(ValueError):
    """The record file does not say what it should."""


class SourceError(ValueError):
    """The source is not a later state of the restored database."""


@dataclass
class State:
    """What matters of one database. A table is ``None`` if it could not be read."""

    tables: dict
    deleted: dict  # (model name, ID) -> when, from the history of the administration
    last_change: object = None
    last_request: object = None


@dataclass
class Plan:
    # What to do -> the IDs of the rows, each once. The values are only needed by ``apply``.
    actions: dict = field(default_factory=lambda: defaultdict(dict))
    # ACCOUNTS or LOCATIONS -> [(kind of row, ID, reason)]: only a person can settle these.
    open: dict = field(default_factory=lambda: {ACCOUNTS: [], LOCATIONS: []})
    unreadable: list = field(default_factory=list)
    unverified_since: list = field(default_factory=list)  # employers who are verified only in the backup
    not_reopened: list = field(default_factory=list)  # jobs that are closed in the backup and active in the source

    @property
    def is_settled(self):
        return not any(self.open.values())


def read_state(using="default"):
    tables = {name: _read(using, model, fields) for name, (model, fields) in _TABLES.items()}
    times = [row[name] for rows in tables.values() if rows for row in rows.values()
             for name in ("date_joined", "updated_at", "granted_at", "withdrawn_at", "confirmed_at", "invalidated_at")
             if row.get(name)]
    names = {("accounts", "user"): "user", ("profiles", "workerprofile"): "worker",
             ("profiles", "employerprofile"): "employer", ("jobs", "jobpost"): "job"}
    log = _guarded(using, lambda: list(
        LogEntry.objects.using(using).filter(action_flag=DELETION, content_type__model__in=[m for _, m in names])
        .values_list("content_type__app_label", "content_type__model", "object_id", "action_time"))) or []
    deleted = {(names[app, model], int(pk)): when for app, model, pk, when in log
               if (app, model) in names and str(pk).isdigit()}
    return State(tables, deleted, max(times, default=None), _guarded(
        using, lambda: RouteRequest.objects.using(using).aggregate(last=Max("authorized_at"))["last"]))


def check_records(records, restored):
    """Refuse a record that is misspelt or about nobody, instead of ignoring it."""

    if not isinstance(records, dict) or not set(records) <= {*RECORDS, "complete"}:
        raise RecordError(f"Expected only these sections: {', '.join([*RECORDS, 'complete'])}.")
    complete = records.get("complete", [])
    if not isinstance(complete, list) or not set(map(str, complete)) <= set(RECORDS):
        raise RecordError(f"'complete' must be a list of: {', '.join(RECORDS)}.")
    result = {"complete": set(complete)}
    for section, allowed in RECORDS.items():
        entries = records.get(section, {})
        if not isinstance(entries, dict):
            raise RecordError(f"'{section}' must map IDs to decisions.")
        known = restored.tables["jobs" if section == "jobs" else "users"]
        for pk, decision in entries.items():
            if not str(pk).isdigit() or int(pk) not in known:
                raise RecordError(f"'{section}': the restored database has no ID {pk!r}.")
            if not isinstance(decision, str) or decision not in allowed:
                raise RecordError(f"'{section}', ID {pk}: expected one of {', '.join(sorted(allowed))}.")
        result[section] = {int(pk): decision for pk, decision in entries.items()}
    return result


def make_plan(restored, later=None, records=None, assume_withdrawn=False):
    """What has to change in ``restored``. Reads nothing and writes nothing.

    ``later`` is the state of the source, or ``None`` without one. ``records`` come from
    ``check_records``. With ``assume_withdrawn`` no consent or confirmation is kept.
    """

    plan = Plan()
    records = records or check_records({}, restored)
    source, deleted = _usable(restored, later, plan), later.deleted if later else {}
    gone = _accounts(plan, restored.tables, source, records, deleted)
    _locations(plan, restored.tables, source, records, gone)
    _jobs(plan, restored.tables, source, records, deleted, gone)
    _permissions(plan, restored.tables, source, assume_withdrawn)
    return plan


def apply(plan):
    """Write a plan to the default database, all of it or nothing. It can be repeated.

    Rows are saved and deleted one by one, so that everything that hangs on them (signals,
    stored commutes, photos) ends in the same way as when people did it themselves.
    """

    now = timezone.now()
    with transaction.atomic():
        for pk, when in plan.actions["withdraw_consent"].items():
            consent = CommuteConsent.objects.get(pk=pk)
            consent.withdrawn_at = when or now
            consent.save(update_fields=["withdrawn_at"])
        CommuteConfirmation.objects.filter(pk__in=plan.actions["remove_confirmation"]).delete()
        for pk, when in plan.actions["end_confirmation"].items():
            CommuteConfirmation.objects.filter(pk=pk).update(invalidated_at=when)
        _each(JobPost, plan.actions["delete_job"], lambda job: job.delete())
        for pk, place in plan.actions["move_job"].items():
            _change(JobPost, pk, place)
        for pk in plan.actions["close_job"]:
            _change(JobPost, pk, {"status": JobPost.Status.CLOSED})
        for name, model in (("clear_worker_place", WorkerProfile), ("clear_employer_place", EmployerProfile)):
            for pk, values in plan.actions[name].items():
                _change(model, pk, values)
        _each(WorkerProfile, plan.actions["delete_worker_profile"], lambda row: row.delete())
        _each(EmployerProfile, plan.actions["delete_employer_profile"], lambda row: row.delete())
        for pk in plan.actions["block_account"]:
            _change(User, pk, {"is_active": False}, touch=False)
        _each(User, plan.actions["delete_account"], lambda user: user.delete())


def _accounts(plan, restored, source, records, deleted):
    """Returns the users whose other rows need no attention, because they will be deleted."""

    gone = set()
    profiles = {
        kind: (_by_user(restored[table]), None if source[table] is None else _by_user(source[table]))
        for kind, table in (("worker", "workers"), ("employer", "employers"))
    }
    for pk, row in restored["users"].items():
        said = records["accounts"].get(pk)
        found = None if source["users"] is None else source["users"].get(pk)
        is_same = found is not None and found["date_joined"] == row["date_joined"]
        if said == DELETED or (said is None and not is_same and ("user", pk) in deleted):
            plan.actions["delete_account"][pk] = None
            gone.add(pk)
            continue
        if said is None and not is_same and not (source["users"] is None and "accounts" in records["complete"]):
            reason = ("no source" if source["users"] is None
                      else "missing in the source" if found is None else "another account has this ID in the source")
            _open_account(plan, row, pk, reason, block=source["users"] is not None)
            continue
        if said == KEPT and ("user", pk) in deleted and not is_same:
            _open_account(plan, row, pk, "recorded as kept, but deleted in the administration")
            continue
        if is_same and row["is_active"] and not found["is_active"]:
            plan.actions["block_account"][pk] = None
        for kind, (ours, theirs) in profiles.items():
            if pk not in ours:
                continue
            mine, other = ours[pk], (theirs or {}).get(pk)
            was_deleted, is_there = (kind, mine["pk"]) in deleted, _is_same_profile(mine, other)
            if said == PROFILE_DELETED or (said is None and was_deleted and not is_there):
                plan.actions[f"delete_{kind}_profile"][mine["pk"]] = None
                gone.add(pk)
            elif was_deleted:
                _open_account(plan, row, pk, f"its {kind} profile was deleted in the administration, but "
                              + ("the source still has it" if is_there else "is recorded as kept"))
            elif other and not is_there:
                # A record "kept" does not settle this: the source shows that the restored one is gone.
                _open_account(plan, row, pk, f"its {kind} profile was replaced by a new one in the source")
            elif other is None and said is None and theirs is not None:
                _open_account(plan, row, pk, f"its {kind} profile is missing in the source")
    return gone


def _by_user(profiles):
    return {row["user_id"]: row for row in profiles.values()}


def _is_same_profile(one, other):
    return other is not None and all(one[name] == other[name] for name in ("pk", "created_at"))


def _open_account(plan, row, pk, reason, block=True):
    plan.open[ACCOUNTS].append(("user", pk, reason))
    if block and row["is_active"]:
        plan.actions["block_account"][pk] = None


def _locations(plan, restored, source, records, gone):
    for kind, table in (("worker", "workers"), ("employer", "employers")):
        theirs = None if source[table] is None else _by_user(source[table])
        for pk, row in restored[table].items():
            user = row["user_id"]
            if user in gone or not (row["address"] or row["latitude"] is not None or row["longitude"] is not None):
                continue
            said = records["locations"].get(user)
            found = (theirs or {}).get(user)
            empty = {}
            if said == REMOVED or (found and _point(found) != _point(row)):
                empty.update(latitude=None, longitude=None)
            if said == REMOVED or (found and found["address"] != row["address"]):
                empty["address"] = ""
            empty = {name: value for name, value in empty.items() if row[name] != value}
            if empty:
                plan.actions[f"clear_{kind}_place"][pk] = empty
            elif (not _is_same_profile(row, found) and said is None
                  and not (theirs is None and "locations" in records["complete"])):
                plan.open[LOCATIONS].append(("user", user, "no source" if theirs is None else "missing in the source"
                                             if found is None else f"another {kind} profile in the source"))
        if theirs is not None and kind == "employer":
            plan.unverified_since += [pk for pk, row in restored[table].items() if row["user_id"] in theirs
                                      and row["verification_status"] == "VERIFIED"
                                      and theirs[row["user_id"]]["verification_status"] != "VERIFIED"]


def _jobs(plan, restored, source, records, deleted, gone):
    """Workplaces are public and cannot be empty: a moved job gets its later place.

    A job that was closed later is closed again. None is ever opened: also for employers,
    closing is final (``job_reopen_not_allowed``).
    """

    for pk, row in restored["jobs"].items():
        if restored["employers"][row["employer_id"]]["user_id"] in gone:
            continue
        said = records["jobs"].get(pk)
        found = None if source["jobs"] is None else source["jobs"].get(pk)
        is_same = (found is not None and found["created_at"] == row["created_at"]
                   and found["employer_id"] == row["employer_id"])
        is_open = row["status"] == JobPost.Status.ACTIVE
        if said == DELETED or (said is None and found is None and ("job", pk) in deleted):
            plan.actions["delete_job"][pk] = None
            continue
        if is_same:
            if any(found[name] != row[name] for name in PLACE):
                plan.actions["move_job"][pk] = {name: found[name] for name in PLACE}
            was_open = found["status"] == JobPost.Status.ACTIVE
            if is_open and (not was_open or said == CLOSED):
                plan.actions["close_job"][pk] = None
            if is_open and not was_open and said == ACTIVE:
                plan.open[LOCATIONS].append(("job", pk, "recorded as active, but closed in the source"))
            if not is_open and was_open:
                plan.not_reopened.append(pk)
            continue
        is_complete = source["jobs"] is None and "jobs" in records["complete"]
        if said and found is None and ("job", pk) not in deleted:
            if is_open and said == CLOSED:
                plan.actions["close_job"][pk] = None
            elif is_open and said == KEPT and not is_complete:
                plan.open[LOCATIONS].append(("job", pk, "recorded as kept, but not whether it was closed later"))
            continue
        if not is_complete:
            plan.open[LOCATIONS].append(("job", pk, "no source" if source["jobs"] is None
                                         else "missing in the source" if found is None
                                         else "another job or employer in the source"))
            if source["jobs"] is not None and is_open:
                plan.actions["close_job"][pk] = None


def _permissions(plan, restored, source, assume_withdrawn):
    """Never an open item: what is not certain is taken away, and people are asked again."""

    for pk, row in restored["consents"].items():
        found = (source["consents"] or {}).get(pk)
        same = found and all(found[name] == row[name] for name in ("worker_id", "policy_version", "granted_at"))
        if row["withdrawn_at"] is None and (assume_withdrawn or not same or found["withdrawn_at"]):
            plan.actions["withdraw_consent"][pk] = found["withdrawn_at"] if same else None
    for pk, row in restored["confirmations"].items():
        found = (source["confirmations"] or {}).get(pk)
        same = found and all(found[name] == row[name] for name in ("worker_id", "job_id", "confirmed_at", *WORKPLACE))
        if assume_withdrawn or not same:
            plan.actions["remove_confirmation"][pk] = None
        elif row["invalidated_at"] is None and found["invalidated_at"]:
            plan.actions["end_confirmation"][pk] = found["invalidated_at"]


def _usable(restored, later, plan):
    """The tables of the source. An empty one is no evidence that everything was deleted."""

    tables = {}
    for name, rows in restored.tables.items():
        found = later.tables[name] if later else None
        # Consents and confirmations may really all be gone, and a missing one is taken away anyway.
        if later and rows and not found and (found is None or name not in ("consents", "confirmations")):
            plan.unreadable.append(name)
            found = None
        tables[name] = found if rows else (found or {})
    users = tables["users"]
    if users and not any(pk in users and users[pk]["date_joined"] == row["date_joined"]
                         for pk, row in restored.tables["users"].items()):
        raise SourceError("The source has none of the restored accounts. It belongs to another installation.")
    return tables


def _point(row):
    return row["latitude"], row["longitude"]


def _read(using, model, fields):
    return _guarded(using, lambda: {
        row["pk"]: row for row in model._base_manager.using(using).order_by("pk").values("pk", *fields).iterator()})


def _guarded(using, query):
    try:
        with transaction.atomic(using=using):
            return query()
    except DatabaseError:
        return None


def _each(model, ids, change):
    for pk in ids:
        # It may be gone already, with something that was deleted before it.
        for row in model._base_manager.filter(pk=pk):
            change(row)


def _change(model, pk, values, touch=True):
    def save(row):
        for name, value in values.items():
            setattr(row, name, value)
        row.save(update_fields=[*values, *(["updated_at"] if touch else [])])

    _each(model, [pk], save)
