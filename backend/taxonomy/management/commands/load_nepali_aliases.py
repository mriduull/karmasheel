from django.core.management.base import BaseCommand, CommandError

from taxonomy.nepali_aliases import DEFAULT_ALIASES_FILE, AliasDataError, load_aliases
from taxonomy.translations import format_path


class Command(BaseCommand):
    help = (
        "Add the curated Nepali (Devanagari) skill aliases from taxonomy/data/skill_aliases_ne.json. "
        "Safe to run repeatedly. Existing aliases are never changed or deleted, and phrases that an "
        "administrator rejected, deleted or gave to another skill stay that way. New aliases make the "
        "local_skill embedding index stale: rebuild it in the same maintenance step."
    )

    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(DEFAULT_ALIASES_FILE))
        parser.add_argument("--dry-run", action="store_true", help="Report the changes without saving them.")

    def handle(self, *args, **options):
        try:
            report = load_aliases(options["file"], dry_run=options["dry_run"])
        except AliasDataError as exc:
            raise CommandError(str(exc)) from exc

        if options["dry_run"]:
            self.stdout.write("Dry run: nothing was saved.")
        self.stdout.write(
            f"Nepali aliases: {report.added} {'to add' if options['dry_run'] else 'added'}, "
            f"{report.unchanged} unchanged, {len(report.skipped)} skipped"
        )
        for phrase, path, reason in report.skipped:
            self.stdout.write(self.style.WARNING(f"  Skipped {phrase} ({format_path(path)}): {reason}"))
        for path in report.unknown:
            self.stdout.write(self.style.WARNING(f"  In the file but not in the taxonomy: {format_path(path)}"))
        self.stdout.write(f"Phrases held for human review, never loaded: {len(report.review)}")
        if report.added and not options["dry_run"]:
            self.stdout.write(self.style.WARNING(
                "The local_skill embedding index is now stale and is not used until it is rebuilt: "
                "python manage.py build_embedding_index --corpus local_skill"
            ))
