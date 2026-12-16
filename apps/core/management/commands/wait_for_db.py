"""Block the container start until PostgreSQL accepts connections."""
import time

from django.core.management.base import BaseCommand
from django.db import connections
from django.db.utils import OperationalError


class Command(BaseCommand):
    help = "Wait until the default database accepts connections."

    def add_arguments(self, parser):
        parser.add_argument("--timeout", type=int, default=60)
        parser.add_argument("--interval", type=float, default=1.0)

    def handle(self, *args, **options):
        deadline = time.monotonic() + options["timeout"]
        attempt = 0
        while True:
            attempt += 1
            try:
                connections["default"].ensure_connection()
                self.stdout.write(self.style.SUCCESS(f"Database reachable after {attempt} attempt(s)."))
                return
            except OperationalError as exc:
                if time.monotonic() >= deadline:
                    self.stderr.write(self.style.ERROR(f"Database not reachable after {options['timeout']}s: {exc}"))
                    raise SystemExit(1)
                time.sleep(options["interval"])
