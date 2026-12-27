from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from recommendations.routing_setup import MISSING, check


class Command(BaseCommand):
    help = "Report whether the settings for road routing are ready. Sends nothing, changes nothing, shows no key."

    def add_arguments(self, parser):
        parser.add_argument("--frontend", default=settings.BASE_DIR.parent / "frontend",
                            help="Folder of the frontend with its installed packages: its Vite tells the public key.")
        parser.add_argument("--built-here", action="store_true",
                            help="You confirm: the frontend is built in that folder, in this same environment.")

    def handle(self, *args, frontend, built_here, **options):
        results = check(frontend, built_here)
        for state, text in results:
            self.stdout.write(f"{state:8}{text}")
        missing = sum(state == MISSING for state, _ in results)
        if missing:
            raise CommandError(f"Not ready: {missing} missing. Keep both flags off.")
        self.stdout.write("Nothing is missing. A person has to settle each CONFIRM. This does not replace the other steps of ROAD_ROUTING_ROLLOUT.md.")
