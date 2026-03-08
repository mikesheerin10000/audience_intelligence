import logging
from datetime import date

import requests

from config.settings import TMDB_API_KEY
from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

TMDB_BASE = "https://api.themoviedb.org/3"


def _get(path, **params):
    params["api_key"] = TMDB_API_KEY
    resp = requests.get(f"{TMDB_BASE}{path}", params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


class TMDBSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        if not TMDB_API_KEY:
            logger.debug("TMDB_API_KEY not set, skipping")
            return []
        results = []
        for media_type in ("tv", "movie"):
            try:
                data = _get(f"/trending/{media_type}/day")
            except Exception as e:
                logger.warning("TMDB trending/%s failed: %s", media_type, e)
                continue
            for item in data.get("results", []):
                title = item.get("name") or item.get("title", "")
                results.append(
                    DiscoveryResult(
                        source="tmdb",
                        raw_title=title,
                        confidence=round(min(item.get("popularity", 0) / 200, 1.0), 3),
                        growth_indicator=f"trending_{media_type}_daily",
                        category_context=media_type,
                        metadata={
                            "tmdb_id": item.get("id"),
                            "media_type": media_type,
                            "popularity": item.get("popularity"),
                            "vote_average": item.get("vote_average"),
                            "overview": (item.get("overview") or "")[:200],
                        },
                    )
                )
        return results

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if not TMDB_API_KEY:
            return []

        today = date.today()

        if already_measured_today(topic_id, "tmdb"):
            logger.debug(
                "TMDB: already measured today for topic=%s, skipping", topic_slug
            )
            return []

        cfg = get_source_config(topic_id, "tmdb")
        if not cfg:
            return []

        tmdb_id = cfg.get("tmdb_id")
        if not tmdb_id:
            return []

        media_type = cfg.get("media_type", "tv")

        try:
            data = _get(f"/{media_type}/{tmdb_id}")
        except requests.HTTPError as e:
            logger.warning(
                "TMDB detail fetch failed for %s/%s: %s", media_type, tmdb_id, e
            )
            return []

        popularity = data.get("popularity", 0)
        vote_avg = data.get("vote_average", 0)
        vote_count = data.get("vote_count", 0)
        status = data.get("status", "")

        shared_meta = {
            "tmdb_id": tmdb_id,
            "media_type": media_type,
            "status": status,
        }

        return [
            MetricResult(
                source="tmdb",
                topic_id=topic_id,
                metric_name="popularity",
                metric_value=float(popularity),
                metadata=shared_meta,
                snapshot_date=today,
            ),
            MetricResult(
                source="tmdb",
                topic_id=topic_id,
                metric_name="vote_count",
                metric_value=float(vote_count),
                metadata=shared_meta,
                snapshot_date=today,
            ),
            MetricResult(
                source="tmdb",
                topic_id=topic_id,
                metric_name="vote_avg",
                metric_value=float(vote_avg),
                metadata=shared_meta,
                snapshot_date=today,
            ),
        ]

    def health_check(self) -> dict:
        try:
            data = _get("/trending/tv/day")
            healthy = bool(data.get("results"))
            return {"source": "tmdb", "healthy": healthy}
        except Exception as e:
            return {"source": "tmdb", "healthy": False, "error": str(e)}
