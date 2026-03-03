import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime
from urllib.parse import quote

import requests

from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main

logger = logging.getLogger(__name__)

WIKI_API = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article"
    "/en.wikipedia/all-access/all-agents/{article}/daily/{start}/{end}"
)
HEADERS = {
    "User-Agent": "audience-intelligence/1.0 (research project; github.com/audience-intelligence)"
}
DATA_START = date(2015, 7, 1)

TOPIC_ARTICLES = {
    636: {
        "articles": ["Heated Rivalry (novel)", "Heated Rivalry"],
        "label": "Heated Rivalry",
    },
    637: {
        "articles": ["Fourth Wing"],
        "label": "Fourth Wing",
    },
    638: {
        "articles": ["A Court of Thorns and Roses"],
        "label": "ACOTAR",
    },
    639: {
        "articles": ["The Last of Us", "The Last of Us (TV series)"],
        "label": "The Last of Us",
    },
    640: {
        "articles": ["Daisy Jones & The Six", "Daisy Jones & The Six (TV series)"],
        "label": "Daisy Jones",
    },
    641: {
        "articles": ["The Queen's Gambit (novel)", "The Queen's Gambit (miniseries)"],
        "label": "Queen's Gambit",
    },
    642: {
        "articles": [
            "The Witcher",
            "The Witcher (video game series)",
            "The Witcher (TV series)",
        ],
        "label": "The Witcher",
    },
    643: {
        "articles": ["Salt Fat Acid Heat"],
        "label": "Salt Fat Acid Heat",
    },
    644: {
        "articles": ["Get Organized with The Home Edit"],
        "label": "The Home Edit",
    },
    645: {
        "articles": ["Virgin River (TV series)"],
        "label": "Virgin River",
    },
    646: {
        "articles": ["It Ends with Us", "It Ends with Us (film)"],
        "label": "It Ends With Us",
    },
    647: {
        "articles": ["Bridgerton (novel series)", "Bridgerton"],
        "label": "Bridgerton",
    },
}


def encode_title(title):
    return quote(title.replace(" ", "_"), safe="()_")


def fetch_pageviews(article, start_date, end_date):
    start = start_date.strftime("%Y%m%d") + "00"
    end = end_date.strftime("%Y%m%d") + "00"
    encoded = encode_title(article)
    url = WIKI_API.format(article=encoded, start=start, end=end)
    resp = requests.get(url, headers=HEADERS, timeout=30)
    if resp.status_code == 404:
        logger.warning("Article not found: %s", article)
        return []
    resp.raise_for_status()
    return resp.json().get("items", [])


def _fetch_and_aggregate(articles, label):
    daily_views = defaultdict(int)
    articles_found = []
    for article in articles:
        logger.info("Fetching pageviews for '%s' (%s)", article, label)
        try:
            items = fetch_pageviews(article, DATA_START, date.today())
        except requests.HTTPError as e:
            logger.warning("HTTP error for '%s': %s", article, e)
            continue
        if not items:
            continue
        articles_found.append(article)
        for item in items:
            ts = item.get("timestamp", "")
            views = item.get("views", 0)
            if not ts or views is None:
                continue
            d = datetime.strptime(ts[:8], "%Y%m%d").date()
            daily_views[d] += views
        time.sleep(0.5)
    return daily_views, articles_found


def backfill_topic(topic_id, cfg, _args=None):
    count = 0

    # Work-specific articles (primary signal)
    daily_views, articles_found = _fetch_and_aggregate(cfg.get("articles", []), "work")
    if daily_views:
        meta = json.dumps({"articles": articles_found, "source_api": "wikimedia"})
        for d in sorted(daily_views):
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "wikipedia",
                    "page_views",
                    float(daily_views[d]),
                    meta,
                    d,
                ),
            )
            count += 1
        logger.info(
            "Stored %d days of work pageview data for topic %d", count, topic_id
        )

    # Author articles (secondary, noisier signal)
    author_articles = cfg.get("author_articles", [])
    if author_articles:
        author_views, author_found = _fetch_and_aggregate(author_articles, "author")
        if author_views:
            meta = json.dumps(
                {"articles": author_found, "source_api": "wikimedia", "type": "author"}
            )
            author_count = 0
            for d in sorted(author_views):
                execute_write(
                    UPSERT_SQL,
                    (
                        topic_id,
                        "wikipedia",
                        "author_page_views",
                        float(author_views[d]),
                        meta,
                        d,
                    ),
                )
                author_count += 1
            count += author_count
            logger.info(
                "Stored %d days of author pageview data for topic %d",
                author_count,
                topic_id,
            )

    if count == 0:
        logger.warning(
            "No pageview data for topic %d (%s)", topic_id, cfg.get("label", "?")
        )
    return count


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_ARTICLES,
        backfill_topic,
        "Backfill Wikipedia page views via Wikimedia REST API",
    )
