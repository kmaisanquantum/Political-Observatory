"""Import election results from the command line (CSV/XLSX).

Imported rows are created as pending review, exactly like the web upload.
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.core.models import VerificationStatus
from apps.politics.models import Election, ElectionImportBatch
from apps.politics.services.election_import import ImportFormatError, import_results, read_rows, record_outcome


class Command(BaseCommand):
    help = "Import election results from a CSV or XLSX file into an existing election."

    def add_arguments(self, parser):
        parser.add_argument("--election-id", type=int, required=True)
        parser.add_argument("--file", required=True, help="Path to a .csv or .xlsx file")
        parser.add_argument("--source-reference", default="", help="Default citation for rows without one")
        parser.add_argument("--dry-run", action="store_true", help="Validate without writing results")

    def handle(self, *args, **options):
        try:
            election = Election.objects.get(pk=options["election_id"])
        except Election.DoesNotExist:
            raise CommandError(f"No election with id {options['election_id']}.")
        path = Path(options["file"])
        if not path.exists():
            raise CommandError(f"File not found: {path}")
        payload = path.read_bytes()
        try:
            rows = read_rows(payload, path.name)
        except ImportFormatError as exc:
            raise CommandError(str(exc))
        batch = ElectionImportBatch.objects.create(
            election=election, original_filename=path.name, dry_run=options["dry_run"],
            status=ElectionImportBatch.Status.PENDING,
        )
        outcome = import_results(election, rows, dry_run=options["dry_run"],
                                 source_reference=options["source_reference"])
        record_outcome(batch, outcome)
        self.stdout.write(f"{outcome.rows_imported}/{outcome.rows_total} rows imported, "
                          f"{outcome.rows_failed} failed (batch {batch.pk}).")
        for issue in outcome.issues[:20]:
            self.stderr.write(f"  row {issue.row_number} [{issue.column or '-'}]: {issue.message}")
        if not options["dry_run"]:
            pending = election.results.filter(verification_status=VerificationStatus.PENDING).count()
            self.stdout.write(self.style.WARNING(
                f"{pending} result row(s) are pending review and will not appear publicly until verified."))
