from django.contrib import admin
from django.utils import timezone

from .models import AuditLog, Source, VerificationStatus


class RoleAdmin(admin.ModelAdmin):
    """Permissions come from PNGPO roles, not per-model Django permissions."""

    def has_module_permission(self, request):
        u = request.user
        return u.is_authenticated and (u.is_superuser or u.can_edit_records or u.can_view_analyst_notes)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return request.user.is_authenticated and request.user.can_edit_records

    def has_change_permission(self, request, obj=None):
        return request.user.is_authenticated and request.user.can_edit_records

    def has_delete_permission(self, request, obj=None):
        return request.user.is_authenticated and request.user.can_administer


class ProvenanceAdmin(RoleAdmin):
    list_filter = ("verification_status",)
    readonly_fields = ("verified_by", "verified_at", "created_by", "created_at", "updated_at")
    actions = ["mark_verified", "mark_pending", "archive"]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        # Editors cannot self-verify: only verifier roles may set VERIFIED.
        if obj.verification_status == VerificationStatus.VERIFIED and not request.user.can_verify:
            obj.verification_status = VerificationStatus.PENDING
        super().save_model(request, obj, form, change)

    def _set_status(self, request, queryset, status):
        if not request.user.can_verify:
            self.message_user(request, "Your role cannot change verification status.", level="error")
            return
        for obj in queryset:  # per-object save so the audit trail records each change
            obj.verification_status = status
            if status == VerificationStatus.VERIFIED:
                obj.verified_by, obj.verified_at = request.user, timezone.now()
            obj.save()

    @admin.action(description="Mark selected as verified")
    def mark_verified(self, request, queryset):
        self._set_status(request, queryset, VerificationStatus.VERIFIED)

    @admin.action(description="Mark selected as pending review")
    def mark_pending(self, request, queryset):
        self._set_status(request, queryset, VerificationStatus.PENDING)

    @admin.action(description="Archive selected")
    def archive(self, request, queryset):
        self._set_status(request, queryset, VerificationStatus.ARCHIVED)


@admin.register(Source)
class SourceAdmin(RoleAdmin):
    list_display = ("name", "category", "collection_frequency", "is_active", "last_success_at")
    list_filter = ("category", "is_active")
    search_fields = ("name", "url")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "user", "action", "model_label", "object_repr")
    list_filter = ("action", "model_label")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_module_permission(self, request): return request.user.is_authenticated and request.user.can_administer
    def has_view_permission(self, request, obj=None): return self.has_module_permission(request)
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False
    def has_delete_permission(self, request, obj=None): return False
