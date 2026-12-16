from django.apps import AppConfig


class ConnectorsConfig(AppConfig):
    name = "apps.connectors"
    verbose_name = "Universal Data Connector"

    def ready(self):
        # Importing the package registers every connector type in the registry.
        from .services import connectors  # noqa: F401
