from django.db.models.signals import post_delete, post_save, pre_save

from .middleware import get_current_user

_snapshots = {}
SKIP_FIELDS = {"updated_at", "created_at"}


def _tracked(sender):
    from .models import ProvenanceModel, Source
    return issubclass(sender, (ProvenanceModel, Source))


def _user():
    u = get_current_user()
    return u if getattr(u, "is_authenticated", False) else None


def _snapshot(instance):
    return {f.name: str(getattr(instance, f.attname)) for f in instance._meta.concrete_fields
            if f.name not in SKIP_FIELDS}


def capture_before(sender, instance, **kw):
    if not _tracked(sender) or not instance.pk:
        return
    old = sender._default_manager.filter(pk=instance.pk).first()
    if old:
        _snapshots[(sender, instance.pk)] = _snapshot(old)


def log_save(sender, instance, created, **kw):
    if not _tracked(sender):
        return
    from .models import AuditLog
    if created:
        changes = {k: {"new": v} for k, v in _snapshot(instance).items()}
    else:
        before = _snapshots.pop((sender, instance.pk), {})
        after = _snapshot(instance)
        changes = {k: {"old": before.get(k), "new": v} for k, v in after.items() if before.get(k) != v}
        if not changes:
            return
    AuditLog.objects.create(user=_user(), action="create" if created else "update",
                            model_label=sender._meta.label, object_id=str(instance.pk),
                            object_repr=str(instance)[:300], changes=changes)


def log_delete(sender, instance, **kw):
    if not _tracked(sender):
        return
    from .models import AuditLog
    AuditLog.objects.create(user=_user(), action="delete", model_label=sender._meta.label,
                            object_id=str(instance.pk), object_repr=str(instance)[:300],
                            changes=_snapshot(instance))


def connect():
    pre_save.connect(capture_before, dispatch_uid="pngpo_audit_pre")
    post_save.connect(log_save, dispatch_uid="pngpo_audit_save")
    post_delete.connect(log_delete, dispatch_uid="pngpo_audit_delete")
