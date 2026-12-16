"""Source and connector health summaries derived from the sync history."""
from django.utils import timezone

from ..models import Connector, FetchedRecord, ProcessingStatus, RunStatus, SyncRun


def connector_health(connector):
    runs = SyncRun.objects.filter(connector=connector)
    recent = list(runs[:10])
    total = runs.count()
    ok = runs.filter(status=RunStatus.COMPLETED).count()
    failed = runs.filter(status__in=[RunStatus.FAILED, RunStatus.BLOCKED]).count()
    last = recent[0] if recent else None
    if not connector.is_active:
        state = "disabled"
    elif failed and ok == 0:
        state = "down"
    elif connector.consecutive_failures >= 3:
        state = "failing"
    elif connector.consecutive_failures > 0:
        state = "degraded"
    elif total:
        state = "healthy"
    else:
        state = "idle"
    durations = [r.duration_seconds for r in recent if r.duration_seconds is not None]
    return {
        "connector": connector,
        "state": state,
        "runs": total,
        "success_rate": round(ok / total * 100) if total else None,
        "consecutive_failures": connector.consecutive_failures,
        "last_run": last.finished_at if last else None,
        "last_status": connector.last_status,
        "last_error": connector.last_error,
        "avg_duration": round(sum(durations) / len(durations), 2) if durations else None,
        "records": connector.records.count() if hasattr(connector, "records") else 0,
    }


def source_health():
    rows = []
    connectors = Connector.objects.select_related("source").all()
    by_source = {}
    for connector in connectors:
        by_source.setdefault(connector.source_id, {"source": connector.source, "connectors": []})
        by_source[connector.source_id]["connectors"].append(connector_health(connector))
    for entry in by_source.values():
        states = [c["state"] for c in entry["connectors"]]
        if any(state in {"down", "failing"} for state in states):
            entry["state"] = "attention"
        elif any(state == "degraded" for state in states):
            entry["state"] = "degraded"
        elif states and all(state == "disabled" for state in states):
            entry["state"] = "disabled"
        else:
            entry["state"] = "healthy"
        rows.append(entry)
    rows.sort(key=lambda r: (r["state"] != "attention", r["source"].name))
    return rows


def overview_stats():
    now = timezone.now()
    day_ago = now - timezone.timedelta(days=1)
    recent = [r.duration_seconds for r in SyncRun.objects.order_by("-started_at")[:50]
              if r.duration_seconds is not None]
    return {
        "sources": Connector.objects.values("source").distinct().count(),
        "connectors": Connector.objects.count(),
        "active_connectors": Connector.objects.filter(is_active=True).count(),
        "records": FetchedRecord.objects.count(),
        "pending_extraction": FetchedRecord.objects.filter(
            processing_status__in=[ProcessingStatus.PENDING, ProcessingStatus.EXTRACTED]).count(),
        "failed_runs": SyncRun.objects.filter(status__in=[RunStatus.FAILED, RunStatus.BLOCKED]).count(),
        "runs_24h": SyncRun.objects.filter(started_at__gte=day_ago).count(),
        "last_run": SyncRun.objects.order_by("-started_at").first(),
        "avg_duration": round(sum(recent) / len(recent), 2) if recent else None,
    }
