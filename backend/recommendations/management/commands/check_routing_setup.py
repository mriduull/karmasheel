import re
from argparse import ArgumentTypeError

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from recommendations.routing_setup import MISSING, check


def mode_name(text):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", text):
        raise ArgumentTypeError("not the name of a mode")
    return text


class Command(BaseCommand):
    help = "Report whether the settings for road routing are ready. Sends nothing, changes nothing, shows no key."

    def add_arguments(self, parser):
        parser.add_argument("--frontend", default=settings.BASE_DIR.parent / "frontend",
                            help="Folder of the frontend with its installed packages: its Vite tells the public key.")
        parser.add_argument("--built-here", action="store_true",
                            help="You confirm: the frontend is built in that folder, in this same environment.")

        parser.add_argument("--mode", action="append", default=[], metavar="MODE", type=mode_name,
                            help="Also examine `vite build --mode MODE`. Can be repeated. Always examined: `vite` and "
                                 "`vite build`. No other mode is looked for.")

    def handle(self, *args, frontend, built_here, mode, **options):
        results = check(frontend, built_here, mode)
        for state, text in results:
            self.stdout.write(f"{state:8}{text}")
        missing = sum(state == MISSING for state, _ in results)
        if missing:
            raise CommandError(f"Not ready: {missing} missing. Keep both flags off.")
        self.stdout.write("Nothing is missing. A person has to settle each CONFIRM. This does not replace the other steps of ROAD_ROUTING_ROLLOUT.md.")
