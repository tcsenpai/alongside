import pytest


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    # API tests must never reach TMDB because the developer shell happens to hold a key
    for k in ("TMDB_API_KEY", "CC_WEB_DIST", "CC_TRUST_PROXY"):
        monkeypatch.delenv(k, raising=False)
