"""REST / JSON / open-data connectors.

One class handles several configured API shapes:

* ``rest_api`` / ``json`` / ``xml`` — a generic JSON API described entirely by
  ``config`` (``items_path``, ``id_fields``, field paths, optional pagination).
* ``open_data`` — the same, plus named parsers for public open-data repositories:
  ``worldbank``, ``imf_datamapper`` and ``un_sdg``.

No endpoint is hardcoded into behaviour except the three open-data parsers,
whose response shapes were verified against the live services.
"""
import json
import xml.etree.ElementTree as ET

from ..base import BaseConnector, ConnectorItem, FetchResult, parse_date, register
from ...models import ConnectorType


def _as_list(node):
    if node is None:
        return []
    if isinstance(node, list):
        return node
    return [node]


def _worldbank_items(payload, config):
    country_default = config.get("country_code", "PNG")
    rows = []
    if isinstance(payload, list) and len(payload) >= 2:
        rows = payload[1] or []
    items = []
    for row in rows:
        value = row.get("value")
        if value is None:
            continue
        indicator = row.get("indicator") or {}
        country = row.get("country") or {}
        code = indicator.get("id") or config.get("indicator_code", "")
        period = str(row.get("date", ""))
        cc = row.get("countryiso3code") or country.get("id") or country_default
        items.append(ConnectorItem(
            external_id=f"{code}|{cc}|{period}",
            title=f"{indicator.get('value', code)} — {cc} {period}",
            source_url=f"https://data.worldbank.org/indicator/{code}?locations={cc}",
            payload={
                "kind": "indicator", "provider": "World Bank",
                "indicator_code": code, "indicator_name": indicator.get("value", code),
                "country_code": cc, "country_name": country.get("value", ""),
                "period": period, "value": value, "unit": row.get("unit", ""),
            },
            raw=row,
        ))
    return items


def _imf_items(payload, config):
    indicator = config.get("indicator", "")
    cc = config.get("country_code", "PNG")
    name = config.get("indicator_name", indicator)
    unit = config.get("unit", "")
    series = ((payload or {}).get("values") or {}).get(indicator, {})
    values = series.get(cc) or series.get(cc.upper()) or {}
    items = []
    for period, value in sorted(values.items()):
        if value is None:
            continue
        items.append(ConnectorItem(
            external_id=f"{indicator}|{cc}|{period}",
            title=f"{name} — {cc} {period}",
            source_url=f"https://www.imf.org/external/datamapper/{indicator}@{cc}",
            payload={
                "kind": "indicator", "provider": "IMF",
                "indicator_code": indicator, "indicator_name": name,
                "country_code": cc, "period": str(period), "value": value, "unit": unit,
            },
        ))
    return items


def _un_sdg_items(payload, config):
    indicator = config.get("indicator", "")
    rows = (payload or {}).get("data", []) or []
    items = []
    seen = {}
    for row in rows:
        series = row.get("series") or row.get("indicator") or ""
        period = str(row.get("timePeriodStart") or row.get("year") or "")
        key = f"{indicator}|{series}|{period}"
        seen[key] = seen.get(key, 0) + 1
        suffix = "" if seen[key] == 1 else f"#{seen[key]}"
        value = row.get("value")
        if value in (None, ""):
            continue
        items.append(ConnectorItem(
            external_id=f"{key}{suffix}",
            title=f"{row.get('seriesDescription') or indicator} — PNG {period}",
            source_url="https://unstats.un.org/sdgs/dataportal",
            payload={
                "kind": "indicator", "provider": "UN SDG",
                "indicator_code": indicator,
                "indicator_name": row.get("seriesDescription") or indicator,
                "country_code": row.get("geoAreaCode", "598"),
                "country_name": row.get("geoAreaName", "Papua New Guinea"),
                "period": period, "value": value,
                "unit": (row.get("attributes") or {}).get("Units", ""),
            },
            raw=row,
        ))
    return items


def _generic_items(payload, config):
    items_path = config.get("items_path", "")
    node = payload
    if items_path:
        node = node
        for part in str(items_path).split("."):
            if isinstance(node, list):
                node = node[int(part)]
            else:
                node = (node or {}).get(part)
    id_fields = config.get("id_fields") or []
    out = []
    for index, row in enumerate(_as_list(node)):
        if not isinstance(row, dict):
            row = {"value": row}

        def read(path):
            value = row
            for part in str(path).split("."):
                if isinstance(value, dict):
                    value = value.get(part)
                else:
                    return None
            return value

        external_id = "|".join(str(read(f)) for f in id_fields) or str(read(config.get("id_path", "")) or index)
        payload_row = dict(config.get("static") or {})
        payload_row.update(row)
        out.append(ConnectorItem(
            external_id=external_id,
            title=str(read(config.get("title_path", "title")) or "")[:400],
            source_url=str(read(config.get("url_path", "url")) or "")[:1000],
            published_date=parse_date(read(config.get("date_path", "date"))),
            payload=payload_row,
            raw=row,
        ))
    return out


PARSERS = {
    "worldbank": _worldbank_items,
    "imf_datamapper": _imf_items,
    "un_sdg": _un_sdg_items,
    "generic": _generic_items,
}


@register
class WebApiConnector(BaseConnector):
    connector_type = ConnectorType.REST_API
    label = "REST / JSON API"

    def fetch(self, cursor):
        parser_name = self.config.get("parser", "generic")
        parse = PARSERS.get(parser_name)
        if parse is None:
            raise ValueError(f"Unknown parser '{parser_name}'.")
        items = []
        url = self.url
        total_bytes = 0
        pagination = self.config.get("pagination") or {}
        page = int(pagination.get("start", 1))
        max_pages = int(pagination.get("max_pages", 1))
        params = dict(self.params)
        if "params_extra" in self.config:
            params.update(self.config["params_extra"] or {})
        etag = cursor.get("etag", "")
        last_modified = cursor.get("last_modified", "")
        for _ in range(max(max_pages, 1)):
            if pagination:
                params[pagination.get("param", "page")] = page
            response = self.client.fetch(url, params=params, etag=etag, last_modified=last_modified)
            if response.not_modified:
                return FetchResult(items=[], cursor=cursor, not_modified=True)
            total_bytes += len(response.content)
            etag = response.headers.get("ETag", "")
            last_modified = response.headers.get("Last-Modified", "")
            try:
                payload = json.loads(response.text)
            except json.JSONDecodeError as exc:
                # Some endpoints return XML; fall back to a generic element walk.
                payload = _xml_to_dict(response.content)
                if payload is None:
                    raise ValueError(f"Response was not valid JSON: {exc}")
            items.extend(parse(payload, self.config))
            if not pagination:
                break
            total_pages = 1
            path = pagination.get("total_pages_path")
            if path:
                node = payload
                for part in str(path).split("."):
                    node = node[int(part)] if isinstance(node, list) else (node or {}).get(part)
                try:
                    total_pages = int(node)
                except (TypeError, ValueError):
                    total_pages = 1
            page += 1
            if page > total_pages or page > max_pages:
                break
            if len(items) >= self.max_records:
                break
        return FetchResult(
            items=items[: self.max_records],
            cursor={"etag": etag, "last_modified": last_modified},
            bytes_fetched=total_bytes,
        )


class _XmlConnector(WebApiConnector):
    """Registered under ``xml``; the JSON parse path already falls back to XML."""

    connector_type = ConnectorType.XML


def _xml_to_dict(content):
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return None

    def walk(node):
        children = list(node)
        if not children:
            return (node.text or "").strip()
        return {child.tag.split("}")[-1]: walk(child) for child in children}

    return walk(root)


# Register the open-data and plain JSON types against the same implementation.
register(type("OpenDataConnector", (WebApiConnector,), {"connector_type": ConnectorType.OPEN_DATA,
                                                         "label": "Open-data repository"}))
register(type("JsonConnector", (WebApiConnector,), {"connector_type": ConnectorType.JSON,
                                                     "label": "JSON document"}))
register(_XmlConnector)
