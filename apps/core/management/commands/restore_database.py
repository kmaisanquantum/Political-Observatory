"""Restore a backup directory into the current database.

Destructive: flushes the database first unless --no-flush is given. Always verify
and take a fresh backup before restoring.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.core.services.backup import BackupError, restore_backup


class Command(BaseCommand):
    help = "Restore a backup directory created by backup_database."

    def add_arguments(self, parser):
        parser.add_argument("--path", required=True, help="Backup directory to restore")
        parser.add_argument("--no-flush", action="store_true", help="Load data without flushing first")
        parser.add_argument("--dry-run", action="store_true", help="Verify only; change nothing")

    def handle(self, *args, **options):
        try:
            manifest = restore_backup(options["path"], flush=not options["no_flush"],
                                      dry_run=options["dry_run"])
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        verb = "verified" if options["dry_run"] else "restored"
        self.stdout.write(self.style.SUCCESS(
            f"Backup {verb}: {manifest['object_count']} objects from {manifest['created_at']}."))
