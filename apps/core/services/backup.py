"""Logical backup and restore.

A backup is a directory holding:
    db.json          Django dumpdata of the whole database
    manifest.json    timestamp, counts per model, sha256 of db.json, Django version
    media.tar.gz     public media (optional, if present)
    private_media.tar.gz  uploaded evidence documents (optional, if present)

Logical dumps are portable between SQLite and PostgreSQL, which is why they are
the default. A physical `pg_dump` remains the right choice for very large
installations; scripts/pg_backup.sh documents that path.
"""
import hashlib
import json
import tarfile
from pathlib import Path

from django.conf import settings
from django.core import serializers
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

MANIFEST = "manifest.json"
DUMP = "db.json"
EXCLUDED_APPS = {"contenttypes", "sessions", "admin"}


class BackupError(Exception):
    pass


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _archive(source, target):
    if not source.exists():
        return False
    with tarfile.open(target, "w:gz") as archive:
        archive.add(source, arcname=source.name)
    return True


def create_backup(destination):
    """Write a backup into `destination` and return its manifest."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    dump_path = destination / DUMP
    with open(dump_path, "w", encoding="utf-8") as handle:
        call_command("dumpdata", exclude=list(EXCLUDED_APPS), indent=None, stdout=handle)

    counts = {}
    for model in _tracked_models():
        counts[model._meta.label] = model._default_manager.count()

    archived = {
        "media": _archive(Path(settings.MEDIA_ROOT), destination / "media.tar.gz"),
        "private_media": _archive(Path(settings.PRIVATE_MEDIA_ROOT), destination / "private_media.tar.gz"),
    }
    manifest = {
        "created_at": timezone.now().isoformat(),
        "database_vendor": connection.vendor,
        "dump": DUMP,
        "dump_sha256": _sha256(dump_path),
        "dump_bytes": dump_path.stat().st_size,
        "record_counts": counts,
        "archives": archived,
    }
    with open(destination / MANIFEST, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
    return manifest


def _tracked_models():
    from django.apps import apps

    for model in apps.get_models():
        if model._meta.app_label in EXCLUDED_APPS:
            continue
        yield model


def read_manifest(source):
    source = Path(source)
    manifest_path = source / MANIFEST
    if not manifest_path.is_file():
        raise BackupError(f"No {MANIFEST} in {source}.")
    with open(manifest_path, encoding="utf-8") as handle:
        manifest = json.load(handle)
    dump_path = source / manifest.get("dump", DUMP)
    if not dump_path.is_file():
        raise BackupError("The manifest lists a dump that is missing.")
    actual = _sha256(dump_path)
    if actual != manifest.get("dump_sha256"):
        raise BackupError("Dump checksum does not match the manifest; the backup is corrupt or was modified.")
    return manifest


def verify_backup(source):
    """Check the manifest, checksum and that the dump parses as fixture data."""
    manifest = read_manifest(source)
    try:
        with open(Path(source) / manifest["dump"], encoding="utf-8") as handle:
            objects = list(serializers.deserialize("json", handle.read()))
    except Exception as exc:
        raise BackupError(f"Dump could not be parsed: {exc}") from exc
    manifest["object_count"] = len(objects)
    return manifest


def restore_backup(source, *, flush=True, dry_run=False):
    """Restore a backup directory. Returns the manifest."""
    manifest = verify_backup(source)
    if dry_run:
        return manifest
    dump_path = Path(source) / manifest["dump"]
    if flush:
        call_command("flush", interactive=False, verbosity=0)
    call_command("loaddata", str(dump_path), verbosity=0)
    return manifest
