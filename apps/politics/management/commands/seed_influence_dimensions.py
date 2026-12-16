"""Create the default influence dimensions from settings, without overwriting weights."""
from django.conf import settings
from django.core.management.base import BaseCommand

from apps.politics.models import InfluenceDimension


class Command(BaseCommand):
    help = "Create default influence dimensions (idempotent; existing weights are never changed)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Reset weights to the configured defaults")

    def handle(self, *args, **options):
        created = updated = 0
        for order, (key, label, weight) in enumerate(settings.INFLUENCE_DEFAULT_DIMENSIONS):
            dimension, was_created = InfluenceDimension.objects.get_or_create(
                key=key, defaults={"label": label, "weight": weight, "sort_order": order})
            if was_created:
                created += 1
            elif options["force"]:
                dimension.weight = weight
                dimension.sort_order = order
                dimension.save(update_fields=["weight", "sort_order"])
                updated += 1
        self.stdout.write(self.style.SUCCESS(f"{created} dimension(s) created, {updated} reset."))
