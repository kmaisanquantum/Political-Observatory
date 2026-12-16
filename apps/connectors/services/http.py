"""Shared HTTP layer for every connector.

Design rules, mirroring ``apps.core.management.commands.collect_sources``:

* A contact user agent is always sent; no other identifying headers are added.
* robots.txt is honoured and *fails closed* when it cannot be read.
* 401/403/429 stop the fetch — the client never retries with credentials and
  never tries to defeat a block.
* Responses are size-capped and time-limited.
* Credentials are read from an environment variable named by the connector; the
  value is never stored on a model, never logged and never written to a record.
"""
import logging
import os
from dataclasses import dataclass, field
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from django.conf import settings

logger = logging.getLogger("pngpo.udc")


def _default_user_agent():
    """A truthful identifying user agent with a contact URL, as good crawling etiquette."""
    site = getattr(settings, "SITE_URL", "") or "https://example.org"
    return f"PNGPO-UDC/1.0 (PNG Political Observatory; +{site})"


USER_AGENT = _default_user_agent()
BLOCKING_STATUSES = {401, 403, 429}
DEFAULT_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_TIMEOUT = 30


class FetchError(Exception):
    """A recoverable fetch failure (network, timeout, HTTP >= 400)."""


class BlockedBySource(FetchError):
    """The source refused access (401/403/429). Never retried automatically."""


@dataclass
class FetchResponse:
    status: int
    url: str
    content: bytes = b""
    headers: dict = field(default_factory=dict)
    not_modified: bool = False

    @property
    def text(self):
        encoding = "utf-8"
        content_type = self.headers.get("Content-Type", "")
        if "charset=" in content_type:
            encoding = content_type.split("charset=", 1)[1].split(";", 1)[0].strip() or "utf-8"
        try:
            return self.content.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            return self.content.decode("utf-8", errors="replace")

    @property
    def content_type(self):
        return self.headers.get("Content-Type", "")


_robots_cache = {}


def robots_allows(url, user_agent=USER_AGENT):
    """Return (allowed, reason). Fail closed: an unreadable robots.txt blocks."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    if robots_url in _robots_cache:
        parser = _robots_cache[robots_url]
    else:
        parser = RobotFileParser()
        parser.set_url(robots_url)
        try:
            response = requests.get(robots_url, headers={"User-Agent": user_agent}, timeout=15)
        except requests.RequestException as exc:
            return False, f"robots.txt unreachable: {exc}"
        if response.status_code >= 400:
            # No published policy: treat as unrestricted (matches collect_sources).
            parser.allow_all = True
        else:
            parser.parse(response.text.splitlines())
        _robots_cache[robots_url] = parser
    if parser.can_fetch(user_agent, url):
        return True, ""
    return False, "robots.txt disallows this URL for our user agent"


def resolve_credentials(auth_env_var):
    """Read a credential from the environment. Returns {} or {'Authorization': ...}."""
    if not auth_env_var:
        return {}
    value = os.environ.get(auth_env_var)
    if not value:
        return {}
    return {"Authorization": value}


class HttpClient:
    """A thin, policy-aware wrapper over ``requests``."""

    def __init__(self, *, respect_robots=True, user_agent=USER_AGENT, auth_env_var="", timeout=DEFAULT_TIMEOUT,
                 max_bytes=DEFAULT_MAX_BYTES):
        self.respect_robots = respect_robots
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.auth_env_var = auth_env_var
        self.session = requests.Session()

    def _headers(self, extra=None):
        headers = {"User-Agent": self.user_agent, "Accept": "*/*"}
        headers.update(resolve_credentials(self.auth_env_var))
        if extra:
            headers.update(extra)
        return headers

    def fetch(self, url, *, params=None, headers=None, etag="", last_modified="", max_bytes=None):
        if self.respect_robots:
            allowed, reason = robots_allows(url, self.user_agent)
            if not allowed:
                raise BlockedBySource(f"Refused by robots policy: {reason}")
        conditional = {}
        if etag:
            conditional["If-None-Match"] = etag
        if last_modified:
            conditional["If-Modified-Since"] = last_modified
        limit = max_bytes or self.max_bytes
        try:
            response = self.session.get(
                url, params=params, headers=self._headers({**(headers or {}), **conditional}),
                timeout=self.timeout, stream=True,
            )
        except requests.RequestException as exc:
            raise FetchError(f"Request failed: {exc}") from exc

        if response.status_code == 304:
            return FetchResponse(status=304, url=response.url, not_modified=True,
                                 headers=dict(response.headers))
        if response.status_code in BLOCKING_STATUSES:
            raise BlockedBySource(
                f"HTTP {response.status_code}: the source refused access and the connector will not bypass it.")
        if response.status_code >= 400:
            raise FetchError(f"HTTP {response.status_code} for {url}")

        content = b""
        for chunk in response.iter_content(65536):
            content += chunk
            if len(content) > limit:
                raise FetchError(f"Response larger than the {limit // (1024 * 1024)} MB limit.")
        return FetchResponse(status=response.status_code, url=response.url, content=content,
                             headers=dict(response.headers))
