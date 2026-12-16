from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivateMediaStorage(FileSystemStorage):
    """Storage for evidence files: outside MEDIA_ROOT, no public URL.

    Files are only reachable through permission-checked download views, so a
    misconfigured web server cannot expose them.
    """

    def __init__(self, **kwargs):
        kwargs.setdefault("location", settings.PRIVATE_MEDIA_ROOT)
        kwargs.setdefault("base_url", None)
        super().__init__(**kwargs)

    def url(self, name):
        raise ValueError("Private documents have no public URL; use the download view.")
