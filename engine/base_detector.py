import json
import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import requests

from config.settings import SERPAPI_KEY
from db.connection import execute_write

logger = logging.getLogger(__name__)


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


@dataclass
class DetectedAlert:
    source: str
    alert_type: str
    subject_type: str
    subject_title: str
    subject_author: Optional[str] = None
    source_ref: dict = field(default_factory=dict)
    spike_metric: Optional[str] = None
    current_value: Optional[float] = None
    avg_7d: Optional[float] = None
    avg_30d: Optional[float] = None
    improvement: Optional[float] = None
    details: dict = field(default_factory=dict)
    corroboration: dict = field(default_factory=dict)
    detected_date: date = field(default_factory=date.today)
    status: str = "new"


def store_unified_alert(alert: DetectedAlert):
    execute_write(
        """
        INSERT INTO discovery_alert
            (source, alert_type, subject_type, subject_title, subject_author,
             source_ref, spike_metric, current_value, avg_7d, avg_30d,
             improvement, details, corroboration, detected_date, status)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
        ON CONFLICT DO NOTHING
        """,
        (
            alert.source,
            alert.alert_type,
            alert.subject_type,
            alert.subject_title,
            alert.subject_author,
            json.dumps(alert.source_ref),
            alert.spike_metric,
            alert.current_value,
            alert.avg_7d,
            alert.avg_30d,
            alert.improvement,
            json.dumps(alert.details),
            json.dumps(alert.corroboration),
            alert.detected_date,
            alert.status,
        ),
    )


def corroborate(title, author=None):
    results = {}

    if SERPAPI_KEY:
        try:
            search_term = f"{title} {author}" if author else title
            resp = requests.get(
                "https://serpapi.com/search.json",
                params={
                    "engine": "google_trends",
                    "q": search_term,
                    "api_key": SERPAPI_KEY,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                interest = data.get("interest_over_time", {})
                timeline = interest.get("timeline_data", [])
                if timeline:
                    recent_values = [
                        t["values"][0]["extracted_value"]
                        for t in timeline[-4:]
                        if t.get("values")
                    ]
                    if recent_values:
                        results["google_trends"] = {
                            "recent_avg": _mean(recent_values),
                            "data_points": len(timeline),
                        }
        except Exception as e:
            logger.warning("Google Trends corroboration failed for %s: %s", title, e)

    try:
        wiki_title = title.replace(" ", "_")
        today = date.today()
        from datetime import timedelta

        start = (today - timedelta(days=30)).strftime("%Y%m%d00")
        end = today.strftime("%Y%m%d00")
        resp = requests.get(
            f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
            f"en.wikipedia/all-access/all-agents/{wiki_title}/daily/{start}/{end}",
            headers={"User-Agent": "audience-intelligence/1.0"},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            items = data.get("items", [])
            if items:
                views = [i["views"] for i in items]
                results["wikipedia"] = {
                    "avg_daily_views": round(_mean(views), 1),
                    "total_views": sum(views),
                    "data_points": len(views),
                }
    except Exception as e:
        logger.warning("Wikipedia corroboration failed for %s: %s", title, e)

    try:
        search_term = f'"{title}"'
        resp = requests.get(
            "https://www.reddit.com/search.json",
            params={"q": search_term, "sort": "new", "limit": 25, "t": "month"},
            headers={"User-Agent": "audience-intelligence:v1.0"},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            posts = data.get("data", {}).get("children", [])
            if posts:
                subreddits = set()
                total_score = 0
                for p in posts:
                    pd = p.get("data", {})
                    subreddits.add(pd.get("subreddit", ""))
                    total_score += pd.get("score", 0)
                results["reddit"] = {
                    "recent_posts": len(posts),
                    "unique_subreddits": len(subreddits),
                    "total_score": total_score,
                    "subreddits": list(subreddits)[:10],
                }
    except Exception as e:
        logger.warning("Reddit corroboration failed for %s: %s", title, e)

    from config.settings import ENSEMBLEDATA_API_TOKEN

    if ENSEMBLEDATA_API_TOKEN:
        try:
            from sources.instagram import fetch_keyword_posts as ig_search

            ig_results = ig_search(title)
            if ig_results:
                users = []
                for item in ig_results:
                    user = item.get("user", {})
                    if user.get("username"):
                        users.append(
                            {
                                "username": user["username"],
                                "follower_count": user.get("follower_count", 0),
                            }
                        )
                if users:
                    results["instagram"] = {
                        "related_accounts": len(users),
                        "top_accounts": sorted(
                            users, key=lambda x: x["follower_count"], reverse=True
                        )[:5],
                    }
        except Exception as e:
            logger.warning("Instagram corroboration failed for %s: %s", title, e)

    return results
