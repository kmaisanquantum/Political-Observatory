from django.contrib import admin
from django.utils import timezone

from .models import AnalystNote, AuditLog, Correction, Document, DocumentChunk, RightOfReply, Source, VerificationStatus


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
        elif obj.verification_status == VerificationStatus.VERIFIED and not obj.verified_at:
            obj.verified_by, obj.verified_at = request.user, timezone.now()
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
    search_fields = ("object_repr", "object_id")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_module_permission(self, request):
        return request.user.is_authenticated and request.user.can_administer

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Document)
class DocumentAdmin(ProvenanceAdmin):
    list_display = ("title", "source", "published_date", "extraction_status", "review_status", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("extraction_status", "review_status", "is_public_evidence")
    search_fields = ("title", "original_filename", "extracted_text")
    readonly_fields = ProvenanceAdmin.readonly_fields + (
        "sha256", "size_bytes", "mime_type", "extraction_status", "extraction_error", "page_count", "reviewed_by",
        "reviewed_at", "duplicate_of",
    )
    actions = ProvenanceAdmin.actions + ["approve_documents", "reject_documents"]

    def _review(self, request, queryset, status):
        if not request.user.can_view_analyst_notes:
            self.message_user(request, "Your role cannot review documents.", level="error")
            return
        for obj in queryset:
            obj.review_status = status
            obj.reviewed_by, obj.reviewed_at = request.user, timezone.now()
            obj.save()

    @admin.action(description="Approve selected documents")
    def approve_documents(self, request, queryset):
        self._review(request, queryset, Document.ReviewStatus.APPROVED)

    @admin.action(description="Reject selected documents")
    def reject_documents(self, request, queryset):
        self._review(request, queryset, Document.ReviewStatus.REJECTED)


@admin.register(DocumentChunk)
class DocumentChunkAdmin(RoleAdmin):
    list_display = ("document", "index", "char_start", "char_end", "embedding_model")
    list_filter = ("embedding_model",)
    search_fields = ("text",)


class AnalystNoteInline(admin.TabularInline):
    model = AnalystNote
    extra = 0
    fields = ("body", "pinned", "author")


@admin.register(Correction)
class CorrectionAdmin(ProvenanceAdmin):
    list_display = ("summary", "content_type", "object_id", "status", "is_published", "created_at")
    list_filter = ProvenanceAdmin.list_filter + ("status", "is_published")
    search_fields = ("summary", "detail")
    actions = ProvenanceAdmin.actions + ["accept_corrections", "reject_corrections"]

    def _resolve(self, request, queryset, status, publish):
        for obj in queryset:
            obj.status = status
            obj.is_published = publish and status == Correction.Status.ACCEPTED
            obj.resolved_at = timezone.now()
            obj.save()

    @admin.action(description="Accept and publish selected corrections")
    def accept_corrections(self, request, queryset):
        if not request.user.can_view_analyst_notes:
            self.message_user(request, "Your role cannot resolve corrections.", level="error")
            return
        self._resolve(request, queryset, Correction.Status.ACCEPTED, True)

    @admin.action(description="Reject selected corrections")
    def reject_corrections(self, request, queryset):
        if not request.user.can_view_analyst_notes:
            self.message_user(request, "Your role cannot resolve corrections.", level="error")
            return
        self._resolve(request, queryset, Correction.Status.REJECTED, False)


@admin.register(RightOfReply)
class RightOfReplyAdmin(ProvenanceAdmin):
    list_display = ("respondent_name", "content_type", "object_id", "status", "created_at")
    list_filter = ProvenanceAdmin.list_filter + ("status",)
    search_fields = ("respondent_name", "response_text")


@admin.register(AnalystNote)
class AnalystNoteAdmin(admin.ModelAdmin):
    """Analyst notes are internal: no public view ever renders them."""

    list_display = ("content_type", "object_id", "author", "pinned", "created_at")
    list_filter = ("pinned", "content_type")
    search_fields = ("body",)

    def has_module_permission(self, request):
        return request.user.is_authenticated and request.user.can_view_analyst_notes

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_authenticated and request.user.can_administer

    def save_model(self, request, obj, form, change):
        if not change:
            obj.author = request.user
        super().save_model(request, obj, form, change)
