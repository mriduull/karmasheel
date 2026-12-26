from django.core.management.base import BaseCommand

from recommendations.route_service import prune


class Command(BaseCommand):
    help = "Delete expired cached routes and old routing requests, a limited number at a time."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=1000, help="Most rows of each kind (default 1000).")

    def handle(self, *args, limit, **options):
        routes, requests = prune(max(limit, 0))
        self.stdout.write(f"Deleted {routes} expired routes and {requests} old requests.")
