import uuid

from django.core.management.base import BaseCommand, CommandError

from taxonomy.embeddings.corpus import build_local_skill_corpus, corpus_content_hash
from taxonomy.nepali_aliases import AliasDataError, rollback_aliases


class Command(BaseCommand):
    help = (
        "Remove the aliases that load_nepali_aliases created and nobody changed since. Aliases that "
        "existed before, were added by hand, or were edited or moved are kept, and administrator "
        "decisions stay recorded. The local_skill embedding index must match the result: see "
        "docs/NEPALI_SKILL_SEARCH.md."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dataset", default="skill-aliases-ne", help="The name inside the alias file.")
        parser.add_argument("--load", type=uuid.UUID, help="Only this load, by the ID it printed. Default: all loads.")
        parser.add_argument("--dry-run", action="store_true", help="Report the changes without saving them.")

    def handle(self, *args, **options):
        try:
            report = rollback_aliases(options["dataset"], load_id=options["load"], dry_run=options["dry_run"])
        except AliasDataError as exc:
            raise CommandError(str(exc)) from exc

        if options["dry_run"]:
            self.stdout.write("Dry run: nothing was saved.")
        self.stdout.write(
            f"Aliases created by the loader: {len(report.removed)} "
            f"{'to remove' if options['dry_run'] else 'removed'}, {len(report.kept)} left as they are"
        )
        for phrase, reason in report.kept:
            self.stdout.write(self.style.WARNING(f"  Kept as it is, {phrase}: {reason}"))
        if not options["dry_run"]:
            self.stdout.write(f"corpus_content_hash={corpus_content_hash(build_local_skill_corpus())}")
            self.stdout.write(
                "Restore the previous local_skill index only if its metadata.json has this hash. Otherwise rebuild it."
            )
