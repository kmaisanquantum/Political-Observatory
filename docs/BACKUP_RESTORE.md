# Backup and restore

Two backup paths exist. Use the logical one by default; use the physical one only
for very large databases where a dump would take too long.

| Path | Command | Good for | Restores across |
| --- | --- | --- | --- |
| Logical (default) | `manage.py backup_database` / `scripts/backup.sh` | every install | SQLite ↔ PostgreSQL |
| Physical | `scripts/pg_backup.sh` (`pg_dump -Fc`) | large PostgreSQL | PostgreSQL only |

## What a backup contains

A backup is a directory, for example `/backups/pngpo-20260101T020000Z/`:

| File | Contents |
| --- | --- |
| `db.json` | `dumpdata` of every application model (content types, sessions and admin log excluded) |
| `manifest.json` | timestamp, database vendor, record counts per model, SHA-256 of `db.json`, which media archives exist |
| `media.tar.gz` | public media (politician photographs) when present |
| `private_media.tar.gz` | uploaded evidence documents when present |

Evidence documents are personal and sometimes sensitive. Treat every backup as
restricted: encrypt at rest, restrict bucket access, and set a retention period.

## Take a backup

```sh
# one directory, with verification
python manage.py backup_database --dest /backups/pngpo-$(date -u +%Y%m%dT%H%M%SZ)
python manage.py verify_backup --path /backups/pngpo-20260101T020000Z

# wrapper: retention (default 14) and optional S3 upload
BACKUP_KEEP=30 S3_BACKUP_URI=s3://pngpo-backups scripts/backup.sh
```

The command writes the dump, counts every model, archives both media roots and
records the checksum in the manifest. `verify_backup` re-reads the manifest,
recomputes the checksum and parses the dump as fixture data; it fails loudly if
anything does not match.

On Coolify, run `scripts/backup.sh` as a daily Scheduled Task on the `web`
container with `/backups` mounted as persistent storage, or run it from a machine
with Docker access against the database host.

## Restore

```sh
scripts/restore.sh /backups/pngpo-20260101T020000Z
```

The script:

1. verifies the backup (checksum and fixture parsing),
2. takes a safety backup of the current database,
3. flushes and loads `db.json`,
4. unpacks `media.tar.gz` and `private_media.tar.gz`.

For a dry run that only verifies:

```sh
python manage.py restore_database --path /backups/pngpo-… --dry-run
```

After a restore: `python manage.py check`, then confirm `/healthz/`, log in, open
`/reports/` and download one document to prove the private media volume is
mounted.

### Restoring to a new environment

1. Create a new Coolify resource with empty volumes.
2. Deploy once so migrations create the schema.
3. Copy the backup directory into the container (or download it from S3).
4. Run `python manage.py restore_database --path <dir>`.
5. Point the domain at the new resource only after the checks pass.

## Physical PostgreSQL backup

```sh
POSTGRES_HOST=db POSTGRES_USER=pngpo POSTGRES_PASSWORD=… scripts/pg_backup.sh /backups
# restore
pg_restore --clean --if-exists --no-owner --dbname="$POSTGRES_DB" /backups/pngpo-20260101T000000Z.dump
```

A physical dump does not include the media volumes; copy those separately.

## Tested behaviour

`apps/core/tests_hardening.py::BackupRestoreTests` covers the full round trip on
the test database: create a record, back up, delete the record, restore, and
assert the record returns; verify detects a tampered dump and a missing manifest;
`--dry-run` restores nothing; and the management commands work end to end.
