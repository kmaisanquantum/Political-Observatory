"""Import electorate boundaries from a GeoJSON FeatureCollection."""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.politics.services.boundaries import import_boundaries


class Command(BaseCommand):
    help = "Import electorate boundaries from a GeoJSON FeatureCollection (matched by name or electorate_id)."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="Path to a .geojson or .json file")
        parser.add_argument("--source-note", default="", help="Citation for the boundary source")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.exists():
            raise CommandError(f"File not found: {path}")
        try:
            outcome = import_boundaries(path.read_text(encoding="utf-8"), source_note=options["source_note"],
                                        dry_run=options["dry_run"])
        except ValueError as exc:
            raise CommandError(str(exc))
        self.stdout.write(f"{outcome.imported}/{outcome.features_total} boundaries imported, "
                          f"{outcome.failed} failed ({outcome.status}).")
        for issue in outcome.issues[:20]:
            self.stderr.write(f"  feature {issue.feature_index}: {issue.message}")
        if not options["dry_run"]:
            self.stdout.write(self.style.WARNING(
                "Imported boundaries are pending review and will not appear on the public map until verified."))
