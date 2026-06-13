import re
from datetime import date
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


def test_bootstrap_kindle_keeps_seed_default():
    text = Path("justfile").read_text()
    match = re.search(r'bootstrap-kindle top_n="([^"]+)"', text)

    assert match
    assert match.group(1) == "50"


def test_settings_define_kindle_limit_once():
    text = Path("config/settings.py").read_text()

    assert len(re.findall(r"^KINDLE_BESTSELLER_LIMIT =", text, re.MULTILINE)) == 1


def test_run_kindle_discovery_phase_uses_shared_scan_helper(monkeypatch):
    from jobs import daily_discovery

    captured = {}

    def fake_scan(categories, *, top_n, strict_today_only=False, **kwargs):
        captured["categories"] = categories
        captured["top_n"] = top_n
        captured["strict_today_only"] = strict_today_only
        return {"categories_scanned": 3, "rows_written": 300}

    monkeypatch.setattr(daily_discovery, "run_shared_kindle_scan", fake_scan)
    monkeypatch.setattr(daily_discovery, "get_tracked_categories", lambda: [])

    result = daily_discovery.run_kindle_discovery_phase()

    assert result["categories_scanned"] == 3
    assert result["rows_written"] == 300
    assert captured["categories"] == []
    from config import settings

    assert captured["top_n"] == settings.KINDLE_BESTSELLER_LIMIT
    assert captured["strict_today_only"] is False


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
    assert "unique_asins" not in summary


def test_store_bsr_history_strict_today_only_writes_only_today(monkeypatch):
    import scripts.scan_kindle_categories as scan_script

    today = date(2026, 3, 31)
    yesterday = date(2026, 3, 30)
    recorded = {}

    monkeypatch.setattr(
        scan_script,
        "date",
        type("FakeDate", (), {"today": staticmethod(lambda: today)}),
    )
    monkeypatch.setattr(
        scan_script,
        "parse_interleaved",
        lambda values: [(yesterday, 100), (today, 90)],
    )
    monkeypatch.setattr(scan_script, "aggregate_daily", lambda pairs: dict(pairs))
    monkeypatch.setattr(scan_script, "_resolve_category_names", lambda _ids: {})

    def fake_execute_batch(sql, params):
        recorded["params"] = list(params)
        return len(params)

    monkeypatch.setattr(
        scan_script,
        "execute_batch",
        fake_execute_batch,
    )

    product = {"csv": [None] * (scan_script.CSV_SALES_RANK + 1), "salesRanks": {}}
    product["csv"][scan_script.CSV_SALES_RANK] = [1]
    product["csv"][scan_script.CSV_AMAZON_PRICE] = [1]

    row_count = scan_script.store_bsr_history(
        product,
        book_id="BOOK-1",
        category_db_id=77,
        today_only=True,
        strict_today_only=True,
    )

    assert row_count == 1
    assert recorded["params"] == [("BOOK-1", 77, 0, 90, 0.9, today)]


def test_run_shared_kindle_scan_reports_book_progress_within_category(monkeypatch):
    import scripts.scan_kindle_categories as scan_script

    progress_payloads = []

    monkeypatch.setattr(
        scan_script,
        "execute_query",
        lambda *args, **kwargs: [{"cnt": 0}],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_best_sellers",
        lambda node_id: ["ASIN-1", "ASIN-2"],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_products_batch",
        lambda asins: [
            {"asin": asin, "title": asin, "author": "A", "csv": []} for asin in asins
        ],
    )
    monkeypatch.setattr(
        scan_script,
        "upsert_book",
        lambda product, price: product["asin"],
    )
    monkeypatch.setattr(scan_script, "insert_ranking", lambda *args, **kwargs: None)
    monkeypatch.setattr(scan_script, "store_bsr_history", lambda *args, **kwargs: 0)
    monkeypatch.setattr(scan_script.time, "sleep", lambda *_args: None)

    summary = scan_script.run_shared_kindle_scan(
        [{"id": 1, "amazon_node_id": "node-1", "category_name": "Cat One"}],
        top_n=2,
        progress_sender=lambda **payload: progress_payloads.append(payload),
    )

    assert summary["status"] == "ok"
    assert any(
        payload.get("progress_current") == 1
        and payload.get("progress_total") == 2
        and "Cat One" in str(payload.get("message"))
        for payload in progress_payloads
    )


def test_run_shared_kindle_scan_tolerates_none_author(monkeypatch):
    import scripts.scan_kindle_categories as scan_script

    monkeypatch.setattr(
        scan_script,
        "execute_query",
        lambda *args, **kwargs: [{"cnt": 0}],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_best_sellers",
        lambda node_id: ["ASIN-1"],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_products_batch",
        lambda asins: [
            {"asin": asin, "title": "Book One", "author": None, "csv": []}
            for asin in asins
        ],
    )
    monkeypatch.setattr(
        scan_script,
        "upsert_book",
        lambda product, price: product["asin"],
    )
    monkeypatch.setattr(scan_script, "insert_ranking", lambda *args, **kwargs: None)
    monkeypatch.setattr(scan_script, "store_bsr_history", lambda *args, **kwargs: 0)
    monkeypatch.setattr(scan_script.time, "sleep", lambda *_args: None)

    summary = scan_script.run_shared_kindle_scan(
        [{"id": 1, "amazon_node_id": "node-1", "category_name": "Cat One"}],
        top_n=1,
        progress_sender=None,
    )

    assert summary["status"] == "ok"
    assert summary["rows_written"] == 1


def test_run_shared_kindle_scan_refreshes_display_categories_for_touched_books(
    monkeypatch,
):
    import scripts.scan_kindle_categories as scan_script

    refreshed: list[set[int]] = []

    monkeypatch.setattr(
        scan_script,
        "execute_query",
        lambda *args, **kwargs: [{"cnt": 0}],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_best_sellers",
        lambda node_id: ["ASIN-1", "ASIN-2"],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_products_batch",
        lambda asins: [
            {"asin": asin, "title": asin, "author": "A", "csv": []} for asin in asins
        ],
    )
    monkeypatch.setattr(
        scan_script,
        "upsert_book",
        lambda product, price: 101 if product["asin"] == "ASIN-1" else 202,
    )
    monkeypatch.setattr(scan_script, "insert_ranking", lambda *args, **kwargs: None)
    monkeypatch.setattr(scan_script, "store_bsr_history", lambda *args, **kwargs: 0)
    monkeypatch.setattr(scan_script.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(
        scan_script,
        "_refresh_precomputed_display_categories",
        lambda book_ids: refreshed.append(set(book_ids)),
    )

    summary = scan_script.run_shared_kindle_scan(
        [{"id": 1, "amazon_node_id": "node-1", "category_name": "Cat One"}],
        top_n=2,
        progress_sender=None,
    )

    assert summary["status"] == "ok"
    assert refreshed == [{101, 202}]


def test_run_shared_kindle_scan_keeps_progress_continuous_between_categories(
    monkeypatch,
):
    import scripts.scan_kindle_categories as scan_script

    progress_payloads = []

    monkeypatch.setattr(
        scan_script,
        "execute_query",
        lambda *args, **kwargs: [{"cnt": 0}],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_best_sellers",
        lambda node_id: ["ASIN-1", "ASIN-2"] if node_id == "node-1" else ["ASIN-3"],
    )
    monkeypatch.setattr(
        scan_script,
        "fetch_products_batch",
        lambda asins: [
            {"asin": asin, "title": asin, "author": "A", "csv": []} for asin in asins
        ],
    )
    monkeypatch.setattr(
        scan_script,
        "upsert_book",
        lambda product, price: product["asin"],
    )
    monkeypatch.setattr(scan_script, "insert_ranking", lambda *args, **kwargs: None)
    monkeypatch.setattr(scan_script, "store_bsr_history", lambda *args, **kwargs: 0)
    monkeypatch.setattr(scan_script.time, "sleep", lambda *_args: None)

    summary = scan_script.run_shared_kindle_scan(
        [
            {"id": 1, "amazon_node_id": "node-1", "category_name": "Cat One"},
            {"id": 2, "amazon_node_id": "node-2", "category_name": "Cat Two"},
        ],
        top_n=5,
        progress_sender=lambda **payload: progress_payloads.append(payload),
    )

    assert summary["status"] == "ok"
    finished_cat_one = next(
        payload
        for payload in progress_payloads
        if payload.get("message") == "Finished Cat One"
    )
    scanning_cat_two = next(
        payload
        for payload in progress_payloads
        if payload.get("message") == "Scanning Cat Two"
    )
    finished_scan = next(
        payload
        for payload in progress_payloads
        if payload.get("message") == "Keepa category scan complete"
    )

    assert {
        "progress_current": 2,
        "progress_total": 10,
        "message": "Finished Cat One",
    }.items() <= finished_cat_one.items()
    assert {
        "progress_current": 2,
        "progress_total": 10,
        "message": "Scanning Cat Two",
    }.items() <= scanning_cat_two.items()
    assert {
        "progress_current": 3,
        "progress_total": 3,
        "message": "Keepa category scan complete",
    }.items() <= finished_scan.items()


def test_quota_details_does_not_treat_arbitrary_keepa_token_messages_as_quota():
    import scripts.scan_kindle_categories as scan_script

    exc = RuntimeError("Keepa token refill parser crashed")

    assert scan_script._quota_details(exc) is None


def test_run_shared_kindle_scan_waits_and_resumes_after_short_keepa_refill(
    monkeypatch,
):
    import scripts.scan_kindle_categories as scan_script

    class DummyQuotaExceeded(Exception):
        def __init__(self, refill_in_minutes, tokens_left=0):
            super().__init__("Keepa tokens exhausted")
            self.refill_in_minutes = refill_in_minutes
            self.tokens_left = tokens_left

    categories = [
        {"id": 1, "amazon_node_id": "node-1", "category_name": "Cat One"},
        {"id": 2, "amazon_node_id": "node-2", "category_name": "Cat Two"},
    ]
    sleeps = []
    node_attempts = {"node-2": 0}
    inserted = []

    def fake_fetch_best_sellers(node_id):
        if node_id == "node-1":
            return ["ASIN-1"]
        node_attempts[node_id] += 1
        if node_attempts[node_id] == 1:
            raise DummyQuotaExceeded(refill_in_minutes=5, tokens_left=0)
        return ["ASIN-2"]

    monkeypatch.setattr(
        scan_script, "execute_query", lambda *args, **kwargs: [{"cnt": 0}]
    )
    monkeypatch.setattr(scan_script, "fetch_best_sellers", fake_fetch_best_sellers)
    monkeypatch.setattr(
        scan_script,
        "fetch_products_batch",
        lambda asins: [
            {"asin": asin, "title": asin, "author": "A", "csv": []} for asin in asins
        ],
    )
    monkeypatch.setattr(
        scan_script, "upsert_book", lambda product, price: product["asin"]
    )
    monkeypatch.setattr(
        scan_script,
        "insert_ranking",
        lambda book_id, category_id, rank_position, bsr, price, snapshot_date: (
            inserted.append((book_id, category_id, rank_position))
        ),
    )
    monkeypatch.setattr(scan_script, "store_bsr_history", lambda *args, **kwargs: 0)
    monkeypatch.setattr(
        scan_script.time, "sleep", lambda seconds: sleeps.append(seconds)
    )

    summary = scan_script.run_shared_kindle_scan(
        categories,
        top_n=10,
        progress_sender=None,
    )

    assert summary["status"] == "ok"
    assert summary["categories_scanned"] == 2
    assert summary["rows_written"] == 2
    assert len(inserted) == 2
    assert max(sleeps) >= 300


def test_run_shared_kindle_scan_persists_resume_checkpoint_for_long_refill(
    monkeypatch,
):
    import scripts.scan_kindle_categories as scan_script

    class DummyQuotaExceeded(Exception):
        def __init__(self, refill_in_minutes, tokens_left=0):
            super().__init__("Keepa tokens exhausted")
            self.refill_in_minutes = refill_in_minutes
            self.tokens_left = tokens_left

    categories = [
        {"id": 1, "amazon_node_id": "node-1", "category_name": "Cat One"},
        {"id": 2, "amazon_node_id": "node-2", "category_name": "Cat Two"},
        {"id": 3, "amazon_node_id": "node-3", "category_name": "Cat Three"},
    ]
    inserted = []
    resume_payload = {}

    def fake_fetch_best_sellers(node_id):
        if node_id == "node-1":
            return ["ASIN-1"]
        raise DummyQuotaExceeded(refill_in_minutes=90, tokens_left=0)

    monkeypatch.setattr(
        scan_script, "execute_query", lambda *args, **kwargs: [{"cnt": 0}]
    )
    monkeypatch.setattr(scan_script, "fetch_best_sellers", fake_fetch_best_sellers)
    monkeypatch.setattr(
        scan_script,
        "fetch_products_batch",
        lambda asins: [
            {"asin": asin, "title": asin, "author": "A", "csv": []} for asin in asins
        ],
    )
    monkeypatch.setattr(
        scan_script, "upsert_book", lambda product, price: product["asin"]
    )
    monkeypatch.setattr(
        scan_script,
        "insert_ranking",
        lambda book_id, category_id, rank_position, bsr, price, snapshot_date: (
            inserted.append((book_id, category_id, rank_position))
        ),
    )
    monkeypatch.setattr(scan_script, "store_bsr_history", lambda *args, **kwargs: 0)
    monkeypatch.setattr(
        scan_script,
        "record_kindle_keepa_resume_state",
        lambda **payload: resume_payload.update(payload),
        raising=False,
    )
    monkeypatch.setattr(scan_script.time, "sleep", lambda *_args: None)

    summary = scan_script.run_shared_kindle_scan(
        categories,
        top_n=10,
        progress_sender=None,
    )

    assert summary["status"] == "partial"
    assert summary["reason"] == "keepa_tokens_exhausted"
    assert summary["categories_scanned"] == 1
    assert summary["categories_remaining"] == 2
    assert summary["rows_written"] == 1
    assert len(inserted) == 1
    assert [cat["id"] for cat in resume_payload["remaining_categories"]] == [2, 3]


def test_run_kindle_discovery_phase_resumes_from_saved_checkpoint(monkeypatch):
    from jobs import daily_discovery

    resumed_categories = [
        {"id": 2, "amazon_node_id": "node-2", "category_name": "Cat Two"},
    ]
    captured = {}

    monkeypatch.setattr(
        daily_discovery,
        "get_kindle_keepa_resume_state",
        lambda scan_date=None: {
            "scan_date": "2026-03-30",
            "remaining_categories": resumed_categories,
            "top_n": 25,
            "today_only": True,
            "force": True,
        },
        raising=False,
    )
    monkeypatch.setattr(
        daily_discovery,
        "get_tracked_categories",
        lambda: [
            {"id": 1, "amazon_node_id": "node-1", "category_name": "Cat One"},
            *resumed_categories,
        ],
    )

    def fake_scan(categories, *, top_n, today_only=False, force=False, **kwargs):
        captured["categories"] = categories
        captured["top_n"] = top_n
        captured["today_only"] = today_only
        captured["force"] = force
        return {"status": "partial", "categories_scanned": 1, "rows_written": 10}

    monkeypatch.setattr(daily_discovery, "run_shared_kindle_scan", fake_scan)

    result = daily_discovery.run_kindle_discovery_phase()

    assert result["status"] == "partial"
    assert captured["categories"] == resumed_categories
    assert captured["top_n"] == 25
    assert captured["today_only"] is True
    assert captured["force"] is True


def test_run_kindle_discovery_phase_clears_resume_state_for_original_scan_date(
    monkeypatch,
):
    from jobs import daily_discovery

    cleared = []
    monkeypatch.setattr(
        daily_discovery,
        "get_kindle_keepa_resume_state",
        lambda scan_date=None: {
            "scan_date": "2026-03-30",
            "remaining_categories": [],
            "top_n": 25,
            "today_only": True,
            "force": False,
        },
        raising=False,
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_shared_kindle_scan",
        lambda *args, **kwargs: {
            "status": "ok",
            "categories_scanned": 0,
            "rows_written": 0,
        },
    )
    monkeypatch.setattr(
        daily_discovery,
        "clear_kindle_keepa_resume_state",
        lambda scan_date=None: cleared.append(scan_date),
    )

    daily_discovery.run_kindle_discovery_phase()

    assert cleared == [date(2026, 3, 30)]


def test_run_kindle_discovery_phase_does_not_crash_if_resume_scan_date_is_invalid(
    monkeypatch,
):
    from jobs import daily_discovery

    cleared = []
    monkeypatch.setattr(
        daily_discovery,
        "get_kindle_keepa_resume_state",
        lambda scan_date=None: {
            "scan_date": "not-a-date",
            "remaining_categories": [],
            "top_n": 25,
            "today_only": True,
            "force": False,
        },
        raising=False,
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_shared_kindle_scan",
        lambda *args, **kwargs: {
            "status": "ok",
            "categories_scanned": 0,
            "rows_written": 0,
        },
    )
    monkeypatch.setattr(
        daily_discovery,
        "clear_kindle_keepa_resume_state",
        lambda scan_date=None: cleared.append(scan_date),
    )

    result = daily_discovery.run_kindle_discovery_phase()

    assert result["status"] == "ok"
    assert cleared == [None]


def test_get_kindle_keepa_resume_state_returns_saved_resume_without_date_filter(
    monkeypatch,
):
    from db import app_config

    payload = {"scan_date": "2026-03-30", "remaining_categories": [{"id": 1}]}
    monkeypatch.setattr(app_config, "get_json_config", lambda key: payload)

    assert app_config.get_kindle_keepa_resume_state() == payload


def test_run_phase_preserves_partial_payload(monkeypatch):
    from jobs import daily_discovery

    results = {"kindle": {"status": "pending"}}
    checkpoint = {}
    saved_statuses = []

    monkeypatch.setattr(
        daily_discovery,
        "_save_checkpoint",
        lambda checkpoint_key, checkpoint, results, status: saved_statuses.append(
            (results["kindle"]["status"], status)
        ),
    )

    daily_discovery._run_phase(
        "kindle",
        "Step 1: Kindle discovery",
        results,
        "checkpoint-key",
        checkpoint,
        lambda: {
            "status": "partial",
            "reason": "keepa_tokens_exhausted",
            "categories_scanned": 1,
        },
    )

    assert results["kindle"]["status"] == "partial"
    assert results["kindle"]["reason"] == "keepa_tokens_exhausted"
    assert saved_statuses[-1][0] == "partial"


def test_run_phase_skips_success_hook_for_partial_payload(monkeypatch):
    from jobs import daily_discovery

    results = {"kindle": {"status": "pending"}}
    hook_calls = []

    monkeypatch.setattr(
        daily_discovery,
        "_save_checkpoint",
        lambda *args, **kwargs: None,
    )

    daily_discovery._run_phase(
        "kindle",
        "Step 1: Kindle discovery",
        results,
        "checkpoint-key",
        {},
        lambda: {
            "status": "partial",
            "reason": "keepa_tokens_exhausted",
            "categories_scanned": 1,
        },
        on_success=lambda payload: hook_calls.append(payload),
    )

    assert hook_calls == []
