"""Seed registry of verified public sources and their connectors.

Every endpoint in this file was **tested against the live service** before being
added; none is invented. Where a source turned out to block automated access,
it is kept in the registry with the observed result recorded in
``robots_policy`` and its connector ``is_active=False``, so the platform shows
the reason rather than hiding it.

Apply with:  ``python manage.py seed_connectors`` (idempotent).
"""
from apps.core.models import SourceCategory

from .models import ConnectorType, ScheduleFrequency

OD = SourceCategory.OPEN_DATA.value
STATS = SourceCategory.STATISTICS.value
TREASURY = SourceCategory.TREASURY.value
PARL = SourceCategory.PARLIAMENT.value
MEDIA = SourceCategory.MEDIA.value
ELEC = SourceCategory.ELECTORAL.value

WORLD_BANK = "https://api.worldbank.org/v2/country/PNG/indicator/{code}"
IMF = "https://www.imf.org/external/datamapper/api/v1/{indicator}/PNG"
UN_SDG = "https://unstats.un.org/sdgapi/v1/sdg/Indicator/Data"

# World Bank indicator codes (documented, verified live on 2026-12-16).
_WB_INDICATORS = [
    ("NY.GDP.MKTP.CD", "GDP (current US$)"),
    ("NY.GDP.MKTP.KD.ZG", "GDP growth (annual %)"),
    ("SP.POP.TOTL", "Population, total"),
    ("FP.CPI.TOTL.ZG", "Inflation, consumer prices (annual %)"),
]


def _wb_connector(code, name):
    return {
        "name": f"World Bank — {name}",
        "connector_type": ConnectorType.OPEN_DATA.value,
        "schedule_frequency": ScheduleFrequency.WEEKLY.value,
        "config": {
            "url": WORLD_BANK.format(code=code),
            "parser": "worldbank",
            "country_code": "PNG",
            "indicator_code": code,
            "params": {"format": "json", "per_page": 200},
            "publication": "World Bank",
        },
    }


SOURCES = [
    {
        "name": "World Bank Open Data",
        "url": "https://data.worldbank.org/country/papua-new-guinea",
        "category": OD,
        "collection_frequency": "weekly",
        "robots_policy": (
            "World Bank Open Data REST API (api.worldbank.org). Public and documented; "
            "programmatic access permitted with attribution to the World Bank. Verified 200."
        ),
        "connectors": [_wb_connector(code, name) for code, name in _WB_INDICATORS],
    },
    {
        "name": "IMF public datasets",
        "url": "https://www.imf.org/external/datamapper/",
        "category": OD,
        "collection_frequency": "weekly",
        "robots_policy": (
            "IMF DataMapper public API (imf.org/external/datamapper/api). Free public access; "
            "attribution to the IMF required. Verified 200."
        ),
        "connectors": [
            {
                "name": "IMF — Real GDP growth (annual percent change)",
                "connector_type": ConnectorType.OPEN_DATA.value,
                "schedule_frequency": ScheduleFrequency.WEEKLY.value,
                "config": {
                    "url": IMF.format(indicator="NGDP_RPCH"),
                    "parser": "imf_datamapper",
                    "indicator": "NGDP_RPCH",
                    "indicator_name": "Real GDP growth (annual percent change)",
                    "country_code": "PNG",
                    "unit": "Percent",
                },
            },
            {
                "name": "IMF — Inflation, average consumer prices",
                "connector_type": ConnectorType.OPEN_DATA.value,
                "schedule_frequency": ScheduleFrequency.WEEKLY.value,
                "config": {
                    "url": IMF.format(indicator="PCPIPCH"),
                    "parser": "imf_datamapper",
                    "indicator": "PCPIPCH",
                    "indicator_name": "Inflation, average consumer prices (annual percent change)",
                    "country_code": "PNG",
                    "unit": "Percent",
                },
            },
        ],
    },
    {
        "name": "UN SDG Data Portal",
        "url": "https://unstats.un.org/sdgs/dataportal",
        "category": OD,
        "collection_frequency": "monthly",
        "robots_policy": (
            "UN Statistics Division SDG API (unstats.un.org/sdgapi). Public open data; "
            "attribution to the UN required. Verified 200."
        ),
        "connectors": [
            {
                "name": "UN SDG 8.1.1 — Real GDP per capita growth",
                "connector_type": ConnectorType.OPEN_DATA.value,
                "schedule_frequency": ScheduleFrequency.MONTHLY.value,
                "config": {
                    "url": UN_SDG,
                    "parser": "un_sdg",
                    "indicator": "8.1.1",
                    "params": {"indicator": "8.1.1", "areaCode": "598", "pageSize": 200},
                },
            },
        ],
    },
    {
        "name": "RNZ Pacific",
        "url": "https://www.rnz.co.nz/international/pacific-news",
        "category": MEDIA,
        "collection_frequency": "hourly",
        "robots_policy": (
            "RNZ publishes RSS feeds for syndication. robots.txt sets Crawl-delay and disallows "
            "declared AI training bots; the connector reads only the RSS feed and honours robots.txt. "
            "Feed verified 200 (application/xml)."
        ),
        "connectors": [
            {
                "name": "RNZ Pacific — news feed",
                "connector_type": ConnectorType.RSS_ATOM.value,
                "schedule_frequency": ScheduleFrequency.HOURLY.value,
                "config": {"url": "https://www.rnz.co.nz/rss/pacific.xml", "publication": "RNZ Pacific"},
            },
            {
                "name": "RNZ International — news feed",
                "connector_type": ConnectorType.RSS_ATOM.value,
                "schedule_frequency": ScheduleFrequency.HOURLY.value,
                "config": {"url": "https://www.rnz.co.nz/rss/international.xml", "publication": "RNZ International"},
            },
        ],
    },
    {
        "name": "Post-Courier (PNG)",
        "url": "https://www.postcourier.com.pg/",
        "category": MEDIA,
        "collection_frequency": "hourly",
        "robots_policy": (
            "Post-Courier publishes a WordPress RSS feed at /feed/ and declares sitemaps. "
            "Only headlines, links and short summaries are stored; article text is never copied. "
            "Feed verified 200 (application/rss+xml)."
        ),
        "connectors": [
            {
                "name": "Post-Courier — news feed",
                "connector_type": ConnectorType.RSS_ATOM.value,
                "schedule_frequency": ScheduleFrequency.HOURLY.value,
                "config": {"url": "https://www.postcourier.com.pg/feed/", "publication": "Post-Courier"},
            },
        ],
    },
    {
        "name": "PNG National Statistical Office",
        "url": "https://www.nso.gov.pg/",
        "category": STATS,
        "collection_frequency": "weekly",
        "robots_policy": (
            "NSO publishes a WordPress sitemap and RSS feed; robots.txt allows general crawling "
            "(/wp-admin/ disallowed). Publication index verified 200."
        ),
        "connectors": [
            {
                "name": "NSO — statistical publications",
                "connector_type": ConnectorType.SITEMAP.value,
                "schedule_frequency": ScheduleFrequency.WEEKLY.value,
                "max_records_per_run": 25,
                "config": {
                    "url": "https://www.nso.gov.pg/wp-sitemap-posts-wpfd_file-1.xml",
                    "publication": "PNG National Statistical Office",
                },
            },
        ],
    },
    {
        "name": "PNG Parliament",
        "url": "https://parliament.gov.pg/",
        "category": PARL,
        "collection_frequency": "weekly",
        "robots_policy": (
            "Parliament publishes a WordPress sitemap. robots.txt allows general crawling. "
            "Press-release index verified 200."
        ),
        "connectors": [
            {
                "name": "Parliament — press releases",
                "connector_type": ConnectorType.SITEMAP.value,
                "schedule_frequency": ScheduleFrequency.WEEKLY.value,
                "max_records_per_run": 25,
                "config": {
                    "url": "https://parliament.gov.pg/wp-sitemap-posts-post-1.xml",
                    "publication": "PNG Parliament",
                },
            },
        ],
    },
    {
        "name": "PNG Treasury",
        "url": "https://www.treasury.gov.pg/",
        "category": TREASURY,
        "collection_frequency": "weekly",
        "robots_policy": (
            "Treasury publishes a Yoast sitemap index; robots.txt allows /wp-content/uploads/ and "
            "disallows /wp-admin/. Page index verified 200."
        ),
        "connectors": [
            {
                "name": "Treasury — department pages",
                "connector_type": ConnectorType.SITEMAP.value,
                "schedule_frequency": ScheduleFrequency.WEEKLY.value,
                "max_records_per_run": 20,
                "config": {
                    "url": "https://www.treasury.gov.pg/page-sitemap.xml",
                    "publication": "PNG Treasury",
                },
            },
        ],
    },
    # ---- Sources found to block automated access; kept and recorded honestly ----
    {
        "name": "PNG Electoral Commission",
        "url": "https://pngec.gov.pg/",
        "category": ELEC,
        "collection_frequency": "manual",
        "robots_policy": (
            "UNAVAILABLE: the host pngec.gov.pg did not resolve / could not be reached from the "
            "collection environment (connection failed). No connector is active; revisit if the "
            "site becomes reachable."
        ),
        "connectors": [
            {
                "name": "PNGEC — website (unreachable)",
                "connector_type": ConnectorType.WEBSITE.value,
                "is_active": False,
                "config": {"url": "https://pngec.gov.pg/", "publication": "PNG Electoral Commission"},
            },
        ],
    },
    {
        "name": "Asian Development Bank",
        "url": "https://www.adb.org/",
        "category": OD,
        "collection_frequency": "manual",
        "robots_policy": (
            "BLOCKED: adb.org and data.adb.org returned HTTP 403 to automated requests. "
            "The connector is inactive and will not attempt to bypass the block. Use official "
            "ADB data downloads manually if required."
        ),
        "connectors": [
            {
                "name": "ADB — open data (blocked)",
                "connector_type": ConnectorType.OPEN_DATA.value,
                "is_active": False,
                "config": {"url": "https://data.adb.org/", "parser": "generic"},
            },
        ],
    },
    {
        "name": "The National (PNG)",
        "url": "https://www.thenational.com.pg/",
        "category": MEDIA,
        "collection_frequency": "manual",
        "robots_policy": (
            "BLOCKED: the feed at /feed/ returned HTTP 403 to automated requests. The connector is "
            "inactive; no attempt is made to circumvent the block."
        ),
        "connectors": [
            {
                "name": "The National — news feed (blocked)",
                "connector_type": ConnectorType.RSS_ATOM.value,
                "is_active": False,
                "config": {"url": "https://www.thenational.com.pg/feed/", "publication": "The National"},
            },
        ],
    },
]
