"""Run connectors: fetch, dedupe, change-detect, then extract and map.

This is the entry point a scheduler (cron / Coolify Scheduled Tasks) calls. It
never raises on a source failure: each connector's outcome is written to a
``SyncRun`` and summarised here.

Examples::

    python manage.py sync_connectors --due          # everything that is due
    python manage.py sync_connectors --all          # every active connector
    python manage.py sync_connectors --type rss_atom
    python manage.py sync_connectors --source "RNZ Pacific"
    python manage.py sync_connectors 12             # one connector by id
    python manage.py sync_connectors --due --dry-run
"""
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.connectors.models import Connector, RunStatus, RunTrigger
from apps.connectors.services import health
from apps.connectors.services.sync import due_connectors, run_connector, run_pipeline


class Command(BaseCommand):
    help = "Synchronise configured data sources into the intelligence landing zone."

    def add_arguments(self, parser):
        parser.add_argument("connector_id", nargs="?", type=int, help="Run a single connector by id.")
        parser.add_argument("--all", action="store_true", help="Run every active connector.")
        parser.add_argument("--due", action="store_true", help="Run only connectors whose schedule is due.")
        parser.add_argument("--type", dest="connector_type", help="Only connectors of this type.")
        parser.add_argument("--source", dest="source_name", help="Only connectors for this source name.")
        parser.add_argument("--dry-run", action="store_true", help="Fetch and diff without writing records.")
        parser.add_argument("--no-extract", action="store_true", help="Skip AI extraction and mapping.")
        parser.add_argument("--max-records", type=int, default=None, help="Cap items fetched per connector.")
        parser.add_argument("--limit", type=int, default=None, help="Cap the number of connectors run.")

    def handle(self, *args, **options):
        targets = self._targets(options)
        if not targets:
            self.stdout.write("No connectors matched the selection.")
            return

        extract = not options["no_extract"]
        dry_run = options["dry_run"]
        trigger = RunTrigger.CLI
        results = []
        for connector in targets:
            run = (run_pipeline if extract else run_connector)(
                connector, trigger=trigger, dry_run=dry_run, max_records=options["max_records"])
            results.append(run)
            self._report(run)

        self._summary(results)

    def _targets(self, options):
        if options["connector_id"]:
            connector = Connector.objects.filter(pk=options["connector_id"]).first()
            if connector is None:
                raise CommandError(f"No connector with id {options['connector_id']}.")
            return [connector]
        if options["due"]:
            targets = due_connectors()
        elif options["all"] or not any(
                [options["connector_type"], options["source_name"]]):
            targets = list(Connector.objects.filter(is_active=True).select_related("source"))
        else:
            targets = list(Connector.objects.filter(is_active=True).select_related("source"))
        if options["connector_type"]:
            targets = [c for c in targets if c.connector_type == options["connector_type"]]
        if options["source_name"]:
            targets = [c for c in targets if c.source.name == options["source_name"]]
        if options["limit"]:
            targets = targets[: options["limit"]]
        return targets

    def _report(self, run):
        status = run.status
        style = self.style.SUCCESS if status == RunStatus.COMPLETED else (
            self.style.WARNING if status == RunStatus.PARTIAL else self.style.ERROR)
        self.stdout.write(style(
            f"[{status}] {run.connector.name} — {run.summary or run.error or 'no detail'}"))
        if run.error and status not in (RunStatus.COMPLETED,):
            self.stdout.write(f"        {run.error[:300]}")

    def _summary(self, results):
        counts = {}
        for run in results:
            counts[run.status] = counts.get(run.status, 0) + 1
        detail = ", ".join(f"{value} {key}" for key, value in sorted(counts.items()))
        self.stdout.write(self.style.SUCCESS(
            f"Finished {len(results)} run(s) at {timezone.now():%Y-%m-%d %H:%M}: {detail}."))
        stats = health.overview_stats()
        self.stdout.write(
            f"Landing zone: {stats['records']} record(s), {stats['pending_extraction']} pending extraction. "
            f"Failed runs so far: {stats['failed_runs']}.")
