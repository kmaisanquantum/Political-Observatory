"""Verify a backup directory: manifest, checksum and fixture parsing."""
from django.core.management.base import BaseCommand, CommandError

from apps.core.services.backup import BackupError, verify_backup


class Command(BaseCommand):
    help = "Verify a backup directory before relying on it."

    def add_arguments(self, parser):
        parser.add_argument("--path", required=True, help="Backup directory to verify")

    def handle(self, *args, **options):
        try:
            manifest = verify_backup(options["path"])
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Backup OK: created {manifest['created_at']}, {manifest['object_count']} objects, checksum matches."))
