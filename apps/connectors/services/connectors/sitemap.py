"""Sitemap, website and public-PDF connectors.

These produce *document link* items (``kind="document"``). The sync engine only
records the metadata; the document bytes are downloaded and stored as a private
:class:`apps.core.models.Document` during the mapping step, so a listing that
merely references a file never stores that file twice.
"""
import re
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

from ..base import BaseConnector, ConnectorItem, FetchResult, register
from ...models import ConnectorType

_A_TAG_RE = re.compile(r"<a\b[^>]*href=[\"']([^\"']+)[\"']", re.IGNORECASE)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _local(tag):
    return tag.split("}")[-1]


def _matches(url, config):
    contains = config.get("url_contains") or []
    if contains and not any(token in url for token in contains):
        return False
    pattern = config.get("url_regex")
    if pattern and not re.search(pattern, url):
        return False
    extensions = config.get("extensions") or []
    if extensions:
        path = urlparse(url).path.lower()
        if not any(path.endswith(f".{ext.lstrip('.')}") for ext in extensions):
            return False
    return True


def _title_for(url):
    name = urlparse(url).path.rsplit("/", 1)[-1] or urlparse(url).netloc
    return name.replace("_", " ").replace("-", " ").strip()[:400]


class _DocumentLinkConnector(BaseConnector):
    """Shared logic for links extracted from a sitemap or an HTML page."""

    def fetch(self, cursor):
        response = self.client.fetch(self.url, params=self.params)
        content = response.content
        content_type = response.content_type
        if "xml" in content_type or content.lstrip().startswith(b"<?xml") or b"<urlset" in content[:400] \
                or b"<sitemapindex" in content[:400]:
            urls = self._from_sitemap(content)
        else:
            urls = self._from_html(response.text, response.url)
        items = []
        seen = set()
        for url in urls:
            if url in seen or not _matches(url, self.config):
                continue
            seen.add(url)
            items.append(self._document_item(url))
            if len(items) >= self.max_records:
                break
        return FetchResult(items=items, cursor={"last_url": items[-1].source_url if items else ""},
                           bytes_fetched=len(content))

    def _document_item(self, url):
        return ConnectorItem(
            external_id=url[:300],
            title=_title_for(url),
            source_url=url[:1000],
            payload={"kind": "document", "url": url, "title": _title_for(url),
                     "publication": self.config.get("publication", "")},
        )

    def _from_sitemap(self, content):
        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            return []
        urls = []
        index_children = []
        for el in root.iter():
            name = _local(el.tag)
            if name == "sitemap":
                for child in el:
                    if _local(child.tag) == "loc" and child.text:
                        index_children.append(child.text.strip())
            elif name == "loc" and el.text:
                urls.append(el.text.strip())
        if index_children and not urls:
            max_children = int(self.config.get("max_children", 10))
            for child_url in index_children[:max_children]:
                try:
                    child = self.client.fetch(child_url)
                    urls.extend(self._urls_from_urlset(child.content))
                except Exception:  # one broken child sitemap must not fail the run
                    continue
        return urls

    @staticmethod
    def _urls_from_urlset(content):
        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            return []
        return [el.text.strip() for el in root.iter() if _local(el.tag) == "loc" and el.text]

    def _from_html(self, html, base_url):
        links = [urljoin(base_url, href) for href in _A_TAG_RE.findall(html)]
        return [link for link in links if link.startswith("http")]


@register
class SitemapConnector(_DocumentLinkConnector):
    connector_type = ConnectorType.SITEMAP
    label = "Sitemap / publication index"


@register
class WebsiteConnector(_DocumentLinkConnector):
    connector_type = ConnectorType.WEBSITE
    label = "Public website extraction"


@register
class PdfConnector(_DocumentLinkConnector):
    connector_type = ConnectorType.PDF
    label = "Public PDF publication"
