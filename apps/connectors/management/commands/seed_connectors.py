"""Create/refresh the verified public-source registry and its connectors."""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.core.models import Source

from apps.connectors.models import Connector
from apps.connectors.seed import SOURCES


class Command(BaseCommand):
    help = "Seed the Universal Data Connector registry with verified public sources."

    def add_arguments(self, parser):
        parser.add_argument("--update", action="store_true",
                            help="Also refresh the config of existing connectors.")

    @transaction.atomic
    def handle(self, *args, **options):
        created_sources = updated_sources = 0
        created_connectors = updated_connectors = 0
        for entry in SOURCES:
            source, created = Source.objects.get_or_create(
                name=entry["name"],
                defaults={
                    "url": entry["url"],
                    "category": entry["category"],
                    "collection_frequency": entry["collection_frequency"],
                    "robots_policy": entry["robots_policy"],
                },
            )
            if created:
                created_sources += 1
            else:
                updated_sources += 1
                changed = False
                for field in ("url", "category", "collection_frequency", "robots_policy"):
                    if getattr(source, field) != entry[field]:
                        setattr(source, field, entry[field])
                        changed = True
                if changed:
                    source.save()

            for spec in entry["connectors"]:
                defaults = {
                    "connector_type": spec["connector_type"],
                    "config": spec["config"],
                    "schedule_frequency": spec.get("schedule_frequency", "manual"),
                    "is_active": spec.get("is_active", True),
                    "max_records_per_run": spec.get("max_records_per_run", 200),
                }
                obj, made = Connector.objects.get_or_create(
                    source=source, name=spec["name"], defaults=defaults)
                if made:
                    created_connectors += 1
                elif options["update"]:
                    for field, value in defaults.items():
                        setattr(obj, field, value)
                    obj.save()
                    updated_connectors += 1

        self.stdout.write(self.style.SUCCESS(
            f"Sources: {created_sources} created, {updated_sources} present. "
            f"Connectors: {created_connectors} created, {updated_connectors} updated."))
