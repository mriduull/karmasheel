"""Rehearse the restoration of a database, with made-up people and temporary databases.

    DB_USER=... DB_PASSWORD=... python scripts/rehearse_recovery.py

Follows docs/ROAD_ROUTING_ROLLOUT.md, "Restore the database": backup, later changes, damage, restore,
migrate, compare, write, check the API. Needs a local PostgreSQL login that may create databases. Creates only
databases with a random name of its own, and drops exactly these at the end. Reads no .env login
and sends nothing to any provider.
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

BACKEND = Path(__file__).resolve().parent.parent / "backend"
PREFIX = f"recovery_rehearsal_{secrets.token_hex(4)}_"


# In the parent: databases and commands

def environment(name, **extra):
    env = {k: v for k, v in os.environ.items()
           if not any(word in k for word in ("GROQ", "GEMINI", "GEOAPIFY", "EMBEDDINGS", "NLP", "ROUTE_", "RECOVERY"))}
    host, port = env.get("DB_HOST", "127.0.0.1"), env.get("DB_PORT", "5432")
    if host not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("Only with a local PostgreSQL.")
    login = {"DB_HOST": host, "DB_PORT": port, "DB_USER": env.get("DB_USER", "postgres"),
             "DB_PASSWORD": env.get("DB_PASSWORD", "postgres")}
    # Empty values also keep a .env file from filling them in.
    return {**env, **login, "DB_NAME": name, "DATABASE_URL": "", "PGHOST": host, "PGPORT": port,
            "PGUSER": login["DB_USER"], "PGPASSWORD": login["DB_PASSWORD"], "GEOAPIFY_ROUTING_API_KEY": "",
            "GEOAPIFY_ROUTING_ENABLED": "False", "ROAD_MATCHING_ENABLED": "False", "NLP_ENABLED": "False",
            "GEMINI_NLP_ENABLED": "False", "EMBEDDINGS_ENABLED": "False", "PYTHONDONTWRITEBYTECODE": "1",
            "DJANGO_SETTINGS_MODULE": "config.ci_postgres_settings", **extra}


def run(name, *command, ok=(0,), **extra):
    done = subprocess.run(command, cwd=BACKEND, env=environment(name, **extra), capture_output=True, text=True)
    if done.returncode not in ok:
        raise RuntimeError(f"{command[0]} {command[-1]}: exit {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-1500:]}")
    return done


def manage(name, *arguments, **options):
    return run(name, sys.executable, "manage.py", *arguments, **options)


def step(name, what, *arguments, **extra):
    """Run one of the functions below in a process of its own, in this database."""

    return json.loads(run(name, sys.executable, str(Path(__file__).resolve()), "--step", what,
                          *(a if isinstance(a, str) else json.dumps(a) for a in arguments), **extra).stdout)


def dump(name):
    text = run(name, "pg_dump", name).stdout
    # Newer versions add a random word here.
    return hashlib.sha256("\n".join(l for l in text.splitlines() if "restrict " not in l).encode()).hexdigest()


class Scenario:
    """Collects its lines, because several run at the same time."""

    def __init__(self, title, media):
        self.lines, self.failed, self.media = [f"\n{title}"], 0, str(media)

    def say(self, text):
        self.lines.append(text)

    def check(self, what, passed, detail=""):
        self.say(f"  {'ok  ' if passed else 'FAIL'}  {what}")
        if not passed:
            self.failed += 1
            self.say(str(detail)[-2500:])

    def reconcile(self, name, *arguments, code=0, **extra):
        done = manage(name, "reconcile_restored_database", *arguments, ok=(0, 1, 3), DJANGO_MEDIA_ROOT=self.media, **extra)
        text = done.stdout + done.stderr
        if done.returncode != code:
            self.check(f"exit code {code}, not {done.returncode}", False, text)
        return text


def recovered(s, new, ids, photo):
    name, source = new["restored"], new["source"]
    s.check("the restored backup is the same as the original", dump(name) == dump(new["original"]))
    before = step(name, "state", ids)
    s.check("without the tool, everything that people took back is there again",
            before["erased"]["login"] == before["blocked"]["login"] == 200 and before["withdrew"]["consent"]
            and before["cleared"]["place"] and before["closed_later"] == "ACTIVE" and before["remade"]["profile"]
            and before["confirmed"] == sorted(ids["workers"].values()), before)
    first = dump(name)
    text = s.reconcile(name, "--source-name", source)
    s.check("the report changes nothing", dump(name) == first)
    s.check("the report names the last routing request", "Last routing request in the source: 20" in text, text)
    s.check("the report has no personal data", not any(word in text for word in ("Patan", "98000", "Kirtipur")), text)
    text = s.reconcile(name, "--source-name", source, "--apply", name)
    s.say("\n".join(f"      | {line}".rstrip() for line in text.strip().splitlines()))
    after = step(name, "state", ids)
    s.check("deleted account: gone, no login, no photo",
            not after["erased"]["exists"] and after["erased"]["login"] == 401 and not photo.exists(), after)
    s.check("blocked account: no login", after["blocked"]["login"] == 401, after)
    s.check("withdrawn and renewed consents: none counts, the others stay",
            not after["withdrew"]["consent"] and not after["renewed"]["consent"] and after["keep"]["consent"], after)
    s.check("removed and changed places: gone, the others stay", not after["cleared"]["place"]
            and not after["moved"]["place"] and after["keep"]["place"], after)
    workers = ids["workers"]
    s.check("a worker and an employer who replaced their profile: the restored one is gone, the login works",
            all(not after[who]["profile"] and after[who]["login"] == 200 for who in ("remade", "remade_boss")), after)
    s.check("a job that was closed later is closed again, and not public",
            after["closed_later"] == "CLOSED" and ids["jobs"]["closed_later"] not in after["public"]
            and ids["jobs"]["shop"] in after["public"], after)
    listed = sorted(pk for who, pk in workers.items() if who not in ("erased", "blocked", "remade"))
    s.check("the employer still sees everybody else, but not those who are deleted or blocked",
            after["candidates"] == listed, after)
    s.check("the employer sees only confirmations that still count",
            after["confirmed"] == [pk for pk in listed if pk != workers["unconfirmed"]], after)
    s.check("the moved job has its later place, and its confirmations have ended",
            after["office"] == "Kirtipur" and not after["office_confirmed"], after)
    again = dump(name)
    s.reconcile(name, "--source-name", source, "--apply", name)
    s.check("a second run changes nothing", dump(name) == again)


def rows_missing(s, new, ids, folder):
    name, source = new["partly"], new["lossy"]
    text = s.reconcile(name, "--source-name", source, "--apply", name, code=3)
    after = step(name, "state", ids)
    s.check("the account is blocked and named as open", "NOT RECONCILED" in text and after["lost"]["exists"]
            and after["lost"]["login"] == 401 and ids["workers"]["lost"] not in after["candidates"], text)
    s.check("limit: the employer still finds the blocked worker in the applications, so the backend stays closed",
            ids["workers"]["lost"] in after["applicants"] and "THE WHOLE BACKEND" in text, after)
    s.check("the job is closed and named as open", after["shed"] == "CLOSED" and "missing in the source: job" in text, text)
    s.check("replaced profiles without a trace: blocked and named as open", all(
        f"its {kind} profile was replaced by a new one in the source: user {ids['users'][who]}" in text
        and after[who]["profile"] and after[who]["login"] == 401
        for who, kind in (("remade", "worker"), ("remade_boss", "employer"))), text)
    record = Path(folder, "missing.json")
    record.write_text(json.dumps({"accounts": {ids["users"]["lost"]: "kept", ids["users"]["remade"]: "kept"}}))
    text = s.reconcile(name, "--source-name", source, "--records", str(record), "--apply", name, code=3)
    s.check("a record 'kept' does not settle a replaced profile", "its worker profile was replaced" in text, text)
    record.write_text(json.dumps({"accounts": {ids["users"]["lost"]: "deleted", **{
        ids["users"][who]: "profile_deleted" for who in ("remade", "remade_boss")}}, "jobs": {ids["jobs"]["shed"]: "deleted"}}))
    s.reconcile(name, "--source-name", source, "--records", str(record), "--apply", name)
    after = step(name, "state", ids)
    s.check("a record of a person settles all of them", not after["remade"]["profile"]
            and not after["remade_boss"]["profile"] and not after["lost"]["exists"] and after["shed"] is None
            and ids["workers"]["lost"] not in after["applicants"], after)


def accounts_unreadable(s, new, ids, folder):
    name = new["unread"]
    text = s.reconcile(name, "--source-name", new["no_users"], "--apply", name, code=3)
    after = step(name, "state", ids)
    s.check("the whole backend stays suspended", "Not usable in the source" in text and "THE WHOLE BACKEND" in text, text)
    s.check("consents and places are still reconciled",
            not after["withdrew"]["consent"] and after["keep"]["consent"] and not after["cleared"]["place"], after)


def no_source(s, new, ids, folder):
    name = new["nothing"]
    text = s.reconcile(name, "--no-source", "--apply", name, code=3)
    after = step(name, "state", ids)
    s.check("no consent and no confirmation counts", after["confirmed"] == []
            and not any(after[who]["consent"] for who in ids["workers"]), after)
    s.check("all accounts are open items", "THE WHOLE BACKEND" in text, text)


def only_a_record(s, new, ids, folder):
    name, record = new["stated"], Path(folder, "complete.json")
    record.write_text(json.dumps({"complete": ["accounts", "locations", "jobs"], "accounts": {
        ids["users"]["erased"]: "deleted"}, "locations": {ids["users"]["cleared"]: "removed"},
        "jobs": {ids["jobs"]["closed_later"]: "closed"}}))
    text = s.reconcile(name, "--no-source", "--records", str(record), "--apply", name)
    after = step(name, "state", ids)
    s.check("nothing is open, and the service still stays closed",
            not after["erased"]["exists"] and not after["cleared"]["place"] and "THE SERVICE STAYS CLOSED" in text, text)
    s.check("a recorded closure of a job is applied", after["closed_later"] == "CLOSED"
            and "names every deletion, removal and closed job" in text, text)


def older_backup(s, new, ids, folder):
    name, source = new["older"], new["source"]
    for target in (("recommendations", "zero"), ("applications", "0003"), ("profiles", "0003")):
        manage(name, "migrate", *target, "-v0")
    text = s.reconcile(name, "--source-name", source, code=1)
    s.check("refused before migrate", "Run migrate first" in text, text)
    manage(name, "migrate", "--noinput", "-v0")
    login = environment(source)
    url = "postgresql://{}:{}@{}:{}/{}".format(
        *(quote(login[key], safe="") for key in ("DB_USER", "DB_PASSWORD")), login["DB_HOST"], login["DB_PORT"], source)
    text = s.reconcile(name, "--source-from-env", "--apply", name, RECOVERY_SOURCE_URL=url)
    s.check("the address of the source can come from the environment and is not shown", url not in text, text)
    after = step(name, "state", ids)
    s.check("deleted account and removed place are gone, and nobody has a consent", not after["erased"]["exists"]
            and not after["cleared"]["place"] and not any(after[who]["consent"] for who in ids["workers"]), after)


def refusals(s, new, ids, folder):
    name, source = new["refused"], new["source"]
    state = dump(name)

    def refused(what, words, *arguments, **extra):
        text = s.reconcile(name, *arguments, code=1, **extra)
        s.check(what, words in text, text)

    refused("wrong name", "Nothing was changed", "--source-name", source, "--apply", "karmasheel")
    refused("the source is the restored database", "restored database itself", "--source-name", name)
    refused("the source is of other people", "another installation", "--source-name", new["stranger"])
    refused("the source does not exist", "cannot be opened", "--source-name", PREFIX + "none")
    refused("a flag is on", "to False first", "--no-source", ROAD_MATCHING_ENABLED="True")
    other = subprocess.Popen(["psql", "-qAt", name], env=environment(name), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    try:
        print("SELECT 1;", file=other.stdin, flush=True)
        other.stdout.readline()  # connected
        refused("somebody else is connected", "Stop the backend first", "--no-source", "--apply", name)
    finally:
        other.communicate()
    s.check("nothing changed", dump(name) == state)


def old_sessions(s, new, ids, folder):
    name = new["sessions"]
    token = step(name, "token", ids["users"]["keep"], DJANGO_SECRET_KEY="a" * 50)["token"]
    for key, expected in (("a", 200), ("b", 401)):
        got = step(name, "use_token", REHEARSAL_TOKEN=token, DJANGO_SECRET_KEY=key * 50)["status"]
        s.check(f"{'same' if key == 'a' else 'new'} DJANGO_SECRET_KEY: {expected}", got == expected, got)


def main():
    folder = tempfile.TemporaryDirectory()
    dumped, media = Path(folder.name, "backup.dump"), Path(folder.name, "media")
    os.environ["DJANGO_MEDIA_ROOT"] = str(media)
    new, failed = {}, 1

    def make(short, template=None):
        new[short] = PREFIX + short  # before it exists, so that it is dropped in any case
        run(new[short], "createdb", *(["-T", new[template]] if template else []), new[short])
        return new[short]

    try:
        manage(make("original"), "migrate", "--noinput", "-v0")
        ids = step(new["original"], "seed")
        run(new["original"], "pg_dump", "-Fc", "--no-owner", "-f", str(dumped), new["original"])
        photo = Path(media, ids["photo"])
        old_photo = photo.read_bytes()

        # After the backup, people change things. Then the database is damaged in three ways.
        step(make("source", "original"), "later", ids)
        make("lossy", "source")
        make("no_users", "source")
        make("stranger", "original")
        make("restored")
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda arguments: step(new[arguments[0]], *arguments[1:]), (
                ("lossy", "lose_rows", ids), ("no_users", "drop", "accounts_user"),
                ("source", "drop", "applications_rating"), ("stranger", "other_people"))))
        run(new["restored"], "pg_restore", "--no-owner", "--exit-on-error", "-d", new["restored"], str(dumped))
        manage(new["restored"], "migrate", "--noinput", "-v0")
        photo.write_bytes(old_photo)  # the media folder of the backup is back too
        for short in ("partly", "unread", "nothing", "stated", "older", "refused", "sessions"):
            make(short, "restored")
        damaged = {name: dump(new[name]) for name in ("source", "lossy", "no_users")}

        work = [
            (recovered, "1. The damaged database has everything that matters", photo),
            (rows_missing, "2. Rows are missing in the source without any trace", folder.name),
            (accounts_unreadable, "3. The table of accounts cannot be read", folder.name),
            (no_source, "4. There is no damaged database", folder.name),
            (only_a_record, "5. There is only a complete record of a person", folder.name),
            (older_backup, "6. The backup is older than road routing", folder.name),
            (refusals, "7. Refused, and nothing changed", folder.name),
            (old_sessions, "8. Old sessions", folder.name),
        ]

        def play(item):
            function, title, extra = item
            s = Scenario(title, media if function is recovered else Path(folder.name, "other media"))
            try:
                function(s, new, ids, extra)
            except Exception as error:  # the other scenarios still say what they found
                s.check("the scenario ran to its end", False, error)
            return s

        with ThreadPoolExecutor(6) as pool:
            running = {item[1]: pool.submit(play, item) for item in sorted(work, key=lambda w: w[0] is not older_backup)}
            done = [running[title].result() for _, title, _ in work]  # the slowest was started first
        last = Scenario("9. The evidence", media)
        last.check("the damaged databases were never changed", damaged == {name: dump(new[name]) for name in damaged})
        done.append(last)
        print("\n".join(line for s in done for line in s.lines))
        failed = sum(s.failed for s in done)
    finally:
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda name: subprocess.run(
                ["dropdb", "--if-exists", name], env=environment("postgres"), capture_output=True), new.values()))
        left = run("postgres", "psql", "-At", "-d", "postgres", "-c",
                   f"SELECT datname FROM pg_database WHERE starts_with(datname, '{PREFIX}')").stdout.split()
        print(f"\nTemporary databases: {len(new)} made, {len(left)} left. {' '.join(left)}")
        folder.cleanup()
    print(f"FAILED: {failed}" if failed else "All checks passed.")
    sys.exit(bool(failed))


# In a process of its own: one step in one database

def seed():
    from decimal import Decimal

    from django.core.files.base import ContentFile

    from accounts.models import User
    from applications import commute_confirmations
    from jobs.models import JobPost
    from profiles import commute_consent
    from profiles.models import EmployerProfile, WorkerProfile
    from applications.models import Application
    from taxonomy.models import Category, SkillTag, Subcategory

    names = ("keep", "withdrew", "renewed", "unconfirmed", "erased", "blocked", "cleared", "moved", "lost", "remade")
    phones = iter(range(9800000001, 9800000100))

    def user(name, role):
        return User.objects.create_user(name, password="Synthetic-pass-1", role=role, phone_number=str(next(phones)))

    boss = user("boss", "EMPLOYER")
    company = EmployerProfile.objects.create(user=boss, address="Thimi", latitude=27.68, longitude=85.38,
                                             verification_status="VERIFIED")
    category, _ = Category.objects.get_or_create(name="Rehearsal")
    kind = {"category": category, "subcategory": Subcategory.objects.create(category=category, name="Rehearsal work")}
    jobs = {name: JobPost.objects.create(
        employer=company, title=name, description="x", address="Patan", wage_amount=1, latitude=Decimal("27.671111"),
        longitude=Decimal("85.429999"), **kind) for name in ("shop", "office", "shed", "closed_later")}
    spare = EmployerProfile.objects.create(user=user("remade_boss", "EMPLOYER"), address="Thimi", latitude=27.68, longitude=85.38)
    skill = SkillTag.objects.create(name="Rehearsal skill", subcategory=kind["subcategory"])
    workers = {}
    for name in names:
        worker = WorkerProfile.objects.create(user=user(name, "WORKER"), address="Patan", latitude=Decimal("27.670000"),
                                              longitude=Decimal("85.320000"), transport_preference="walk")
        commute_consent.grant(worker, commute_consent.POLICY_VERSION)
        for job in (jobs["shop"], jobs["office"]):
            job = JobPost.objects.get(pk=job.pk)
            commute_confirmations.confirm(worker.pk, job.pk,
                                          {field: getattr(job, field) for field in commute_confirmations.WORKPLACE})
        worker.skills.add(skill)
        workers[name] = worker
    Application.objects.create(worker=workers["lost"], job=jobs["shop"])
    erased = WorkerProfile.objects.get(pk=workers["erased"].pk)
    erased.profile_photo.save("rehearsal.png", ContentFile(b"synthetic"))
    return {"users": {name: row.user_id for name, row in workers.items()} | {"boss": boss.pk, "remade_boss": spare.user_id},
            "workers": {name: row.pk for name, row in workers.items()}, "jobs": {name: job.pk for name, job in jobs.items()},
            "photo": erased.profile_photo.name}


def later(ids):
    from decimal import Decimal

    from django.contrib.admin.models import DELETION, LogEntry
    from django.contrib.contenttypes.models import ContentType
    from django.utils import timezone

    from accounts.models import User
    from applications import commute_confirmations
    from jobs.models import JobPost
    from profiles import commute_consent
    from profiles.models import EmployerProfile, WorkerProfile
    from recommendations.models import RouteRequest

    ids = json.loads(ids)
    worker = {name: WorkerProfile.objects.get(pk=pk) for name, pk in ids["workers"].items()}
    commute_consent.withdraw(worker["withdrew"])
    commute_consent.withdraw(worker["renewed"])
    commute_consent.grant(worker["renewed"], commute_consent.POLICY_VERSION)
    commute_confirmations.withdraw(worker["unconfirmed"].pk, ids["jobs"]["shop"])
    for name, place in (("cleared", ("", None, None)), ("moved", ("Kirtipur", Decimal("27.66"), Decimal("85.28")))):
        worker[name].address, worker[name].latitude, worker[name].longitude = place
        worker[name].save()
    User.objects.filter(pk=ids["users"]["blocked"]).update(is_active=False)
    # As the administration does it.
    user = User.objects.get(pk=ids["users"]["erased"])
    LogEntry.objects.create(user_id=ids["users"]["boss"], content_type=ContentType.objects.get_for_model(User),
                            object_id=str(user.pk), object_repr="x", action_flag=DELETION)
    user.delete()
    office = JobPost.objects.get(pk=ids["jobs"]["office"])
    office.address, office.latitude = "Kirtipur", Decimal("27.660000")
    office.save()
    closed = JobPost.objects.get(pk=ids["jobs"]["closed_later"])
    closed.status = JobPost.Status.CLOSED
    closed.save()
    # Deleted by the administration, and made again by the same person with the same place.
    for model, name in ((WorkerProfile, "remade"), (EmployerProfile, "remade_boss")):
        old = model.objects.get(user_id=ids["users"][name])
        LogEntry.objects.create(user_id=ids["users"]["boss"], content_type=ContentType.objects.get_for_model(model),
                                object_id=str(old.pk), object_repr="x", action_flag=DELETION)
        old.delete()
        model.objects.create(user_id=old.user_id, address=old.address, latitude=old.latitude, longitude=old.longitude)
    now = timezone.now()
    RouteRequest.objects.create(pair_count=1, reserved_credits=1, credits=1, reserved_at=now, lease_expires_at=now,
                                authorized_at=now, finished_at=now)
    return {}


def lose_rows(ids):
    from django.contrib.admin.models import LogEntry

    from accounts.models import User
    from jobs.models import JobPost

    ids = json.loads(ids)
    User.objects.get(pk=ids["users"]["lost"]).delete()
    JobPost.objects.get(pk=ids["jobs"]["shed"]).delete()
    # The person did it: the application keeps no history of that.
    LogEntry.objects.filter(content_type__model__in=("workerprofile", "employerprofile")).delete()
    return {}


def drop(table):
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(f"DROP TABLE {connection.ops.quote_name(table)} CASCADE")
    return {}


def other_people():
    from datetime import timedelta

    from django.db.models import F

    from accounts.models import User

    User.objects.update(date_joined=F("date_joined") + timedelta(days=1))
    return {}


def _client(user=None, token=None):
    from rest_framework.test import APIClient
    from rest_framework_simplejwt.tokens import AccessToken

    client = APIClient(HTTP_HOST="localhost")
    if user:
        token = str(AccessToken.for_user(user))
    if token:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def state(ids):
    from accounts.models import User
    from applications.commute_confirmations import confirmed_workers
    from jobs.models import JobPost
    from profiles import commute_consent
    from profiles.models import EmployerProfile, WorkerProfile

    def login(name):
        return _client().post("/api/auth/login/", {"username": name, "password": "Synthetic-pass-1"}).status_code

    ids = json.loads(ids)
    result = {"remade_boss": {"login": login("remade_boss"),
                              "profile": EmployerProfile.objects.filter(user_id=ids["users"]["remade_boss"]).exists()}}
    for name, pk in ids["workers"].items():
        worker = WorkerProfile.objects.filter(pk=pk).first()
        result[name] = {
            "exists": User.objects.filter(pk=ids["users"][name]).exists(),
            "profile": worker is not None,
            "login": login(name),
            "consent": bool(worker and commute_consent.is_valid(commute_consent.latest(worker))),
            "place": bool(worker and (worker.address or worker.latitude is not None)),
        }
    boss = _client(User.objects.get(pk=ids["users"]["boss"]))

    def seen(job, path):
        answer = boss.get(f"/api/jobs/{ids['jobs'][job]}/{path}/")
        assert answer.status_code == 200, answer.status_code
        rows = answer.json()
        return rows["results"] if isinstance(rows, dict) else rows

    def confirmed(job):  # as the employer gets it, for those who are listed
        listed = [row["id"] for row in seen(job, "candidates")]
        return sorted(confirmed_workers(JobPost.objects.get(pk=ids["jobs"][job]), listed, owner))

    owner = User.objects.get(pk=ids["users"]["boss"])
    shed = JobPost.objects.filter(pk=ids["jobs"]["shed"]).first()
    return {**result, "candidates": sorted(row["id"] for row in seen("shop", "candidates")),
            "applicants": [row["worker_id"] for row in seen("shop", "applications")],
            "confirmed": confirmed("shop"), "office_confirmed": confirmed("office"),
            "office": JobPost.objects.get(pk=ids["jobs"]["office"]).address, "shed": shed and shed.status,
            "closed_later": JobPost.objects.get(pk=ids["jobs"]["closed_later"]).status,
            "public": [job["id"] for job in _client().get("/api/jobs/browse/").json()]}


def token(user):
    from accounts.models import User
    from rest_framework_simplejwt.tokens import AccessToken

    return {"token": str(AccessToken.for_user(User.objects.get(pk=user)))}


def use_token():
    return {"status": _client(token=os.environ["REHEARSAL_TOKEN"]).get("/api/auth/me/").status_code}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--step"]:
        sys.path.insert(0, str(BACKEND))
        import django
        from django.conf import settings

        if not os.environ["DB_NAME"].startswith("recovery_rehearsal_"):
            sys.exit("Only in a database of the rehearsal.")
        django.setup()
        assert settings.DATABASES["default"]["NAME"] == os.environ["DB_NAME"]
        steps = {f.__name__: f for f in (seed, later, lose_rows, drop, other_people, state, token, use_token)}
        print(json.dumps(steps[sys.argv[2]](*sys.argv[3:])))
    else:
        main()
