from django.urls import reverse
from .navigation import NAV


def navigation(request):
    items = []
    for slug, label, url_name, phase in NAV:
        if slug == "administration":
            url = "/admin/"
        else:
            url = reverse(url_name) if url_name else reverse("section", args=[slug])
        items.append({"slug": slug, "label": label, "url": url, "phase": phase, "ready": bool(url_name) or slug == "administration"})
    return {"nav_items": items}
