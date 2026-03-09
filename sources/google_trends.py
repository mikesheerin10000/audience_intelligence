import json
import logging
import random
import time
from datetime import date
from typing import Optional

import pandas as pd
from pytrends.exceptions import ResponseError
from pytrends.request import TrendReq

from config.categories import TREND_CATEGORIES
from config.settings import PYTRENDS_BATCH_SIZE, PYTRENDS_COOLDOWN_SECONDS
from db.connection import execute_write
from sources.base import BaseSource, DiscoveryResult, MetricResult

logger = logging.getLogger(__name__)


class GoogleTrendsSource(BaseSource):
    def __init__(self):
        self._pytrends = TrendReq(hl="en-US", tz=360)
        self._request_count = 0

    def _throttle(self):
        self._request_count += 1
        if self._request_count % PYTRENDS_BATCH_SIZE == 0:
            logger.info(
                "Rate limit: pausing %d seconds after %d requests",
                PYTRENDS_COOLDOWN_SECONDS,
                self._request_count,
            )
            time.sleep(PYTRENDS_COOLDOWN_SECONDS)

    def _safe_trending_searches(
        self, pn: str = "united_states"
    ) -> Optional[pd.DataFrame]:
        for attempt in range(3):
            try:
                self._throttle()
                df = self._pytrends.trending_searches(pn=pn)
                return df
            except ResponseError as exc:
                if "429" in str(exc) and attempt < 2:
                    wait = 60 * (attempt + 1) + random.uniform(0, 5)
                    logger.warning(
                        "pytrends 429 in trending_searches (attempt %d/3), retrying in %.0fs",
                        attempt + 1,
                        wait,
                    )
                    time.sleep(wait)
                    continue
                logger.warning("pytrends ResponseError in trending_searches: %s", exc)
                return None
            except Exception as exc:
                logger.error(
                    "Unexpected error in trending_searches: %s", exc, exc_info=True
                )
                return None
        return None

    def _safe_related_queries(
        self, keyword: str, cat: int, timeframe: str = "now 7-d"
    ) -> Optional[dict]:
        for attempt in range(3):
            try:
                self._throttle()
                self._pytrends.build_payload(
                    [keyword], cat=cat, timeframe=timeframe, geo="US"
                )
                return self._pytrends.related_queries()
            except ResponseError as exc:
                if "429" in str(exc) and attempt < 2:
                    wait = 60 * (attempt + 1) + random.uniform(0, 5)
                    logger.warning(
                        "pytrends 429 in related_queries for '%s' (attempt %d/3), retrying in %.0fs",
                        keyword,
                        attempt + 1,
                        wait,
                    )
                    time.sleep(wait)
                    continue
                logger.warning(
                    "pytrends ResponseError in related_queries for '%s': %s",
                    keyword,
                    exc,
                )
                return None
            except Exception as exc:
                logger.error(
                    "Unexpected error in related_queries for '%s': %s",
                    keyword,
                    exc,
                    exc_info=True,
                )
                return None
        return None

    def _safe_interest_over_time(
        self, keywords: list[str], timeframe: str = "now 7-d"
    ) -> Optional[pd.DataFrame]:
        for attempt in range(3):
            try:
                self._throttle()
                self._pytrends.build_payload(keywords, timeframe=timeframe, geo="US")
                df = self._pytrends.interest_over_time()
                return df if not df.empty else None
            except ResponseError as exc:
                if "429" in str(exc) and attempt < 2:
                    wait = 60 * (attempt + 1) + random.uniform(0, 5)
                    logger.warning(
                        "pytrends 429 in interest_over_time for %s (attempt %d/3), retrying in %.0fs",
                        keywords,
                        attempt + 1,
                        wait,
                    )
                    time.sleep(wait)
                    continue
                logger.warning(
                    "pytrends ResponseError in interest_over_time for %s: %s",
                    keywords,
                    exc,
                )
                return None
            except Exception as exc:
                logger.error(
                    "Unexpected error in interest_over_time for %s: %s",
                    keywords,
                    exc,
                    exc_info=True,
                )
                return None
        return None

    def _persist_discovery(
        self, result: DiscoveryResult, category_name: str, today: date
    ):
        related = result.metadata.get("related_rising", [])
        growth_label = result.growth_indicator or ""
        interest_value = result.metadata.get("interest_value")

        upsert_sql = """
            INSERT INTO google_trends_discovery
                (query_category, topic_title, topic_type, growth_label,
                 interest_value, related_queries, discovery_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT google_trends_discovery_pkey DO NOTHING
        """
        try:
            execute_write(
                upsert_sql,
                (
                    category_name,
                    result.raw_title,
                    result.metadata.get("topic_type", "query"),
                    growth_label,
                    interest_value,
                    related,
                    today,
                ),
            )
        except Exception as exc:
            logger.error(
                "Failed to persist discovery row for '%s': %s", result.raw_title, exc
            )

    def discover(self) -> list[DiscoveryResult]:
        results: list[DiscoveryResult] = []
        today = date.today()

        logger.info(
            "Starting Google Trends discovery across %d categories",
            len(TREND_CATEGORIES),
        )

        trending_df = self._safe_trending_searches()
        if trending_df is not None:
            for title in trending_df[0].tolist():
                dr = DiscoveryResult(
                    source="google_trends",
                    raw_title=str(title),
                    confidence=0.5,
                    growth_indicator="trending",
                    category_context="daily_trending",
                    metadata={"topic_type": "trending_search"},
                )
                results.append(dr)
                self._persist_discovery(dr, "daily_trending", today)
            logger.info("Collected %d daily trending searches", len(trending_df))
        else:
            logger.warning("Could not retrieve daily trending searches")

        for cat_name, cat_id in TREND_CATEGORIES.items():
            logger.info(
                "Scanning category '%s' (id=%d) for rising queries", cat_name, cat_id
            )

            related = self._safe_related_queries(cat_name.replace("_", " "), cat=cat_id)
            if related is None:
                continue

            keyword_key = cat_name.replace("_", " ")
            keyword_data = related.get(keyword_key)
            if keyword_data is None:
                for k in related:
                    keyword_data = related[k]
                    break
            if keyword_data is None:
                logger.debug("No related query data for category '%s'", cat_name)
                continue

            rising_df = keyword_data.get("rising")
            top_df = keyword_data.get("top")

            if rising_df is not None and not rising_df.empty:
                for _, row in rising_df.iterrows():
                    query_text = str(row.get("query", ""))
                    raw_value = row.get("value", 0)

                    is_breakout = str(raw_value).lower() == "breakout" or (
                        isinstance(raw_value, (int, float)) and raw_value >= 5000
                    )
                    growth_label = "breakout" if is_breakout else "rising"

                    try:
                        interest_val = int(raw_value) if not is_breakout else 5000
                    except (ValueError, TypeError):
                        interest_val = 0

                    rising_related = []
                    if top_df is not None and not top_df.empty:
                        rising_related = top_df["query"].tolist()[:5]

                    conf = 0.85 if is_breakout else 0.6

                    dr = DiscoveryResult(
                        source="google_trends",
                        raw_title=query_text,
                        confidence=conf,
                        growth_indicator=growth_label,
                        category_context=cat_name,
                        metadata={
                            "topic_type": "rising_query",
                            "interest_value": interest_val,
                            "related_rising": rising_related,
                            "category_id": cat_id,
                        },
                    )
                    results.append(dr)
                    self._persist_discovery(dr, cat_name, today)

                logger.info(
                    "Found %d rising queries in category '%s'",
                    len(rising_df),
                    cat_name,
                )
            else:
                logger.debug("No rising queries for category '%s'", cat_name)

        logger.info("Google Trends discovery complete: %d total results", len(results))
        return results

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        results: list[MetricResult] = []
        today = date.today()

        keywords = [topic_slug.replace("-", " ")]
        keywords.extend(aliases[:4])

        logger.info(
            "Measuring Google Trends metrics for topic_id=%d, keywords=%s",
            topic_id,
            keywords,
        )

        iot_df = self._safe_interest_over_time(keywords[:5], timeframe="today 3-m")

        if iot_df is None:
            logger.warning("No interest_over_time data for topic_id=%d", topic_id)
            return results

        primary_col = keywords[0]
        if primary_col not in iot_df.columns:
            for col in iot_df.columns:
                if col != "isPartial":
                    primary_col = col
                    break

        if primary_col not in iot_df.columns:
            logger.warning(
                "Primary column '%s' not found in interest_over_time", primary_col
            )
            return results

        series = iot_df[primary_col]

        latest_value = float(series.iloc[-1]) if len(series) > 0 else 0.0

        results.append(
            MetricResult(
                source="google_trends",
                topic_id=topic_id,
                metric_name="interest_over_time",
                metric_value=latest_value,
                metadata={"keyword": primary_col, "timeframe": "today 3-m"},
                snapshot_date=today,
            )
        )

        last_7 = series.tail(7)
        avg_7d = float(last_7.mean()) if len(last_7) > 0 else 0.0

        results.append(
            MetricResult(
                source="google_trends",
                topic_id=topic_id,
                metric_name="interest_7d_avg",
                metric_value=avg_7d,
                metadata={"keyword": primary_col, "window": 7},
                snapshot_date=today,
            )
        )

        related = self._safe_related_queries(primary_col, cat=0, timeframe="now 7-d")
        rising_count = 0
        has_breakout = False

        if related is not None:
            for key_data in related.values():
                if key_data is None:
                    continue
                rising_df = key_data.get("rising")
                if rising_df is not None and not rising_df.empty:
                    rising_count = len(rising_df)
                    for _, row in rising_df.iterrows():
                        val = row.get("value", 0)
                        if str(val).lower() == "breakout" or (
                            isinstance(val, (int, float)) and val >= 5000
                        ):
                            has_breakout = True
                            break
                    break

        results.append(
            MetricResult(
                source="google_trends",
                topic_id=topic_id,
                metric_name="related_rising_count",
                metric_value=float(rising_count),
                metadata={"keyword": primary_col},
                snapshot_date=today,
            )
        )

        results.append(
            MetricResult(
                source="google_trends",
                topic_id=topic_id,
                metric_name="breakout_flag",
                metric_value=1.0 if has_breakout else 0.0,
                metadata={"keyword": primary_col},
                snapshot_date=today,
            )
        )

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

        for mr in results:
            try:
                execute_write(
                    upsert_sql,
                    (
                        mr.topic_id,
                        mr.source,
                        mr.metric_name,
                        mr.metric_value,
                        json.dumps(mr.metadata),
                        mr.snapshot_date,
                    ),
                )
            except Exception as exc:
                logger.error(
                    "Failed to persist metric '%s' for topic_id=%d: %s",
                    mr.metric_name,
                    mr.topic_id,
                    exc,
                )

        logger.info(
            "Measurement complete for topic_id=%d: %d metrics captured",
            topic_id,
            len(results),
        )
        return results

    def health_check(self) -> dict:
        status = {
            "source": "google_trends",
            "healthy": False,
            "requests_made": self._request_count,
            "checked_at": date.today().isoformat(),
        }
        try:
            df = self._pytrends.trending_searches(pn="united_states")
            if df is not None and not df.empty:
                status["healthy"] = True
                status["trending_count"] = len(df)
                logger.info(
                    "Google Trends health check passed: %d trending items", len(df)
                )
            else:
                status["error"] = "Empty response from trending_searches"
                logger.warning("Google Trends health check: empty response")
        except ResponseError as exc:
            status["error"] = f"ResponseError: {exc}"
            logger.error("Google Trends health check failed: %s", exc)
        except Exception as exc:
            status["error"] = f"Unexpected: {exc}"
            logger.error(
                "Google Trends health check unexpected error: %s", exc, exc_info=True
            )
        return status
