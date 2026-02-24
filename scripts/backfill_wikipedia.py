import argparse
import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime
from urllib.parse import quote

import requests

from db.connection import execute_write

logger = logging.getLogger(__name__)

UPSERT_SQL = """
    INSERT INTO signal_snapshot
        (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
    VALUES (%s, %s, %s, %s, %s::jsonb, %s)
    ON CONFLICT (topic_id, source, metric_name, snapshot_date)
    DO UPDATE SET
        metric_value = EXCLUDED.metric_value,
        metadata     = EXCLUDED.metadata,
        captured_at  = NOW()
"""

WIKI_API = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/all-agents/{article}/daily/{start}/{end}"
HEADERS = {"User-Agent": "audience-intelligence/1.0 (research project; github.com/audience-intelligence)"}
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
        "articles": ["The Witcher", "The Witcher (video game series)", "The Witcher (TV series)"],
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


def backfill_topic(topic_id, cfg):
    daily_views = defaultdict(int)
    articles_found = []

    for article in cfg["articles"]:
        logger.info("Fetching pageviews for '%s'", article)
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

    if not daily_views:
        logger.warning("No pageview data for topic %d (%s)", topic_id, cfg["label"])
        return 0

    meta = json.dumps({"articles": articles_found, "source_api": "wikimedia"})
    count = 0
    for d in sorted(daily_views):
        execute_write(UPSERT_SQL, (
            topic_id, "wikipedia", "page_views",
            float(daily_views[d]), meta, d,
        ))
        count += 1

    logger.info("Stored %d days of pageview data for topic %d (%s)",
                count, topic_id, cfg["label"])
    return count


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(description="Backfill Wikipedia page views via Wikimedia REST API")
    parser.add_argument("--topic-id", type=int, help="Single topic ID")
    parser.add_argument("--all", action="store_true", help="All 5 backtest topics")
    parser.add_argument("--config-json", type=str, help="JSON config override (e.g. from source_config)")
    args = parser.parse_args()

    if not args.topic_id and not args.all:
        parser.error("Provide --topic-id or --all")

    if args.config_json:
        cfg = json.loads(args.config_json)
        if "label" not in cfg:
            cfg["label"] = f"Topic {args.topic_id}"
        targets = {args.topic_id: cfg}
    elif args.all:
        targets = TOPIC_ARTICLES
    else:
        targets = {args.topic_id: TOPIC_ARTICLES[args.topic_id]}
    total = 0

    for tid, cfg in targets.items():
        print(f"\n--- {cfg['label']} (topic {tid}) ---")
        count = backfill_topic(tid, cfg)
        print(f"  Stored {count} days of pageview data")
        total += count

    print(f"\nDone. Stored {total} total data points across {len(targets)} topics.")
