from django.core.management.base import BaseCommand, CommandError

from taxonomy.translations import (
    DEFAULT_TRANSLATIONS_FILE,
    LEVELS,
    TranslationDataError,
    format_path,
    load_translations,
)


class Command(BaseCommand):
    help = (
        "Fill the Nepali display names of categories, subcategories and skills from "
        "taxonomy/data/taxonomy_ne.json. Safe to run repeatedly. A name that is already "
        "set, for example in the admin, is kept unless --replace is given. English names, "
        "aliases and embedding indexes are not touched."
    )

    def add_arguments(self, parser):
        parser.add_argument("--file", default=str(DEFAULT_TRANSLATIONS_FILE))
        parser.add_argument("--dry-run", action="store_true", help="Report the changes without saving them.")
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Also overwrite existing Nepali names that differ from the file, including edited ones.",
        )

    def handle(self, *args, **options):
        try:
            reports = load_translations(
                options["file"], replace=options["replace"], dry_run=options["dry_run"]
            )
        except TranslationDataError as exc:
            raise CommandError(str(exc)) from exc

        if options["dry_run"]:
            self.stdout.write("Dry run: nothing was saved.")
        for model, group in LEVELS:
            report = reports[model]
            self.stdout.write(
                f"{group.capitalize()}: "
                f"{report.translated} of {report.total} have a Nepali name "
                f"({report.added} added, {report.replaced} replaced, "
                f"{report.unchanged} unchanged, {len(report.kept)} kept as edited)"
            )
        translated = sum(report.translated for report in reports.values())
        total = sum(report.total for report in reports.values())
        self.stdout.write(f"Coverage: {translated} of {total}")

        for title, name in (
            ("Kept although the file differs (use --replace to overwrite)", "kept"),
            ("No Nepali name (shown in English)", "missing"),
            ("In the file but not in the taxonomy", "unknown"),
        ):
            paths = [path for report in reports.values() for path in getattr(report, name)]
            if paths:
                self.stdout.write(self.style.WARNING(f"{title}:"))
                for path in paths:
                    self.stdout.write(f"  {format_path(path)}")
