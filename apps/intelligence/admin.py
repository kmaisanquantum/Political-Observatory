from django.contrib import admin, messages

from apps.core.admin import ProvenanceAdmin

from . import models as m


@admin.register(m.PublicStatement)
class PublicStatementAdmin(ProvenanceAdmin):
    list_display = ("date", "speaker", "speaker_text", "topic", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("evidence_type",)
    search_fields = ("speaker__full_name", "speaker_text", "topic", "paraphrase")
    autocomplete_fields = ("speaker",)


@admin.register(m.NewsArticle)
class NewsArticleAdmin(ProvenanceAdmin):
    list_display = ("title", "publication", "published_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("publication",)
    search_fields = ("title", "publication", "summary")


@admin.register(m.RiskIndicator)
class RiskIndicatorAdmin(admin.ModelAdmin):
    list_display = ("label", "key", "weight", "higher_is_riskier", "is_active", "sort_order")
    list_editable = ("weight", "is_active", "sort_order")
    search_fields = ("label", "key")


class RiskIndicatorReadingInline(admin.TabularInline):
    model = m.RiskIndicatorReading
    extra = 0
    autocomplete_fields = ("indicator",)


@admin.register(m.PoliticalRisk)
class PoliticalRiskAdmin(ProvenanceAdmin):
    list_display = ("name", "category", "is_active", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("category", "is_active")
    search_fields = ("name", "description")
    inlines = [RiskIndicatorReadingInline]
    actions = ["evaluate_alerts"]

    @admin.action(description="Evaluate alerts for the selected risks")
    def evaluate_alerts(self, request, queryset):
        from apps.intelligence.services.risk import evaluate_alert

        created = 0
        for risk in queryset:
            if evaluate_alert(risk, actor=request.user) is not None:
                created += 1
        self.message_user(request, f"{created} alert(s) raised.", level=messages.INFO)


@admin.register(m.RiskIndicatorReading)
class RiskIndicatorReadingAdmin(admin.ModelAdmin):
    list_display = ("risk", "indicator", "value", "observed_date")
    list_filter = ("indicator",)
    search_fields = ("risk__name", "evidence_reference")
    autocomplete_fields = ("risk", "indicator")


@admin.register(m.IntelligenceAlert)
class IntelligenceAlertAdmin(ProvenanceAdmin):
    list_display = ("risk", "level", "score", "created_at", "is_active", "acknowledged_by")
    list_filter = ProvenanceAdmin.list_filter + ("level", "is_active")
    search_fields = ("risk__name", "message")
    readonly_fields = ("risk", "level", "score", "previous_level", "message", "readings", "created_at")
    actions = ["acknowledge"]

    @admin.action(description="Acknowledge selected alerts")
    def acknowledge(self, request, queryset):
        from django.utils import timezone

        count = queryset.filter(acknowledged_at__isnull=True).update(
            acknowledged_by=request.user, acknowledged_at=timezone.now(), is_active=False)
        self.message_user(request, f"{count} alert(s) acknowledged.")
