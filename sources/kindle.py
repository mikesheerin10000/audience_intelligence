import logging
import json
import time
from datetime import date

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from config.settings import RAINFOREST_API_KEY
from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

RAINFOREST_BASE_URL = "https://api.rainforestapi.com/request"
REQUEST_DELAY_SECONDS = 2.0
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2.0
BESTSELLER_LIMIT = 100


class KindleSource(BaseSource):

    def __init__(self):
        self._api_key = RAINFOREST_API_KEY
        self._request_count = 0
        self._errors = []

    def _throttle(self):
        self._request_count += 1
        if self._request_count > 1:
            logger.debug("Rate limiting: sleeping %.1fs between requests", REQUEST_DELAY_SECONDS)
            time.sleep(REQUEST_DELAY_SECONDS)

    def _fetch_bestsellers(self, node_id):
        params = {
            "api_key": self._api_key,
            "type": "bestsellers",
            "url": f"https://www.amazon.com/Best-Sellers-Kindle-Store/zgbs/digital-text/{node_id}",
        }

        for attempt in range(MAX_RETRIES):
            self._throttle()
            try:
                resp = requests.get(RAINFOREST_BASE_URL, params=params, timeout=30)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code == 429:
                    wait = RETRY_BACKOFF_BASE ** attempt + 1
                    logger.warning(
                        "Rate limited by Rainforest API (429), sleeping %.1fs (attempt %d/%d)",
                        wait, attempt + 1, MAX_RETRIES,
                    )
                    time.sleep(wait)
                    continue
                logger.error(
                    "Rainforest API returned status %d for node_id=%s: %s",
                    resp.status_code, node_id, resp.text[:500],
                )
                return None
            except requests.RequestException as exc:
                self._errors.append({"node_id": node_id, "attempt": attempt + 1, "error": str(exc)})
                logger.error(
                    "Rainforest API request failed for node_id=%s (attempt %d/%d): %s",
                    node_id, attempt + 1, MAX_RETRIES, exc,
                )
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_BACKOFF_BASE ** attempt)

        return None

    def _get_tracked_categories(self):
        rows = execute_query(
            "SELECT id, amazon_node_id, category_name, category_path, topic_id "
            "FROM kindle_category WHERE tracked = TRUE"
        )
        return rows

    def _get_categories_for_topic(self, topic_id):
        rows = execute_query(
            "SELECT id, amazon_node_id, category_name, category_path "
            "FROM kindle_category WHERE topic_id = %s AND tracked = TRUE",
            (topic_id,),
        )
        return rows

    def _upsert_book(self, item):
        asin = item.get("asin", "")
        if not asin:
            return None

        title = item.get("title", "")
        author = ""
        if item.get("authors"):
            author = item["authors"][0].get("name", "") if isinstance(item["authors"], list) else ""
        elif item.get("author"):
            author = item["author"] if isinstance(item["author"], str) else ""

        ku = False
        if item.get("kindle_unlimited") or item.get("is_kindle_unlimited"):
            ku = True
        sub_info = item.get("sub_title", {})
        if isinstance(sub_info, dict) and "kindle unlimited" in sub_info.get("text", "").lower():
            ku = True

        star_rating = item.get("rating", None)
        review_count = item.get("ratings_total", None) or item.get("reviews_total", None)
        price_val = None
        price_info = item.get("price", {})
        if isinstance(price_info, dict):
            price_val = price_info.get("value")
        elif isinstance(price_info, (int, float)):
            price_val = price_info

        rows = execute_write(
            """
            INSERT INTO kindle_book (asin, title, author, kindle_unlimited, star_rating, review_count, price)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (asin) DO UPDATE SET
                title = EXCLUDED.title,
                author = EXCLUDED.author,
                kindle_unlimited = EXCLUDED.kindle_unlimited,
                star_rating = COALESCE(EXCLUDED.star_rating, kindle_book.star_rating),
                review_count = COALESCE(EXCLUDED.review_count, kindle_book.review_count),
                price = COALESCE(EXCLUDED.price, kindle_book.price)
            RETURNING id
            """,
            (asin, title, author, ku, star_rating, review_count, price_val),
        )
        if rows:
            return rows[0]["id"]
        return None

    def _insert_ranking(self, book_id, category_id, rank_position, bsr, snapshot_date):
        execute_write(
            """
            INSERT INTO kindle_ranking (book_id, category_id, rank_position, bsr, snapshot_date)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (book_id, category_id, snapshot_date) DO UPDATE SET
                rank_position = EXCLUDED.rank_position,
                bsr = EXCLUDED.bsr,
                captured_at = NOW()
            """,
            (book_id, category_id, rank_position, bsr, snapshot_date),
        )

    def discover(self) -> list[DiscoveryResult]:
        logger.info("Starting Kindle bestseller discovery cycle")
        categories = self._get_tracked_categories()
        if not categories:
            logger.warning("No tracked Kindle categories found")
            return []

        today = date.today()
        all_results = []

        for cat in categories:
            cat_id = cat["id"]
            node_id = cat["amazon_node_id"]
            cat_name = cat["category_name"]
            cat_path = cat["category_path"]

            existing = execute_query(
                "SELECT COUNT(*) as cnt FROM kindle_ranking WHERE category_id = %s AND snapshot_date = %s",
                (cat_id, today),
            )
            if existing and existing[0]["cnt"] > 0:
                logger.info("Category '%s' already fetched today (%d rankings), skipping API call", cat_name, existing[0]["cnt"])
                continue

            logger.info("Fetching bestsellers for category '%s' (node_id=%s)", cat_name, node_id)
            data = self._fetch_bestsellers(node_id)
            if data is None:
                logger.warning("Failed to fetch bestsellers for category '%s'", cat_name)
                continue

            bestsellers = data.get("bestsellers", [])
            if not bestsellers:
                logger.info("No bestsellers returned for category '%s'", cat_name)
                continue

            books_processed = 0
            new_books = 0
            ku_count = 0

            for item in bestsellers[:BESTSELLER_LIMIT]:
                rank_position = item.get("rank", item.get("position", books_processed + 1))
                bsr = item.get("bestseller_rank") or item.get("bsr")

                book_id = self._upsert_book(item)
                if book_id is None:
                    continue

                self._insert_ranking(book_id, cat_id, rank_position, bsr, today)
                books_processed += 1

                asin = item.get("asin", "")
                is_ku = item.get("kindle_unlimited") or item.get("is_kindle_unlimited", False)
                if is_ku:
                    ku_count += 1

            yesterday = execute_query(
                """
                SELECT COUNT(DISTINCT book_id) as cnt
                FROM kindle_ranking
                WHERE category_id = %s AND snapshot_date = %s - INTERVAL '1 day'
                """,
                (cat_id, today),
            )
            prev_count = yesterday[0]["cnt"] if yesterday else 0

            today_books = execute_query(
                """
                SELECT COUNT(DISTINCT book_id) as cnt
                FROM kindle_ranking
                WHERE category_id = %s AND snapshot_date = %s
                """,
                (cat_id, today),
            )
            today_count = today_books[0]["cnt"] if today_books else 0

            new_entrants = execute_query(
                """
                SELECT COUNT(*) as cnt FROM kindle_ranking kr
                WHERE kr.category_id = %s AND kr.snapshot_date = %s
                AND kr.book_id NOT IN (
                    SELECT book_id FROM kindle_ranking
                    WHERE category_id = %s AND snapshot_date = %s - INTERVAL '1 day'
                )
                """,
                (cat_id, today, cat_id, today),
            )
            new_books = new_entrants[0]["cnt"] if new_entrants else 0

            churn_rate = new_books / max(today_count, 1)
            if churn_rate > 0.3:
                growth_indicator = "high_churn"
            elif churn_rate > 0.15:
                growth_indicator = "moderate_churn"
            else:
                growth_indicator = None

            confidence = min(1.0, 0.4 + churn_rate + (ku_count / max(books_processed, 1)) * 0.2)

            result = DiscoveryResult(
                source="kindle",
                raw_title=cat_name,
                confidence=round(confidence, 3),
                growth_indicator=growth_indicator,
                category_context=cat_path,
                metadata={
                    "node_id": node_id,
                    "category_id": cat_id,
                    "books_processed": books_processed,
                    "new_entrants": new_books,
                    "churn_rate": round(churn_rate, 4),
                    "ku_count": ku_count,
                    "snapshot_date": today.isoformat(),
                },
            )
            all_results.append(result)
            logger.info(
                "Category '%s': %d books processed, %d new entrants, churn=%.2f%%",
                cat_name, books_processed, new_books, churn_rate * 100,
            )

        logger.info(
            "Kindle discovery complete: %d categories scanned, %d results, %d API requests",
            len(categories), len(all_results), self._request_count,
        )
        return all_results

    def measure(self, topic_id: int, topic_slug: str, aliases: list[str]) -> list[MetricResult]:
        logger.info("Measuring Kindle metrics for topic=%s (id=%d)", topic_slug, topic_id)
        today = date.today()
        categories = self._get_categories_for_topic(topic_id)

        if not categories:
            logger.info("No Kindle categories linked to topic_id=%d", topic_id)
            return []

        cat_ids = [c["id"] for c in categories]
        cat_ids_tuple = tuple(cat_ids)

        top10_churn_rate = self._compute_top10_churn(cat_ids_tuple, today)
        top_bsr_improvement = self._compute_top_bsr_improvement(cat_ids_tuple, today)
        ku_percentage_top20 = self._compute_ku_percentage_top20(cat_ids_tuple, today)
        review_velocity = self._compute_review_velocity(cat_ids_tuple, today)
        rising_author_count = self._compute_rising_author_count(cat_ids_tuple, today)

        base_metadata = {
            "topic_slug": topic_slug,
            "category_ids": cat_ids,
            "category_count": len(categories),
        }

        metrics = [
            MetricResult(
                source="kindle",
                topic_id=topic_id,
                metric_name="top10_churn_rate",
                metric_value=round(top10_churn_rate, 4),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="kindle",
                topic_id=topic_id,
                metric_name="top_bsr_improvement",
                metric_value=round(top_bsr_improvement, 2),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="kindle",
                topic_id=topic_id,
                metric_name="ku_percentage_top20",
                metric_value=round(ku_percentage_top20, 2),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="kindle",
                topic_id=topic_id,
                metric_name="review_velocity",
                metric_value=round(review_velocity, 2),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="kindle",
                topic_id=topic_id,
                metric_name="rising_author_count",
                metric_value=float(rising_author_count),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
        ]

        upsert_sql = """
            INSERT INTO signal_snapshot
                (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (topic_id, source, metric_name, snapshot_date)
            DO UPDATE SET
                metric_value = EXCLUDED.metric_value,
                metadata     = EXCLUDED.metadata,
                captured_at  = NOW()
        """

        for mr in metrics:
            try:
                execute_write(upsert_sql, (
                    mr.topic_id,
                    mr.source,
                    mr.metric_name,
                    mr.metric_value,
                    json.dumps(mr.metadata),
                    mr.snapshot_date,
                ))
            except Exception as exc:
                logger.error(
                    "Failed to persist metric '%s' for topic_id=%d: %s",
                    mr.metric_name, mr.topic_id, exc,
                )

        logger.info(
            "Kindle measurement complete for topic=%s: %d metrics captured",
            topic_slug, len(metrics),
        )
        return metrics

    def _compute_top10_churn(self, cat_ids_tuple, today):
        if len(cat_ids_tuple) == 1:
            cat_filter = "= %s"
            params_today = (cat_ids_tuple[0], today, 10)
            params_yesterday = (cat_ids_tuple[0], today, cat_ids_tuple[0], today, 10)
        else:
            cat_filter = "IN %s"
            params_today = (cat_ids_tuple, today, 10)
            params_yesterday = (cat_ids_tuple, today, cat_ids_tuple, today, 10)

        top10_today = execute_query(
            f"""
            SELECT DISTINCT book_id FROM kindle_ranking
            WHERE category_id {cat_filter} AND snapshot_date = %s
            AND rank_position <= %s
            """,
            params_today,
        )
        today_ids = {r["book_id"] for r in top10_today}

        if not today_ids:
            return 0.0

        yesterday_top10 = execute_query(
            f"""
            SELECT DISTINCT book_id FROM kindle_ranking
            WHERE category_id {cat_filter}
            AND snapshot_date = %s - INTERVAL '1 day'
            AND book_id IN (
                SELECT DISTINCT book_id FROM kindle_ranking
                WHERE category_id {cat_filter} AND snapshot_date = %s
                AND rank_position <= %s
            )
            """,
            params_yesterday,
        )
        still_present = {r["book_id"] for r in yesterday_top10}

        new_in_top10 = len(today_ids - still_present)
        return new_in_top10 / len(today_ids)

    def _compute_top_bsr_improvement(self, cat_ids_tuple, today):
        if len(cat_ids_tuple) == 1:
            cat_filter = "= %s"
            params = (cat_ids_tuple[0], today, cat_ids_tuple[0], today)
        else:
            cat_filter = "IN %s"
            params = (cat_ids_tuple, today, cat_ids_tuple, today)

        rows = execute_query(
            f"""
            SELECT
                kr_today.book_id,
                kr_today.bsr AS bsr_today,
                kr_prev.bsr AS bsr_prev
            FROM kindle_ranking kr_today
            JOIN kindle_ranking kr_prev
                ON kr_today.book_id = kr_prev.book_id
                AND kr_prev.category_id {cat_filter}
                AND kr_prev.snapshot_date = %s - INTERVAL '7 days'
            WHERE kr_today.category_id {cat_filter}
                AND kr_today.snapshot_date = %s
                AND kr_today.bsr IS NOT NULL
                AND kr_prev.bsr IS NOT NULL
                AND kr_prev.bsr > 0
            """,
            params,
        )

        if not rows:
            return 0.0

        best_improvement = 0.0
        for row in rows:
            bsr_today = float(row["bsr_today"])
            bsr_prev = float(row["bsr_prev"])
            if bsr_prev > 0:
                improvement = (bsr_prev - bsr_today) / bsr_prev * 100
                if improvement > best_improvement:
                    best_improvement = improvement

        return best_improvement

    def _compute_ku_percentage_top20(self, cat_ids_tuple, today):
        if len(cat_ids_tuple) == 1:
            cat_filter = "= %s"
            params = (cat_ids_tuple[0], today, 20)
        else:
            cat_filter = "IN %s"
            params = (cat_ids_tuple, today, 20)

        rows = execute_query(
            f"""
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE kb.kindle_unlimited = TRUE) AS ku_count
            FROM kindle_ranking kr
            JOIN kindle_book kb ON kb.id = kr.book_id
            WHERE kr.category_id {cat_filter}
                AND kr.snapshot_date = %s
                AND kr.rank_position <= %s
            """,
            params,
        )

        if not rows or rows[0]["total"] == 0:
            return 0.0

        return float(rows[0]["ku_count"]) / float(rows[0]["total"]) * 100

    def _compute_review_velocity(self, cat_ids_tuple, today):
        if len(cat_ids_tuple) == 1:
            cat_filter = "= %s"
            params = (cat_ids_tuple[0], today, 20, cat_ids_tuple[0], today)
        else:
            cat_filter = "IN %s"
            params = (cat_ids_tuple, today, 20, cat_ids_tuple, today)

        rows = execute_query(
            f"""
            SELECT
                kb_current.id,
                kb_current.review_count AS current_reviews,
                prev_snap.review_count AS prev_reviews
            FROM kindle_book kb_current
            JOIN kindle_ranking kr ON kr.book_id = kb_current.id
                AND kr.category_id {cat_filter}
                AND kr.snapshot_date = %s
                AND kr.rank_position <= %s
            LEFT JOIN LATERAL (
                SELECT kb2.review_count
                FROM kindle_ranking kr2
                JOIN kindle_book kb2 ON kb2.id = kr2.book_id
                WHERE kr2.book_id = kb_current.id
                    AND kr2.category_id {cat_filter}
                    AND kr2.snapshot_date = %s - INTERVAL '7 days'
                LIMIT 1
            ) prev_snap ON TRUE
            """,
            params,
        )

        if not rows:
            return 0.0

        total_delta = 0
        counted = 0
        for row in rows:
            current = row["current_reviews"] or 0
            prev = row["prev_reviews"] or 0
            if prev > 0:
                total_delta += current - prev
                counted += 1

        if counted == 0:
            return 0.0

        return total_delta / counted

    def _compute_rising_author_count(self, cat_ids_tuple, today):
        if len(cat_ids_tuple) == 1:
            cat_filter = "= %s"
            params = (cat_ids_tuple[0], today, cat_ids_tuple[0], today)
        else:
            cat_filter = "IN %s"
            params = (cat_ids_tuple, today, cat_ids_tuple, today)

        rows = execute_query(
            f"""
            SELECT DISTINCT kb.author
            FROM kindle_ranking kr
            JOIN kindle_book kb ON kb.id = kr.book_id
            WHERE kr.category_id {cat_filter}
                AND kr.snapshot_date = %s
                AND kr.rank_position <= 50
                AND kb.author IS NOT NULL
                AND kb.author != ''
                AND kb.author NOT IN (
                    SELECT DISTINCT kb2.author
                    FROM kindle_ranking kr2
                    JOIN kindle_book kb2 ON kb2.id = kr2.book_id
                    WHERE kr2.category_id {cat_filter}
                        AND kr2.snapshot_date = %s - INTERVAL '30 days'
                        AND kr2.rank_position <= 50
                        AND kb2.author IS NOT NULL
                        AND kb2.author != ''
                )
            """,
            params,
        )

        return len(rows)

    def health_check(self) -> dict:
        status = {
            "source": "kindle",
            "healthy": False,
            "api_requests_made": self._request_count,
            "recent_errors": self._errors[-10:] if self._errors else [],
            "checked_at": date.today().isoformat(),
        }

        if not self._api_key:
            status["reason"] = "RAINFOREST_API_KEY not configured"
            return status

        try:
            params = {
                "api_key": self._api_key,
                "type": "bestsellers",
                "category_id": "283155",
                "amazon_domain": "amazon.com",
            }
            resp = requests.get(RAINFOREST_BASE_URL, params=params, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                bestsellers = data.get("bestsellers", [])
                status["healthy"] = True
                status["probe_results"] = len(bestsellers)
                logger.info("Kindle health check passed: %d bestsellers returned", len(bestsellers))
            else:
                status["reason"] = f"API returned status {resp.status_code}"
                logger.warning("Kindle health check failed: status %d", resp.status_code)
        except requests.RequestException as exc:
            status["reason"] = f"Request failed: {exc}"
            logger.error("Kindle health check request error: %s", exc)
        except Exception as exc:
            status["reason"] = f"Unexpected error: {exc}"
            logger.error("Kindle health check unexpected error: %s", exc, exc_info=True)

        return status
