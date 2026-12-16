"""RSS and Atom feed connector.

Produces one item per feed entry. Only a short, plain-text summary is kept —
full article text is never stored, matching the platform's media rules.
"""
import re
import xml.etree.ElementTree as ET

from ..base import BaseConnector, ConnectorItem, FetchResult, parse_date, register
from ...models import ConnectorType

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(text):
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", text or "")).strip()


def _local(tag):
    return tag.split("}")[-1]


@register
class RssConnector(BaseConnector):
    connector_type = ConnectorType.RSS_ATOM
    label = "RSS / Atom feed"

    def fetch(self, cursor):
        etag = cursor.get("etag", "")
        last_modified = cursor.get("last_modified", "")
        response = self.client.fetch(self.url, params=self.params, etag=etag, last_modified=last_modified)
        if response.not_modified:
            return FetchResult(items=[], cursor=cursor, not_modified=True)
        items = self.parse(response.content)
        cursor_out = {
            "etag": response.headers.get("ETag", ""),
            "last_modified": response.headers.get("Last-Modified", ""),
        }
        return FetchResult(items=items[: self.max_records], cursor=cursor_out, bytes_fetched=len(response.content))

    def parse(self, content):
        root = ET.fromstring(content)
        publication = self.config.get("publication") or self._feed_title(root)
        entries = [el for el in root.iter() if _local(el.tag) in ("item", "entry")]
        items = []
        for entry in entries:
            data = {}
            for child in entry:
                name = _local(child.tag)
                if name in ("title", "link", "pubDate", "published", "updated", "description", "summary",
                            "guid", "id", "content"):
                    text = (child.text or "").strip()
                    if name == "link" and not text:
                        text = child.attrib.get("href", "")
                    data.setdefault(name, text)
            url = data.get("link") or data.get("guid") or data.get("id") or ""
            summary = data.get("content") or data.get("description") or data.get("summary") or ""
            summary = strip_html(summary)
            published = parse_date(data.get("pubDate") or data.get("published") or data.get("updated"))
            external_id = data.get("guid") or data.get("id") or url
            items.append(ConnectorItem(
                external_id=external_id[:300],
                title=data.get("title", "")[:400],
                source_url=url[:1000],
                published_date=published,
                payload={
                    "kind": "media",
                    "title": data.get("title", ""),
                    "url": url,
                    "publication": publication,
                    "published_date": published.isoformat() if published else "",
                    "summary": summary,
                },
            ))
        return items

    @staticmethod
    def _feed_title(root):
        for el in root.iter():
            if _local(el.tag) == "title":
                return (el.text or "").strip()
        return ""
