"""Generate draft reports from verified data (for scheduled publication)."""
from django.core.management.base import BaseCommand

from apps.reporting.models import Report
from apps.reporting.services import builders


class Command(BaseCommand):
    help = "Generate draft reports from verified data. Nothing is published automatically."

    def add_arguments(self, parser):
        parser.add_argument("--kind", action="append", choices=[kind for kind, _ in Report.Kind.choices],
                            help="Report kind(s) to generate; defaults to every generated kind")
        parser.add_argument("--access", default=Report.Access.PUBLIC,
                            choices=[access for access, _ in Report.Access.choices])

    def handle(self, *args, **options):
        kinds = options["kind"] or [kind for kind, _ in Report.Kind.choices if kind != Report.Kind.CUSTOM]
        for kind in kinds:
            content = builders.build(kind)
            report = Report.objects.create(
                kind=kind,
                title=content["title"][:300],
                period_start=content["period_start"],
                period_end=content["period_end"],
                executive_summary=content["executive_summary"],
                findings=content["findings"],
                sources=content["sources"],
                confidence=content["confidence"],
                confidence_note=content["confidence_note"][:300],
                access_level=options["access"],
                parameters=content["parameters"],
            )
            self.stdout.write(self.style.SUCCESS(f"{kind}: draft {report.pk} \u201c{report.title}\u201d"))
        self.stdout.write("Drafts only. An analyst must review and publish each report.")
