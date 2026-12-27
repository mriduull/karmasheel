import json
import os
from pathlib import Path

import dj_database_url
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor

from accounts import recovery

SOURCE = "recovery_source"
OPEN_ITEMS = 3  # exit code

ACTIONS = {
    "withdraw_consent": ("routing consents to withdraw", "consent"),
    "remove_confirmation": ("commute confirmations to remove", "confirmation"),
    "end_confirmation": ("commute confirmations to end, because the job has moved", "confirmation"),
    "delete_account": ("accounts to delete again", "user"),
    "delete_worker_profile": ("worker profiles to delete again", "worker profile"),
    "delete_employer_profile": ("employer profiles to delete again", "employer profile"),
    "block_account": ("accounts to block", "user"),
    "clear_worker_place": ("workers whose place is removed", "worker profile"),
    "clear_employer_place": ("employers whose place is removed", "employer profile"),
    "delete_job": ("jobs to delete again", "job"),
    "move_job": ("jobs that get their later workplace", "job"),
    "close_job": ("jobs to close", "job"),
}
SUSPENDED = {
    recovery.ACCOUNTS: "THE WHOLE BACKEND. The application cannot tell which restored accounts were deleted.",
    recovery.LOCATIONS: (
        "everything that uses or shows a saved place: both routing flags, /api/recommendations/jobs/,\n"
        "    /api/recommendations/opportunities/, browsing with an access token, and the public jobs.\n"
        "    If these cannot be blocked one by one, THE WHOLE BACKEND."),
}


class Command(BaseCommand):
    help = (
        "After a backup was restored: compare it with the damaged database and bring back withdrawals, deletions "
        "and removed places. Only reports unless --apply is given. Never opens the service. "
        "See docs/ROAD_ROUTING_ROLLOUT.md, 'Restore the database'."
    )

    def add_arguments(self, parser):
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument("--source-name", help="The damaged database, on the same server with the same login.")
        source.add_argument("--source-from-env", action="store_true",
                            help="The damaged database is in RECOVERY_SOURCE_URL.")
        source.add_argument("--no-source", action="store_true", help="There is no damaged database to compare with.")
        parser.add_argument("--records", type=Path, help="JSON file with what people know about deletions and removals.")
        parser.add_argument("--assume-withdrawn", action="store_true",
                            help="Keep no consent and no confirmation: the last writes of the source may be missing.")
        parser.add_argument("--apply", metavar="RESTORED_DATABASE",
                            help="Write the changes. Repeat the name of the restored database.")
        parser.add_argument("--list", type=int, default=20, metavar="N", help="Most IDs to show of each kind (default 20).")

    def handle(self, *args, **options):
        self.most = max(options["list"], 0)
        if settings.ROAD_MATCHING_ENABLED or settings.GEOAPIFY_ROUTING["ENABLED"]:
            raise CommandError("Set ROAD_MATCHING_ENABLED and GEOAPIFY_ROUTING_ENABLED to False first.")
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            raise CommandError("The restored database is not migrated. Run migrate first.")
        name = connection.settings_dict["NAME"]
        if options["apply"] and options["apply"] != str(name):
            raise CommandError(f"This is the database {name}, not {options['apply']}. Nothing was changed.")
        later = None if options["no_source"] else self._read_source(options)

        with transaction.atomic():
            if options["apply"]:
                self._refuse_other_connections()
            restored = recovery.read_state()
            records = self._read_records(options["records"], restored)
            choices = {"later": later, "records": records, "assume_withdrawn": options["assume_withdrawn"]}
            try:
                plan = recovery.make_plan(restored, **choices)
            except recovery.SourceError as error:
                raise CommandError(str(error)) from None
            self._report(name, restored, later, plan, {**options, "complete": records["complete"]})
            if options["apply"]:
                recovery.apply(plan)
                plan = recovery.make_plan(recovery.read_state(), **self._still_known(choices))
                if any(plan.actions.values()):
                    raise CommandError("The result is not as planned. Nothing was changed.")
        self._finish(plan, applied=bool(options["apply"]))

    def _still_known(self, choices):
        # Somebody who was deleted has no entry any more that could be checked.
        now = recovery.read_state().tables
        records = {name: ({pk: said for pk, said in entries.items() if pk in now["jobs" if name == "jobs" else "users"]}
                          if isinstance(entries, dict) else entries) for name, entries in choices["records"].items()}
        for pk, said in list(records["accounts"].items()):
            if said == recovery.PROFILE_DELETED:
                records["accounts"][pk] = recovery.KEPT
        return {**choices, "records": records}

    def _read_source(self, options):
        if options["source_name"]:
            config = {**connection.settings_dict, "NAME": options["source_name"]}
        else:
            url = os.getenv("RECOVERY_SOURCE_URL", "").strip()
            if not url:
                raise CommandError("RECOVERY_SOURCE_URL is not set.")
            try:
                config = dj_database_url.parse(url, ssl_require=settings.DATABASES["default"].get(
                    "OPTIONS", {}).get("sslmode") == "require")
            except ValueError:
                raise CommandError("RECOVERY_SOURCE_URL is not a database URL.") from None  # do not quote it
        if config["ENGINE"] != "django.db.backends.postgresql" or connection.vendor != "postgresql":
            raise CommandError("Both databases must be PostgreSQL.")
        # The source is evidence: this connection cannot write.
        read_only = {**config.get("OPTIONS", {}), "options": "-c default_transaction_read_only=on"}
        connections.settings[SOURCE] = connections.configure_settings({
            "default": settings.DATABASES["default"], SOURCE: {**config, "OPTIONS": read_only, "CONN_MAX_AGE": 0},
        })[SOURCE]
        source = connections[SOURCE]
        try:
            if self._identity(source) == self._identity(connection):
                raise CommandError("The source is the restored database itself.")
            return recovery.read_state(SOURCE)
        except DatabaseError as error:
            raise CommandError(f"The source cannot be opened ({type(error).__name__}).") from None
        finally:
            source.close()
            del connections[SOURCE]
            del connections.settings[SOURCE]

    @staticmethod
    def _identity(database):
        with database.cursor() as cursor:
            cursor.execute(
                "SELECT oid, pg_postmaster_start_time() FROM pg_database WHERE datname = current_database()")
            return cursor.fetchone()

    @staticmethod
    def _refuse_other_connections():
        with connection.cursor() as cursor:
            if connection.vendor != "postgresql":
                return
            cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                           "AND pid <> pg_backend_pid() AND backend_type = 'client backend'")
            others = cursor.fetchone()[0]
        if others:
            raise CommandError(f"{others} other connections use this database. Stop the backend first.")

    @staticmethod
    def _read_records(path, restored):
        try:
            return recovery.check_records(json.loads(path.read_text()) if path else {}, restored)
        except OSError as error:
            raise CommandError(f"The records cannot be read ({type(error).__name__}).") from None
        except ValueError as error:  # also of the JSON
            raise CommandError(f"The records are not usable: {error}") from None

    def _report(self, name, restored, later, plan, options):
        write = self.stdout.write
        write(f"Restored database: {name}, last change {restored.last_change or 'unknown'}")
        write(f"Later source: last change {later.last_change or 'unknown'}" if later else "Later source: none")
        write(f"Media folder, where photos of deleted workers are deleted too: {settings.MEDIA_ROOT}")
        if plan.unreadable:
            write(self.style.WARNING(f"Not usable in the source (empty or not readable): {', '.join(plan.unreadable)}"))
        write("\nWill be changed:" if options["apply"] else "\nWould be changed:")
        for action, (label, kind) in ACTIONS.items():
            ids = plan.actions.get(action)
            if ids:
                write(f"  {len(ids)} {label}: {kind} {self._ids(ids)}")
        if not any(plan.actions.values()):
            write("  nothing")
        if plan.unverified_since:
            write(self.style.WARNING("Look at these employers: verified in the backup but not later. "
                                     f"Not changed: employer profile {self._ids(plan.unverified_since)}"))
        if plan.not_reopened:
            write(f"Stay closed, although they are active in the source: job {self._ids(plan.not_reopened)}")
        if options["records"] and options["complete"]:
            write("Trusted without a source: the record names every deletion, removal and closed job of: "
                  + ", ".join(sorted(options["complete"])))
        if later and later.last_request:
            write(f"Last routing request in the source: {later.last_request}. "
                  "Keep routing off for at least 24 hours after it.")

    def _finish(self, plan, applied):
        write = self.stdout.write
        write("\nThe changes were made." if applied else "\nNothing was changed. This was only a report.")
        for category, items in plan.open.items():
            if not items:
                write(f"{category.capitalize()}: no open item. Not proof that the source had every deletion and removal.")
                continue
            reasons = {}
            for kind, pk, reason in items:
                reasons.setdefault((kind, reason), []).append(pk)
            write(self.style.ERROR(f"{category.capitalize()}: NOT RECONCILED, {len(items)} open items"))
            for (kind, reason), ids in reasons.items():
                write(f"  {reason}: {kind} {self._ids(ids)}")
            write(f"  Stays suspended: {SUSPENDED[category]}")
        write("\nTHE SERVICE STAYS CLOSED. This command never opens it. Before anything opens, a named person confirms in\n"
              "writing, for deleted accounts and for removed places separately, until when the source is complete, and that\n"
              "nothing was deleted or removed after that.")
        if not plan.is_settled:
            raise CommandError("There are open items.", returncode=OPEN_ITEMS)

    def _ids(self, ids):
        ids = sorted(ids)
        return ", ".join(map(str, ids[:self.most])) + (f" and {len(ids) - self.most} more" if len(ids) > self.most else "")
