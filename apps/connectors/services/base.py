"""Connector base classes and the registry.

A connector turns a :class:`apps.connectors.models.Connector` row into a list of
:class:`ConnectorItem` objects. Everything downstream — hashing, change
detection, extraction and mapping — is source-type agnostic, so a new source is
usually just a configuration row, not new code.
"""
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime

from .http import HttpClient


@dataclass
class ConnectorItem:
    """One normalised item from a source."""

    external_id: str = ""
    payload: dict = field(default_factory=dict)
    source_url: str = ""
    published_date: object = None  # datetime.date | None
    title: str = ""
    raw: object = None

    def content_hash(self):
        """Stable SHA-256 over the normalised payload (falls back to a produced id)."""
        body = self.payload if self.payload not in (None, {}, []) else {"id": self.external_id, "url": self.source_url}
        canonical = json.dumps(body, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class FetchResult:
    items: list = field(default_factory=list)
    cursor: dict = field(default_factory=dict)
    bytes_fetched: int = 0
    not_modified: bool = False


def parse_date(value):
    """Best-effort parse of a published date into a ``datetime.date``."""
    if not value:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S",
                "%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S GMT", "%d %b %Y", "%Y/%m/%d", "%Y-%m"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


class BaseConnector:
    """Subclasses implement :meth:`fetch`. Configuration comes from ``self.config``."""

    connector_type = ""
    label = "Connector"

    def __init__(self, connector, *, client=None, max_records=None):
        self.connector = connector
        self.config = connector.config or {}
        self.max_records = max_records or connector.max_records_per_run
        self.client = client or HttpClient(
            respect_robots=connector.respect_robots,
            auth_env_var=connector.auth_env_var,
        )

    # -- helpers -----------------------------------------------------------
    @property
    def url(self):
        return self.config.get("url", "")

    @property
    def params(self):
        return self.config.get("params") or {}

    def fetch(self, cursor):  # pragma: no cover - abstract
        raise NotImplementedError

    def dig(self, data, path, default=None):
        """Read a dotted path (``a.b.0.c``) out of nested data."""
        if not path:
            return data
        node = data
        for part in str(path).split("."):
            if isinstance(node, list):
                try:
                    node = node[int(part)]
                except (ValueError, IndexError):
                    return default
            elif isinstance(node, dict):
                node = node.get(part, default)
            else:
                return default
        return node


_REGISTRY = {}


def register(cls):
    """Class decorator: make a connector type available by name."""
    _REGISTRY[cls.connector_type] = cls
    return cls


def get_connector(connector, **kwargs):
    cls = _REGISTRY.get(connector.connector_type)
    if cls is None:
        raise NotImplementedError(f"No connector registered for type '{connector.connector_type}'.")
    return cls(connector, **kwargs)


def registered_types():
    return dict(_REGISTRY)
