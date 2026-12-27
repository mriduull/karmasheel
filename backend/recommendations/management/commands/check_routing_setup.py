from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from recommendations.routing_setup import MISSING, check


class Command(BaseCommand):
    help = "Report whether the settings for road routing are ready. Sends nothing, changes nothing, shows no key."

    def add_arguments(self, parser):
        parser.add_argument("--frontend", default=settings.BASE_DIR.parent / "frontend",
                            help="Folder with the .env files of the frontend, to compare its public key.")

    def handle(self, *args, frontend, **options):
        results = check(frontend)
        for state, text in results:
            self.stdout.write(f"{state:8}{text}")
        missing = sum(state == MISSING for state, _ in results)
        if missing:
            raise CommandError(f"Not ready: {missing} missing. Keep both flags off.")
        self.stdout.write("The settings are complete. This does not replace the other steps of ROAD_ROUTING_ROLLOUT.md.")
