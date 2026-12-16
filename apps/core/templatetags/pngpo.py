from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

BADGE_CLASSES = {
    "verified": "badge-verified",
    "pending": "badge-pending",
    "draft": "badge-draft",
    "rejected": "badge-rejected",
    "archived": "badge-draft",
    "analytical_inference": "badge-analytical",
    "unverified_claim": "badge-unverified",
    "reported": "badge-pending",
}


@register.filter
def badge_class(value):
    return BADGE_CLASSES.get(value, "badge-draft")


@register.simple_tag
def status_badge(status, label=None):
    """Render a verification / claim-basis pill with consistent styling."""
    if not status:
        return ""
    text = label or str(status).replace("_", " ").replace("-", " ").capitalize()
    return format_html('<span class="{}">{}</span>', BADGE_CLASSES.get(status, "badge-draft"), text)


@register.filter
def pct(value, digits=1):
    try:
        return f"{float(value):.{int(digits)}f}%"
    except (TypeError, ValueError):
        return "—"


@register.filter
def get_item(mapping, key):
    if hasattr(mapping, "get"):
        return mapping.get(key)
    return None


@register.filter
def dict_value(mapping, key):
    value = get_item(mapping, key)
    return value if value is not None else ""


@register.simple_tag
def confidence_bar(value, maximum=100):
    try:
        width = max(0, min(100, round(float(value) / float(maximum) * 100)))
    except (TypeError, ValueError, ZeroDivisionError):
        return mark_safe('<span class="muted">insufficient data</span>')
    return format_html(
        '<span class="inline-flex h-2 w-24 overflow-hidden rounded bg-ink-200 align-middle">'
        '<span class="h-2 bg-ink-700" style="width:{}%"></span></span>', width
    )


@register.filter
def yesno_unknown(value):
    if value is None:
        return "Unknown"
    return "Yes" if value else "No"


@register.filter
def short_date(value):
    if not value:
        return "—"
    try:
        return value.strftime("%d %b %Y")
    except AttributeError:
        return str(value)


@register.inclusion_tag("core/_record_annotations.html", takes_context=True)
def record_annotations(context, obj):
    """Corrections, published replies and (for permitted roles) analyst notes."""
    from django.contrib.contenttypes.models import ContentType

    from apps.core.models import AnalystNote, Correction, RightOfReply

    user = context.get("user")
    content_type = ContentType.objects.get_for_model(obj)
    corrections = Correction.objects.filter(
        content_type=content_type, object_id=obj.pk, status=Correction.Status.ACCEPTED, is_published=True
    )
    replies = RightOfReply.objects.filter(
        content_type=content_type, object_id=obj.pk, status=RightOfReply.Status.PUBLISHED
    )
    notes = AnalystNote.objects.none()
    if getattr(user, "can_view_analyst_notes", False):
        notes = AnalystNote.objects.filter(content_type=content_type, object_id=obj.pk).select_related("author")
    return {
        "record": obj,
        "corrections": corrections,
        "replies": replies,
        "notes": notes,
        "content_type": content_type,
        "can_view_notes": getattr(user, "can_view_analyst_notes", False),
    }


STAGE_CLASSES = {
    "allegation": "badge-unverified",
    "reported_concern": "badge-pending",
    "investigation_commenced": "badge-pending",
    "official_findings": "badge-analytical",
    "court_proceedings": "badge-analytical",
    "conviction": "badge-rejected",
    "acquittal": "badge-verified",
    "dismissed_withdrawn": "badge-draft",
}


@register.simple_tag
def stage_badge(stage, label=None):
    """Render one of the eight accountability stages. Never reworded or merged."""
    if not stage:
        return ""
    text = label or str(stage).replace("_", " ").capitalize()
    return format_html('<span class="{}">{}</span>', STAGE_CLASSES.get(stage, "badge-draft"), text)


@register.filter
def money(value, currency="PGK"):
    try:
        return f"{currency} {float(value):,.0f}"
    except (TypeError, ValueError):
        return "—"
