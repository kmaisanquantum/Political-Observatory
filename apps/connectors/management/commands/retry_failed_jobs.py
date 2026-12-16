"""Retry failed synchronisation runs whose backoff window has elapsed."""
from django.core.management.base import BaseCommand

from apps.connectors.models import RunStatus
from apps.connectors.services.sync import MAX_ATTEMPTS, retry_failed


class Command(BaseCommand):
    help = "Retry failed or partial connector runs (respecting the retry backoff and attempt cap)."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=10, help="Maximum runs to retry this pass.")

    def handle(self, *args, **options):
        runs = retry_failed(limit=options["limit"])
        if not runs:
            self.stdout.write("No failed runs are due for retry.")
            return
        for run in runs:
            style = self.style.SUCCESS if run.status == RunStatus.COMPLETED else self.style.WARNING
            self.stdout.write(style(
                f"[attempt {run.attempt}/{MAX_ATTEMPTS}] {run.connector.name} — {run.status}: "
                f"{run.summary or run.error or ''}"))
        self.stdout.write(self.style.SUCCESS(f"Retried {len(runs)} run(s)."))
