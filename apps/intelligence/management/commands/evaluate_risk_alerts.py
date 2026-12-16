"""Raise intelligence alerts when a risk level changes (for Coolify scheduled tasks)."""
from django.core.management.base import BaseCommand

from apps.intelligence.services.risk import evaluate_all_alerts


class Command(BaseCommand):
    help = "Evaluate every active political risk and raise alerts on level changes."

    def handle(self, *args, **options):
        alerts = evaluate_all_alerts()
        if not alerts:
            self.stdout.write("No level changes.")
            return
        for alert in alerts:
            self.stdout.write(f"{alert.risk}: {alert.get_level_display()} — {alert.message}")
        self.stdout.write(self.style.SUCCESS(f"{len(alerts)} alert(s) raised."))
