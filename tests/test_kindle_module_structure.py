import re
from pathlib import Path

from api.routes import kindle


def test_kindle_router_keeps_core_endpoint_paths():
    paths = {route.path for route in kindle.router.routes}

    assert "/api/kindle/search" in paths
    assert "/api/kindle/categories" in paths
    assert "/api/kindle/book/{asin}/summary" in paths
    assert "/api/kindle/book/{asin}/full" in paths
    assert "/api/discoveries/google-trends/track" in paths
    assert "/api/discoveries/youtube/track" not in paths


def test_kindle_scan_defaults_share_same_bestseller_limit():
    import scripts.scan_kindle_categories as scan_script
    import sources.kindle as kindle_source

    assert kindle_source.BESTSELLER_LIMIT == scan_script.DEFAULT_TOP_N


def test_kindle_scan_justfile_uses_shared_default():
    text = Path("justfile").read_text()
    match = re.search(r'kindle-scan category_id="" top_n="([^"]+)"', text)

    assert match
    assert "KINDLE_DEFAULT" in match.group(1)


def test_kindle_justfile_default_uses_supported_env_syntax():
    text = Path("justfile").read_text()

    assert 'KINDLE_DEFAULT := env("KINDLE_BESTSELLER_LIMIT", "100")' in text


def test_bootstrap_demo_keeps_legacy_default():
    text = Path("justfile").read_text()
    match = re.search(r'bootstrap-demo top_n="([^"]+)"', text)

    assert match
    assert match.group(1) == "50"


def test_settings_define_kindle_limit_once():
    text = Path("config/settings.py").read_text()

    assert len(re.findall(r"^KINDLE_BESTSELLER_LIMIT =", text, re.MULTILINE)) == 1


def test_run_kindle_discovery_phase_uses_shared_scan_helper(monkeypatch):
    from jobs import daily_discovery

    captured = {}

    def fake_scan(categories, *, top_n, **kwargs):
        captured["categories"] = categories
        captured["top_n"] = top_n
        return {"categories_scanned": 3, "rows_written": 300}

    monkeypatch.setattr(daily_discovery, "run_shared_kindle_scan", fake_scan)
    monkeypatch.setattr(daily_discovery, "get_tracked_categories", lambda: [])

    result = daily_discovery.run_kindle_discovery_phase()

    assert result["categories_scanned"] == 3
    assert result["rows_written"] == 300
    assert captured["categories"] == []
    from config import settings

    assert captured["top_n"] == settings.KINDLE_BESTSELLER_LIMIT


def test_run_kindle_discovery_phase_does_not_store_empty_discoveries(monkeypatch):
    from jobs import daily_discovery

    monkeypatch.setattr(
        daily_discovery,
        "run_shared_kindle_scan",
        lambda *args, **kwargs: {"categories_scanned": 1, "rows_written": 10},
    )
    monkeypatch.setattr(daily_discovery, "get_tracked_categories", lambda: [])

    def fail_store(_discoveries):
        raise AssertionError("store_discoveries should not be called for Kindle scans")

    monkeypatch.setattr(daily_discovery, "store_discoveries", fail_store)

    result = daily_discovery.run_kindle_discovery_phase()

    assert result["categories_scanned"] == 1
    assert result["rows_written"] == 10


def test_run_shared_kindle_scan_empty():
    from scripts.scan_kindle_categories import run_shared_kindle_scan

    summary = run_shared_kindle_scan([])
    assert summary["categories_requested"] == 0
    assert summary["rows_written"] == 0
