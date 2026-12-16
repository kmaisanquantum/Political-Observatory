"""Create a logical backup (dumpdata + media archives) in a target directory."""
from django.core.management.base import BaseCommand, CommandError

from apps.core.services.backup import BackupError, create_backup


class Command(BaseCommand):
    help = "Write a portable backup (db.json, manifest, media archives) to a directory."

    def add_arguments(self, parser):
        parser.add_argument("--dest", required=True, help="Destination directory for this backup")

    def handle(self, *args, **options):
        try:
            manifest = create_backup(options["dest"])
        except (BackupError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        total = sum(manifest["record_counts"].values())
        self.stdout.write(self.style.SUCCESS(
            f"Backup written to {options['dest']}: {total} records, {manifest['dump_bytes']} bytes of dump."))
