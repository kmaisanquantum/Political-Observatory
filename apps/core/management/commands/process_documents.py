"""Extract text and rebuild retrieval chunks for documents that still need it."""
from django.core.management.base import BaseCommand

from apps.core.models import Document
from apps.core.services.documents import process_document


class Command(BaseCommand):
    help = "Run text extraction and chunking for pending or failed documents."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--retry-failed", action="store_true", help="Retry documents whose extraction failed")

    def handle(self, *args, **options):
        statuses = [Document.ExtractionStatus.PENDING]
        if options["retry_failed"]:
            statuses.append(Document.ExtractionStatus.FAILED)
        documents = Document.objects.filter(extraction_status__in=statuses)[: options["limit"]]
        if not documents:
            self.stdout.write("No documents need extraction.")
            return
        for document in documents:
            process_document(document)
            self.stdout.write(f"{document.pk}: {document.get_extraction_status_display()} — {document.title}")
        self.stdout.write(self.style.SUCCESS("Extraction finished."))
