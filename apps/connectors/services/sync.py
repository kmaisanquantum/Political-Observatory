"""Synchronisation engine: fetch, dedupe, detect change, record history, retry.

The engine is deliberately independent of any particular source type. It calls a
connector's ``fetch``, hashes each item, upserts it into the landing zone
(:class:`FetchedRecord`) with a change status, advances the connector's cursor
and writes a :class:`SyncRun`. It never publishes anything.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.core.models import Source

from .base import get_connector
from .http import BlockedBySource, FetchError
from ..models import (
    ChangeStatus, Connector, FetchedRecord, ProcessingStatus, RunStatus, RunTrigger, ScheduleFrequency,
    SyncCursor, SyncRun,
)

logger = logging.getLogger("pngpo.udc")

RETRY_BACKOFF_MINUTES = 30
MAX_ATTEMPTS = 3

FREQUENCY_DELTA = {
    ScheduleFrequency.HOURLY: timedelta(hours=1),
    ScheduleFrequency.DAILY: timedelta(days=1),
    ScheduleFrequency.WEEKLY: timedelta(weeks=1),
    ScheduleFrequency.MONTHLY: timedelta(days=30),
}


def _upsert_record(connector, sync_run, item, dry_run):
    """Insert or update one landed item. Returns ("created"|"updated"|"unchanged")."""
    content_hash = item.content_hash()
    external_id = (item.external_id or "")[:300]
    existing = None
    if external_id:
        existing = FetchedRecord.objects.filter(connector=connector, external_id=external_id).first()
    if existing is None:
        # Second dedup pass: identical content arriving under a different id.
        existing = FetchedRecord.objects.filter(connector=connector, content_hash=content_hash).first()
        if existing is not None:
            if not dry_run:
                FetchedRecord.objects.filter(pk=existing.pk).update(last_seen_at=timezone.now())
            return "unchanged"

    if existing is None:
        if dry_run:
            return "created"
        FetchedRecord.objects.create(
            connector=connector, sync_run=sync_run, external_id=external_id, content_hash=content_hash,
            source_url=item.source_url[:1000], published_date=item.published_date, title=item.title[:400],
            raw=item.payload or {"raw": item.raw}, change_status=ChangeStatus.NEW,
        )
        return "created"

    if existing.content_hash == content_hash:
        if not dry_run:
            FetchedRecord.objects.filter(pk=existing.pk).update(last_seen_at=timezone.now(),
                                                               change_status=ChangeStatus.UNCHANGED)
        return "unchanged"

    if not dry_run:
        existing.sync_run = sync_run
        existing.content_hash = content_hash
        existing.source_url = item.source_url[:1000]
        existing.published_date = item.published_date
        existing.title = item.title[:400]
        existing.raw = item.payload or {"raw": item.raw}
        existing.change_status = ChangeStatus.CHANGED
        existing.save(update_fields=["sync_run", "content_hash", "source_url", "published_date", "title",
                                     "raw", "change_status", "last_seen_at"])
    return "updated"


def run_connector(connector, *, trigger=RunTrigger.MANUAL, user=None, dry_run=False, max_records=None,
                  attempt=1):
    """Run one connector. Returns the finished :class:`SyncRun` (never raises)."""
    started = timezone.now()
    cursor, _ = SyncCursor.objects.get_or_create(connector=connector)
    run = SyncRun.objects.create(
        connector=connector, trigger=trigger, status=RunStatus.RUNNING, started_at=started,
        cursor_before=dict(cursor.value or {}), is_dry_run=dry_run, created_by=user, attempt=attempt,
    )
    try:
        instance = get_connector(connector, max_records=max_records)
        result = instance.fetch(dict(cursor.value or {}))
        run.bytes_fetched = result.bytes_fetched
        if result.not_modified:
            run.summary = "No change since the last run (HTTP 304)."
            run.status = RunStatus.COMPLETED
        else:
            created = updated = unchanged = failed = 0
            for item in result.items:
                try:
                    outcome = _upsert_record(connector, run, item, dry_run)
                except Exception as exc:  # one bad item must not fail the run
                    failed += 1
                    logger.warning("UDC item failed for connector %s: %s", connector.pk, exc)
                    continue
                if outcome == "created":
                    created += 1
                elif outcome == "updated":
                    updated += 1
                else:
                    unchanged += 1
            run.records_fetched = len(result.items)
            run.records_created = created
            run.records_updated = updated
            run.records_unchanged = unchanged
            run.records_failed = failed
            run.status = RunStatus.PARTIAL if failed else RunStatus.COMPLETED
            run.summary = (f"{len(result.items)} item(s): {created} new, {updated} changed, "
                           f"{unchanged} unchanged, {failed} failed.")
            if not dry_run:
                cursor.value = result.cursor or {}
                cursor.save(update_fields=["value", "updated_at"])
                run.cursor_after = dict(cursor.value)
    except BlockedBySource as exc:
        run.status = RunStatus.BLOCKED
        run.error = str(exc)
        run.summary = "Blocked by the source; the connector stopped and will not circumvent the block."
    except (FetchError, ValueError, NotImplementedError) as exc:
        run.status = RunStatus.FAILED
        run.error = str(exc)
    except Exception as exc:  # unexpected: log, keep the platform healthy
        run.status = RunStatus.FAILED
        run.error = f"{type(exc).__name__}: {exc}"
        logger.exception("UDC connector %s raised", connector.pk)

    run.finished_at = timezone.now()
    if run.status in (RunStatus.FAILED, RunStatus.PARTIAL) and attempt < MAX_ATTEMPTS:
        run.next_retry_at = run.finished_at + RETRY_BACKOFF_MINUTES * attempt * timedelta(minutes=1)
    run.save()

    _update_connector_state(connector, run)
    _update_source_state(connector.source, run)
    return run


def _update_connector_state(connector, run):
    connector.last_run_at = run.finished_at
    connector.last_status = run.status
    if run.status == RunStatus.COMPLETED:
        connector.last_error = ""
        connector.consecutive_failures = 0
    elif run.status in (RunStatus.FAILED, RunStatus.BLOCKED):
        connector.last_error = run.error[:2000]
        connector.consecutive_failures += 1
    connector.save(update_fields=["last_run_at", "last_status", "last_error", "consecutive_failures",
                                  "updated_at"])


def _update_source_state(source, run):
    if run.status in (RunStatus.COMPLETED, RunStatus.PARTIAL):
        source.last_success_at = run.finished_at
        source.last_error = "" if run.status == RunStatus.COMPLETED else run.error[:1000]
    elif run.status in (RunStatus.FAILED, RunStatus.BLOCKED):
        source.last_error = (run.error or "")[:2000]
    source.save(update_fields=["last_success_at", "last_error", "updated_at"])


def run_pipeline(connector, *, trigger=RunTrigger.MANUAL, user=None, dry_run=False, max_records=None):
    """Run a connector, then extract and map the newly landed records."""
    from .mapping import process_pending

    run = run_connector(connector, trigger=trigger, user=user, dry_run=dry_run, max_records=max_records)
    if not dry_run and run.status in (RunStatus.COMPLETED, RunStatus.PARTIAL):
        process_pending(connector=connector, limit=connector.max_records_per_run)
    return run


def due_connectors(now=None):
    now = now or timezone.now()
    due = []
    for connector in Connector.objects.filter(is_active=True).select_related("source"):
        delta = FREQUENCY_DELTA.get(connector.schedule_frequency)
        if delta is None:
            continue
        baseline = connector.last_run_at or connector.created_at
        if baseline is None or now - baseline >= delta:
            due.append(connector)
    return due


def run_due(*, trigger=RunTrigger.SCHEDULE, user=None, dry_run=False):
    runs = []
    for connector in due_connectors():
        runs.append(run_pipeline(connector, trigger=trigger, user=user, dry_run=dry_run))
    return runs


def retry_failed(*, user=None, limit=10):
    """Retry failed/partial runs whose backoff has elapsed, up to ``MAX_ATTEMPTS``."""
    now = timezone.now()
    candidates = SyncRun.objects.filter(
        status__in=[RunStatus.FAILED, RunStatus.PARTIAL],
        next_retry_at__isnull=False, next_retry_at__lte=now, attempt__lt=MAX_ATTEMPTS,
    ).select_related("connector")[:limit]
    runs = []
    for previous in candidates:
        if not previous.connector.is_active:
            continue
        runs.append(run_pipeline(previous.connector, trigger=RunTrigger.SCHEDULE, user=user,
                                 attempt=previous.attempt + 1))
    return runs


def reset_stuck_runs():
    """Mark runs left in RUNNING by a crash as failed so they can be retried."""
    cutoff = timezone.now() - timedelta(hours=1)
    return SyncRun.objects.filter(status=RunStatus.RUNNING, started_at__lt=cutoff).update(
        status=RunStatus.FAILED, error="Run did not finish (interrupted); marked failed for retry.",
        finished_at=timezone.now())
