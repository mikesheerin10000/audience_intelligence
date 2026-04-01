import json
import logging

from db.connection import execute_write
from engine.bsr_analysis import (
    detect_bsr_spikes,
    detect_bsr_spikes_all_subcategories,
    get_book_bsr_history,
)
from engine.corroboration import (
    MAX_INSTAGRAM_HASHTAGS,
    _build_instagram_corroboration_payload,
    _corroborate_instagram,
    _corroborate_tiktok,
    _generate_instagram_hashtags,
    _instagram_utcnow,
    _sanitize_instagram_hashtags,
    corroborate_google_trends,
    corroborate_instagram_for_book,
    corroborate_reddit,
    corroborate_spike,
    corroborate_wikipedia,
)

logger = logging.getLogger(__name__)

# Re-export everything callers depend on.
__all__ = [
    "MAX_INSTAGRAM_HASHTAGS",
    "_build_instagram_corroboration_payload",
    "_corroborate_instagram",
    "_corroborate_tiktok",
    "_generate_instagram_hashtags",
    "_instagram_utcnow",
    "_sanitize_instagram_hashtags",
    "corroborate_google_trends",
    "corroborate_instagram_for_book",
    "corroborate_reddit",
    "corroborate_spike",
    "corroborate_wikipedia",
    "detect_bsr_spikes",
    "detect_bsr_spikes_all_subcategories",
    "get_book_bsr_history",
    "run_detection",
    "store_alert",
]


def store_alert(alert, corroboration=None):
    from engine.base_detector import DetectedAlert, store_unified_alert

    corr_data = dict(corroboration or {})
    corr_data.pop("spiking_categories", None)

    execute_write(
        """
        INSERT INTO kindle_bsr_alert
            (book_id, category_id, asin, alert_type, spike_type,
             bsr_current, bsr_7d_avg, bsr_30d_avg, bsr_improvement,
             price_current, price_30d_avg, is_likely_promo,
             corroboration, detected_date, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, 'new')
        ON CONFLICT (book_id, category_id, asin, detected_date)
        DO UPDATE SET
            alert_type = EXCLUDED.alert_type,
            spike_type = EXCLUDED.spike_type,
            bsr_current = EXCLUDED.bsr_current,
            bsr_7d_avg = EXCLUDED.bsr_7d_avg,
            bsr_30d_avg = EXCLUDED.bsr_30d_avg,
            bsr_improvement = EXCLUDED.bsr_improvement,
            price_current = EXCLUDED.price_current,
            price_30d_avg = EXCLUDED.price_30d_avg,
            is_likely_promo = EXCLUDED.is_likely_promo,
            corroboration = EXCLUDED.corroboration,
            updated_at = NOW()
        """,
        (
            alert["book_id"],
            alert["category_id"],
            alert["asin"],
            alert["alert_type"],
            alert["spike_type"],
            alert["bsr_current"],
            alert["bsr_7d_avg"],
            alert["bsr_30d_avg"],
            alert["bsr_improvement"],
            alert["price_current"],
            alert["price_30d_avg"],
            alert["is_likely_promo"],
            json.dumps(corr_data),
            alert["detected_date"],
        ),
    )

    store_unified_alert(
        DetectedAlert(
            source="kindle",
            alert_type="bsr_spike",
            subject_type="book",
            subject_title=alert["title"],
            subject_author=alert.get("author"),
            source_ref={
                "book_id": alert["book_id"],
                "category_id": alert["category_id"],
                "asin": alert["asin"],
            },
            spike_metric="bsr",
            current_value=alert["bsr_current"],
            avg_7d=alert["bsr_7d_avg"],
            avg_30d=alert["bsr_30d_avg"],
            improvement=alert["bsr_improvement"],
            details={
                "spike_type": alert["spike_type"],
                "category_name": alert.get("category_name"),
                "price_current": alert.get("price_current"),
                "price_30d_avg": alert.get("price_30d_avg"),
                "is_likely_promo": alert.get("is_likely_promo", False),
                "spiking_categories": alert.get("spiking_categories", []),
            },
            corroboration=corr_data,
            detected_date=alert["detected_date"],
        )
    )


def run_detection(category_id, as_of_date=None, corroborate=True):
    alerts = detect_bsr_spikes_all_subcategories(category_id, as_of_date)
    for alert in alerts:
        corr = {}
        if corroborate and not alert["is_likely_promo"]:
            corr = corroborate_spike(
                alert["asin"],
                alert["title"],
                alert["author"],
                include_instagram=False,
            )
            alert["corroboration"] = corr
            logger.info(
                "  Corroboration for %s: %s",
                alert["title"],
                list(corr.keys()) if corr else "none",
            )
        store_alert(alert, corr)
    return alerts
