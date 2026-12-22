"""Which address StorageService uses: files are read and written over the
internal one when it is set; links the browser opens never are."""

import pytest

from app.core.config import settings
from app.services.storage_service import StorageService, _client

PUBLIC = "https://files.example.org"


@pytest.mark.parametrize(
    ("internal", "used"),
    [("http://aksara-storage:8333", "http://aksara-storage:8333"), ("", PUBLIC)],
)
def test_browser_links_keep_the_public_address(monkeypatch, internal, used):
    _client.cache_clear()
    monkeypatch.setattr(settings, "storage_use_ssl", True)
    monkeypatch.setattr(settings, "storage_endpoint", PUBLIC)
    monkeypatch.setattr(settings, "storage_internal_endpoint", internal)
    storage = StorageService()
    assert storage.client.meta.endpoint_url == used
    assert storage.get_presigned_url("a/b.pdf").startswith(f"{PUBLIC}/")
