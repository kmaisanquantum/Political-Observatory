from django.conf import settings
from django.urls import NoReverseMatch, reverse

from .navigation import NAV


def navigation(request):
    current = request.path
    items = []
    for slug, label, url_name, phase in NAV:
        if slug == "administration":
            url, ready = "/admin/", True
        else:
            try:
                url, ready = reverse(url_name), True
            except NoReverseMatch:
                url, ready = reverse("section", args=[slug]), False
        items.append(
            {
                "slug": slug,
                "label": label,
                "url": url,
                "phase": phase,
                "ready": ready,
                "active": current == url or (url != "/" and current.startswith(url)),
            }
        )
    return {"nav_items": items}


def site(request):
    return {
        "SITE_NAME": settings.SITE_NAME,
        "SITE_URL": settings.SITE_URL,
        "PUBLIC_VERIFICATION_STATUS": settings.PUBLIC_VERIFICATION_STATUS,
        "show_analyst_notes": bool(getattr(request.user, "can_view_analyst_notes", False)),
    }
