import json
import logging
import time
from datetime import date
from typing import Optional

import pandas as pd
from pytrends.request import TrendReq
from pytrends.exceptions import ResponseError

from config.settings import PYTRENDS_COOLDOWN_SECONDS, PYTRENDS_BATCH_SIZE
from config.categories import TIKTOK_SUBCULTURES
from db.connection import execute_write
from sources.base import BaseSource, DiscoveryResult, MetricResult

logger = logging.getLogger(__name__)


class TikTokProxySource(BaseSource):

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

    def _build_tiktok_queries(self, topic: str) -> list[str]:
        return [
            f"{topic} tiktok",
            f"#{topic}tok",
            f"{topic} trend tiktok",
        ]

    def _safe_interest_over_time(self, keywords: list[str], timeframe: str = "now 7-d") -> Optional[pd.DataFrame]:
        try:
            self._throttle()
            self._pytrends.build_payload(keywords, timeframe=timeframe, geo="US")
            df = self._pytrends.interest_over_time()
            return df if not df.empty else None
        except ResponseError as exc:
            logger.warning("pytrends ResponseError in interest_over_time for %s: %s", keywords, exc)
            return None
        except Exception as exc:
            logger.error("Unexpected error in interest_over_time for %s: %s", keywords, exc, exc_info=True)
            return None

    def _safe_related_queries(self, keyword: str, timeframe: str = "now 7-d") -> Optional[dict]:
        try:
            self._throttle()
            self._pytrends.build_payload([keyword], timeframe=timeframe, geo="US")
            return self._pytrends.related_queries()
        except ResponseError as exc:
            logger.warning("pytrends ResponseError in related_queries for '%s': %s", keyword, exc)
            return None
        except Exception as exc:
            logger.error("Unexpected error in related_queries for '%s': %s", keyword, exc, exc_info=True)
            return None

    def _persist_discovery(self, result: DiscoveryResult, today: date):
        upsert_sql = """
            INSERT INTO google_trends_discovery
                (query_category, topic_title, topic_type, growth_label,
                 interest_value, related_queries, discovery_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT google_trends_discovery_pkey DO NOTHING
        """
        try:
            execute_write(upsert_sql, (
                "tiktok_subculture",
                result.raw_title,
                result.metadata.get("topic_type", "tiktok_proxy"),
                result.growth_indicator or "",
                result.metadata.get("interest_value"),
                result.metadata.get("related_rising", []),
                today,
            ))
        except Exception as exc:
            logger.error("Failed to persist TikTok proxy discovery row for '%s': %s", result.raw_title, exc)

    @staticmethod
    def _extract_rising(related_data):
        if related_data is None:
            return [], False
        for key_data in related_data.values():
            if key_data is None:
                continue
            rising_df = key_data.get("rising")
            if rising_df is None or rising_df.empty:
                continue
            terms = rising_df["query"].tolist()[:5]
            has_breakout = False
            for _, row in rising_df.iterrows():
                val = row.get("value", 0)
                if str(val).lower() == "breakout" or (
                    isinstance(val, (int, float)) and val >= 5000
                ):
                    has_breakout = True
                    break
            return terms, has_breakout
        return [], False

    def discover(self) -> list[DiscoveryResult]:
        results: list[DiscoveryResult] = []
        today = date.today()

        logger.info("Starting TikTok proxy discovery across %d subcultures", len(TIKTOK_SUBCULTURES))

        for subculture in TIKTOK_SUBCULTURES:
            queries = self._build_tiktok_queries(subculture)

            batch_keywords = queries[:PYTRENDS_BATCH_SIZE]
            iot_df = self._safe_interest_over_time(batch_keywords, timeframe="now 7-d")

            if iot_df is None:
                logger.debug("No interest_over_time data for subculture '%s'", subculture)
                continue

            max_interest = 0.0
            for col in iot_df.columns:
                if col == "isPartial":
                    continue
                col_max = float(iot_df[col].max())
                max_interest = max(max_interest, col_max)

            related_data = self._safe_related_queries(f"{subculture} tiktok")
            rising_terms, has_breakout = self._extract_rising(related_data)

            if max_interest >= 50:
                growth_label = "breakout" if has_breakout else "rising"
                confidence = 0.85 if has_breakout else 0.6
            elif max_interest >= 25:
                growth_label = "moderate"
                confidence = 0.4
            else:
                growth_label = "low"
                confidence = 0.2

            dr = DiscoveryResult(
                source="tiktok_proxy",
                raw_title=subculture,
                confidence=confidence,
                growth_indicator=growth_label,
                category_context="tiktok_subculture",
                metadata={
                    "topic_type": "tiktok_proxy",
                    "interest_value": max_interest,
                    "queries_used": queries,
                    "related_rising": rising_terms,
                    "breakout_detected": has_breakout,
                },
            )
            results.append(dr)
            self._persist_discovery(dr, today)

            logger.info(
                "Subculture '%s': interest=%.1f, growth=%s, breakout=%s",
                subculture, max_interest, growth_label, has_breakout,
            )

        logger.info("TikTok proxy discovery complete: %d results", len(results))
        return results

    def measure(self, topic_id: int, topic_slug: str, aliases: list[str]) -> list[MetricResult]:
        results: list[MetricResult] = []
        today = date.today()

        queries = self._build_tiktok_queries(topic_slug)

        logger.info(
            "Measuring TikTok proxy metrics for topic_id=%d, slug='%s', queries=%s",
            topic_id, topic_slug, queries,
        )

        batch_keywords = queries[:PYTRENDS_BATCH_SIZE]
        iot_df = self._safe_interest_over_time(batch_keywords, timeframe="today 3-m")

        if iot_df is None:
            logger.warning("No interest_over_time data for topic_id=%d", topic_id)
            return results

        max_interest = 0.0
        primary_col = None
        for col in iot_df.columns:
            if col == "isPartial":
                continue
            col_max = float(iot_df[col].max())
            if col_max > max_interest:
                max_interest = col_max
                primary_col = col

        if primary_col is None:
            logger.warning("No valid columns in interest_over_time for topic_id=%d", topic_id)
            return results

        series = iot_df[primary_col]
        latest_value = float(series.iloc[-1]) if len(series) > 0 else 0.0
        avg_7d = float(series.tail(7).mean()) if len(series) >= 7 else float(series.mean())

        results.append(MetricResult(
            source="tiktok_proxy",
            topic_id=topic_id,
            metric_name="hashtag_interest",
            metric_value=latest_value,
            metadata={
                "keyword": primary_col,
                "queries_used": queries,
                "max_interest": max_interest,
                "avg_7d": avg_7d,
                "timeframe": "today 3-m",
            },
            snapshot_date=today,
        ))

        related_data = self._safe_related_queries(f"{topic_slug} tiktok")
        has_breakout = False

        if related_data is not None:
            for key_data in related_data.values():
                if key_data is None:
                    continue
                rising_df = key_data.get("rising")
                if rising_df is not None and not rising_df.empty:
                    for _, row in rising_df.iterrows():
                        val = row.get("value", 0)
                        if str(val).lower() == "breakout" or (
                            isinstance(val, (int, float)) and val >= 5000
                        ):
                            has_breakout = True
                            break
                    break

        results.append(MetricResult(
            source="tiktok_proxy",
            topic_id=topic_id,
            metric_name="breakout_flag",
            metric_value=1.0 if has_breakout else 0.0,
            metadata={"keyword": f"{topic_slug} tiktok"},
            snapshot_date=today,
        ))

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
                    mr.metric_name,
                    mr.topic_id,
                    exc,
                )

        logger.info(
            "TikTok proxy measurement complete for topic_id=%d: %d metrics captured",
            topic_id,
            len(results),
        )
        return results

    def health_check(self) -> dict:
        status = {
            "source": "tiktok_proxy",
            "healthy": False,
            "requests_made": self._request_count,
            "checked_at": date.today().isoformat(),
        }
        try:
            self._pytrends.build_payload(["booktok tiktok"], timeframe="now 1-d", geo="US")
            df = self._pytrends.interest_over_time()
            if df is not None and not df.empty:
                status["healthy"] = True
                status["sample_interest"] = float(df.iloc[-1, 0])
                logger.info("TikTok proxy health check passed")
            else:
                status["error"] = "Empty response from interest_over_time"
                logger.warning("TikTok proxy health check: empty response")
        except ResponseError as exc:
            status["error"] = f"ResponseError: {exc}"
            logger.error("TikTok proxy health check failed: %s", exc)
        except Exception as exc:
            status["error"] = f"Unexpected: {exc}"
            logger.error("TikTok proxy health check unexpected error: %s", exc, exc_info=True)
        return status
