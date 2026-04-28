from datetime import date

from engine import bsr_analysis


def test_detect_bsr_spikes_all_subcategories_uses_one_bulk_query(monkeypatch):
    calls = []

    def fake_query(sql, params=None):
        calls.append(sql)
        if len(calls) > 1:
            raise AssertionError("detector should not issue per-book history queries")
        return [
            {
                "book_id": 1,
                "category_id": 10,
                "category_name": "Primary",
                "asin": "B001",
                "title": "Fast Book",
                "author": "A. Writer",
                "points_90d": 30,
                "avg_7d": 10,
                "avg_30d": 40,
                "current_bsr": 8,
                "price_current": 4.99,
                "price_30d_avg": 4.99,
                "price_old_avg": 4.99,
            },
            {
                "book_id": 1,
                "category_id": 11,
                "category_name": "Secondary",
                "asin": "B001",
                "title": "Fast Book",
                "author": "A. Writer",
                "points_90d": 30,
                "avg_7d": 20,
                "avg_30d": 60,
                "current_bsr": 18,
                "price_current": 4.99,
                "price_30d_avg": 4.99,
                "price_old_avg": 4.99,
            },
        ]

    monkeypatch.setattr(bsr_analysis, "execute_query", fake_query)

    alerts = bsr_analysis.detect_bsr_spikes_all_subcategories(
        99, as_of_date=date(2026, 4, 27)
    )

    assert len(calls) == 1
    assert len(alerts) == 1
    assert alerts[0]["asin"] == "B001"
    assert alerts[0]["category_id"] == 10
    assert alerts[0]["bsr_improvement"] == 0.75
    assert alerts[0]["spiking_categories"] == [
        {
            "category": "Primary",
            "category_id": 10,
            "improvement": "75%",
            "bsr": 8,
            "type": "organic",
        },
        {
            "category": "Secondary",
            "category_id": 11,
            "improvement": "67%",
            "bsr": 18,
            "type": "organic",
        },
    ]
