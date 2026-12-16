"""Connector implementations.

Importing this package (done in ``apps.connectors.apps.ConnectorsConfig.ready``)
registers every built-in connector type so ``get_connector`` can build one from a
``Connector`` row's ``connector_type``.
"""
from . import rss, sitemap, tabular, webapi  # noqa: F401  (import side effect: registration)

__all__ = ["rss", "sitemap", "tabular", "webapi"]
