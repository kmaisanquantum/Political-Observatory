"""Collect a source page for analyst review, respecting robots.txt and copyright.

This command deliberately does very little:
* It refuses to run for a source with no recorded robots/copyright note.
* It reads robots.txt and skips a URL that is disallowed.
* It sends no credentials, cookies or custom headers beyond a contact user agent.
* It never retries with authentication and never tries to defeat a block: a
  401/403/429 stops collection for that source and records the reason.
* Whatever it stores is pending review; nothing is published automatically.
"""
import re
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.core.models import Document, Source
from apps.core.services.documents import find_duplicate, rebuild_chunks, sha256_of
from apps.core.services.extraction import extract_text

USER_AGENT = "PNGPO/1.0 (political observatory research; contact the site operator)"
BLOCKING_STATUSES = {401, 403, 429}
MAX_PAGE_BYTES = 5 * 1024 * 1024


def _robots_allows(url):
    """Return (allowed, reason). Fail closed when robots.txt cannot be read."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = RobotFileParser()
    parser.set_url(robots_url)
    try:
        response = requests.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=15)
    except requests.RequestException as exc:
        return False, f"robots.txt unreachable: {exc}"
    if response.status_code >= 400:
        return True, f"robots.txt returned HTTP {response.status_code}; treated as no restrictions published"
    parser.parse(response.text.splitlines())
    if parser.can_fetch(USER_AGENT, url):
        return True, ""
    return False, "robots.txt disallows this URL for our user agent"


def _title_from_html(text, fallback):
    match = re.search(r"<title[^>]*>(.*?)</title>", text, flags=re.IGNORECASE | re.DOTALL)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()[:300]
    return fallback


class Command(BaseCommand):
    help = "Fetch a source page once, subject to robots.txt, and queue it as a document for review."

    def add_arguments(self, parser):
        parser.add_argument("--source-id", type=int, help="Only collect this source")
        parser.add_argument("--limit", type=int, default=5, help="Maximum sources to attempt")
        parser.add_argument("--dry-run", action="store_true", help="Check robots.txt and connectivity only")

    def handle(self, *args, **options):
        sources = Source.objects.filter(is_active=True).exclude(url="")
        if options["source_id"]:
            sources = sources.filter(pk=options["source_id"])
        sources = sources[: options["limit"]]
        if not sources:
            self.stdout.write("No active sources with a URL.")
            return
        for source in sources:
            if not (source.robots_policy or "").strip():
                source.last_error = "Refused: no robots.txt / copyright note recorded for this source."
                source.save(update_fields=["last_error", "updated_at"])
                self.stderr.write(f"{source}: refused — no robots/copyright note recorded.")
                continue
            allowed, reason = _robots_allows(source.url)
            if not allowed:
                source.last_error = f"Refused by robots policy: {reason}"
                source.save(update_fields=["last_error", "updated_at"])
                self.stderr.write(f"{source}: {reason}")
                continue
            if options["dry_run"]:
                self.stdout.write(f"{source}: robots check passed.")
                continue
            try:
                response = requests.get(source.url, headers={"User-Agent": USER_AGENT}, timeout=30, stream=True)
            except requests.RequestException as exc:
                source.last_error = f"Fetch failed: {exc}"
                source.save(update_fields=["last_error", "updated_at"])
                self.stderr.write(f"{source}: fetch failed — {exc}")
                continue
            if response.status_code in BLOCKING_STATUSES:
                source.last_error = (f"Stopped: HTTP {response.status_code}. The site refused access; "
                                     "collection will not attempt to bypass it.")
                source.save(update_fields=["last_error", "updated_at"])
                self.stderr.write(f"{source}: HTTP {response.status_code}; not retried with credentials.")
                continue
            if response.status_code != 200:
                source.last_error = f"HTTP {response.status_code}"
                source.save(update_fields=["last_error", "updated_at"])
                continue
            content_type = response.headers.get("Content-Type", "")
            if "html" not in content_type and "text" not in content_type:
                source.last_error = f"Unsupported content type: {content_type}"
                source.save(update_fields=["last_error", "updated_at"])
                continue
            payload = response.content[:MAX_PAGE_BYTES]
            if len(response.content) > MAX_PAGE_BYTES:
                source.last_error = "Stopped: page larger than the 5 MB collection limit."
                source.save(update_fields=["last_error", "updated_at"])
                continue
            text, _ = extract_text(payload, "page.html")
            title = _title_from_html(payload.decode("utf-8", errors="replace"), source.name)
            digest = sha256_of(payload)
            duplicate = find_duplicate(digest)
            filename = urlparse(source.url).path.rsplit("/", 1)[-1] or "page.html"
            document = Document(
                title=title,
                original_filename=filename,
                mime_type=content_type[:120],
                size_bytes=len(payload),
                sha256=digest,
                source=source,
                source_reference=source.url,
                duplicate_of=duplicate,
                extracted_text=text,
                extraction_status=(Document.ExtractionStatus.EXTRACTED if text
                                   else Document.ExtractionStatus.EMPTY),
            )
            document.file.save(filename, ContentFile(payload), save=False)
            document.save()
            rebuild_chunks(document)
            source.last_success_at = timezone.now()
            source.last_error = ""
            source.save(update_fields=["last_success_at", "last_error", "updated_at"])
            self.stdout.write(self.style.SUCCESS(
                f"{source}: collected “{title}” (document {document.pk}, pending review)."))
        self.stdout.write("Collection finished. Nothing was published; documents await analyst review.")
