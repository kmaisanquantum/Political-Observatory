from django.contrib import admin

from apps.core.admin import ProvenanceAdmin

from .models import Report


@admin.register(Report)
class ReportAdmin(ProvenanceAdmin):
    list_display = ("title", "kind", "status", "access_level", "confidence", "published_at")
    list_filter = ProvenanceAdmin.list_filter + ("kind", "status", "access_level", "confidence")
    search_fields = ("title", "executive_summary")
    readonly_fields = ("generated_at", "published_at", "findings", "sources", "parameters")
    actions = ["publish_reports"]

    @admin.action(description="Publish selected reports")
    def publish_reports(self, request, queryset):
        for report in queryset:
            report.publish(request.user)
        self.message_user(request, f"{queryset.count()} report(s) published.")
