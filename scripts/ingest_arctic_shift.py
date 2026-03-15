import argparse
import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db.connection import execute_write

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "arctic_shift"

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

# --- Dedicated subs: ingest ALL posts (no keyword filter) ---
TOPIC_DEDICATED_SUBS = {
    636: ["heatedrivalry", "HeatedRivalryTVShow"],
    637: ["fourthwing", "EmpyreanSeries"],
    638: ["acotar"],
    639: ["thelastofus"],
    640: ["DaisyJonesAndTheSix"],
    641: ["queensgambit"],
    642: ["witcher", "netflixwitcher"],
    643: ["saltfatacidheat"],
    645: ["VirginRiverNetflix"],
    646: ["ColleenHoover"],
    647: ["BridgertonNetflix", "Bridgerton"],
}

# --- Broader subs: keyword-filtered mentions ---
TOPIC_BROADER = {
    636: {
        "keywords": ["heated rivalry", "rachel reid"],
        "subs": ["RomanceBooks", "MM_RomanceBooks"],
    },
    637: {
        "keywords": ["fourth wing", "rebecca yarros", "empyrean"],
        "subs": ["Fantasy", "RomanceBooks", "books", "suggestmeabook"],
    },
    638: {
        "keywords": ["acotar", "a court of thorns and roses", "sarah j maas"],
        "subs": ["Fantasy", "RomanceBooks", "books", "suggestmeabook"],
    },
    639: {
        "keywords": ["the last of us", "tlou"],
        "subs": ["gaming", "PS4", "PS5", "television"],
    },
    640: {
        "keywords": ["daisy jones", "taylor jenkins reid"],
        "subs": ["books", "suggestmeabook", "television"],
    },
    641: {
        "keywords": ["queens gambit", "queen's gambit", "walter tevis"],
        "subs": ["chess", "books", "netflix", "television"],
    },
    642: {
        "keywords": ["the witcher", "witcher", "geralt", "andrzej sapkowski"],
        "subs": ["gaming", "Fantasy", "books", "netflix", "television"],
    },
    643: {
        "keywords": ["salt fat acid heat", "samin nosrat"],
        "subs": ["Cooking", "cookbooks", "netflix", "television"],
    },
    644: {
        "keywords": ["the home edit", "clea shearer", "joanna teplin"],
        "subs": ["organization", "declutter", "netflix", "television"],
    },
    645: {
        "keywords": ["virgin river", "robyn carr"],
        "subs": ["RomanceBooks", "netflix", "television"],
    },
    646: {
        "keywords": ["it ends with us", "colleen hoover"],
        "subs": ["RomanceBooks", "books", "suggestmeabook", "booktok"],
    },
    647: {
        "keywords": ["bridgerton", "julia quinn"],
        "subs": ["RomanceBooks", "books", "netflix", "television"],
    },
}

TOPIC_NAMES = {
    636: "Heated Rivalry",
    637: "Fourth Wing",
    638: "ACOTAR",
    639: "The Last of Us",
    640: "Daisy Jones & The Six",
    641: "The Queen's Gambit",
    642: "The Witcher",
    643: "Salt Fat Acid Heat",
    644: "The Home Edit",
    645: "Virgin River",
    646: "It Ends With Us",
    647: "Bridgerton",
}


def find_file(subreddit: str, file_type: str = "posts") -> Path | None:
    if file_type == "posts":
        patterns = [
            "{name}_submissions",
            "r_{name}_posts",
            "{name}_posts",
            "r_{name}",
            "{name}",
        ]
    else:
        patterns = [
            "r_{name}_comments",
            "{name}_comments",
        ]
    for suffix in [".jsonl", ".zst", ".ndjson"]:
        for name in [subreddit, subreddit.lower()]:
            for pat in patterns:
                candidate = DATA_DIR / f"{pat.format(name=name)}{suffix}"
                if candidate.exists():
                    return candidate
    return None


def open_jsonl(path: Path):
    if path.suffix == ".zst":
        import io

        import zstandard as zstd

        with open(path, "rb") as fh:
            dctx = zstd.ZstdDecompressor()
            with dctx.stream_reader(fh) as reader:
                for line in io.TextIOWrapper(reader, encoding="utf-8"):
                    line = line.strip()
                    if line:
                        yield json.loads(line)
    else:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    yield json.loads(line)


def build_keyword_pattern(keywords: list[str]) -> re.Pattern:
    escaped = [re.escape(kw) for kw in keywords]
    return re.compile("|".join(escaped), re.IGNORECASE)


def post_matches(post: dict, pattern: re.Pattern) -> bool:
    title = post.get("title") or ""
    selftext = post.get("selftext") or ""
    return bool(pattern.search(title) or pattern.search(selftext))


def comment_matches(comment: dict, pattern: re.Pattern) -> bool:
    body = comment.get("body") or ""
    return bool(pattern.search(body))


def aggregate_daily_posts(posts_iter, keyword_pattern=None):
    daily = defaultdict(
        lambda: {"post_count": 0, "comment_sum": 0, "score_sum": 0, "subs": set()}
    )
    total = 0
    matched = 0

    for post in posts_iter:
        total += 1
        if keyword_pattern and not post_matches(post, keyword_pattern):
            continue
        created_utc = post.get("created_utc")
        if not created_utc:
            continue
        matched += 1
        dt = datetime.fromtimestamp(int(created_utc), tz=timezone.utc).date()
        day = daily[dt]
        day["post_count"] += 1
        day["comment_sum"] += int(post.get("num_comments", 0) or 0)
        day["score_sum"] += int(post.get("score", 0) or 0)
        day["subs"].add(post.get("subreddit", ""))

    return daily, total, matched


def aggregate_daily_comments(comments_iter, keyword_pattern=None):
    daily = defaultdict(lambda: {"comment_count": 0, "score_sum": 0, "subs": set()})
    total = 0
    matched = 0

    for comment in comments_iter:
        total += 1
        if keyword_pattern and not comment_matches(comment, keyword_pattern):
            continue
        created_utc = comment.get("created_utc")
        if not created_utc:
            continue
        matched += 1
        dt = datetime.fromtimestamp(int(created_utc), tz=timezone.utc).date()
        day = daily[dt]
        day["comment_count"] += 1
        day["score_sum"] += int(comment.get("score", 0) or 0)
        day["subs"].add(comment.get("subreddit", ""))

    return daily, total, matched


def store_metrics(topic_id: int, daily: dict, metric_prefix: str, meta_dict: dict):
    if not daily:
        return 0

    sorted_dates = sorted(daily.keys())
    min_date = sorted_dates[0]
    max_date = sorted_dates[-1]
    meta_json = json.dumps(meta_dict)

    rows_stored = 0
    current = min_date
    while current <= max_date:
        window_start = current - timedelta(days=6)
        window_posts = 0
        window_comments = 0
        window_score = 0
        window_subs = set()
        for d in range(7):
            check_date = window_start + timedelta(days=d)
            if check_date in daily:
                window_posts += daily[check_date]["post_count"]
                window_comments += daily[check_date]["comment_sum"]
                window_score += daily[check_date]["score_sum"]
                window_subs.update(daily[check_date].get("subs", set()))

        posts_per_day = round(window_posts / 7.0, 4)
        comments_per_post = (
            round(window_comments / window_posts, 4) if window_posts > 0 else 0.0
        )
        score_per_post = (
            round(window_score / window_posts, 4) if window_posts > 0 else 0.0
        )

        if metric_prefix == "dedicated_":
            metrics = [
                ("dedicated_posts_per_day", posts_per_day),
                ("dedicated_comments_per_post", comments_per_post),
                ("dedicated_score_per_post", score_per_post),
            ]
        else:
            metrics = [
                ("posts_per_day_avg", posts_per_day),
                ("comments_per_post_avg", comments_per_post),
            ]
            if window_subs:
                metrics.append(("community_count", float(len(window_subs))))

        for metric_name, metric_value in metrics:
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "reddit",
                    metric_name,
                    metric_value,
                    meta_json,
                    current,
                ),
            )

        rows_stored += len(metrics)
        current += timedelta(days=1)

    return rows_stored


def store_comment_metrics(
    topic_id: int, daily: dict, metric_prefix: str, meta_dict: dict
):
    if not daily:
        return 0

    sorted_dates = sorted(daily.keys())
    min_date = sorted_dates[0]
    max_date = sorted_dates[-1]
    meta_json = json.dumps(meta_dict)

    rows_stored = 0
    current = min_date
    while current <= max_date:
        window_start = current - timedelta(days=6)
        window_comments = 0
        window_score = 0
        for d in range(7):
            check_date = window_start + timedelta(days=d)
            if check_date in daily:
                window_comments += daily[check_date]["comment_count"]
                window_score += daily[check_date]["score_sum"]

        comments_per_day = round(window_comments / 7.0, 4)
        score_per_comment = (
            round(window_score / window_comments, 4) if window_comments > 0 else 0.0
        )

        for metric_name, metric_value in [
            (f"{metric_prefix}comments_per_day", comments_per_day),
            (f"{metric_prefix}comment_score_avg", score_per_comment),
        ]:
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "reddit",
                    metric_name,
                    metric_value,
                    meta_json,
                    current,
                ),
            )

        rows_stored += 2
        current += timedelta(days=1)

    return rows_stored


def ingest_dedicated(topic_id: int, subs: list[str]):
    post_files = []
    comment_files = []
    for sub in subs:
        f = find_file(sub, "posts")
        if f:
            post_files.append(f)
        f = find_file(sub, "comments")
        if f:
            comment_files.append(f)

    if not post_files and not comment_files:
        return 0, subs

    rows = 0

    # Posts
    if post_files:
        daily = defaultdict(
            lambda: {"post_count": 0, "comment_sum": 0, "score_sum": 0, "subs": set()}
        )
        total_posts = 0
        for fpath in post_files:
            logger.info("  [dedicated] Reading %s ...", fpath.name)
            file_daily, _total, matched = aggregate_daily_posts(open_jsonl(fpath))
            total_posts += matched
            for dt, vals in file_daily.items():
                daily[dt]["post_count"] += vals["post_count"]
                daily[dt]["comment_sum"] += vals["comment_sum"]
                daily[dt]["score_sum"] += vals["score_sum"]
                daily[dt]["subs"].update(vals["subs"])
            logger.info("    %d posts", matched)

        if daily:
            sorted_dates = sorted(daily.keys())
            logger.info(
                "  [dedicated] %d posts, %s to %s",
                total_posts,
                sorted_dates[0],
                sorted_dates[-1],
            )
            meta = {
                "subreddits": subs,
                "source_files": [f.name for f in post_files],
                "arctic_shift": True,
                "total_posts": total_posts,
            }
            rows += store_metrics(topic_id, daily, "dedicated_", meta)

    # Comments
    if comment_files:
        daily_c = defaultdict(
            lambda: {"comment_count": 0, "score_sum": 0, "subs": set()}
        )
        total_comments = 0
        for fpath in comment_files:
            logger.info("  [dedicated comments] Reading %s ...", fpath.name)
            file_daily, _total, matched = aggregate_daily_comments(open_jsonl(fpath))
            total_comments += matched
            for dt, vals in file_daily.items():
                daily_c[dt]["comment_count"] += vals["comment_count"]
                daily_c[dt]["score_sum"] += vals["score_sum"]
                daily_c[dt]["subs"].update(vals["subs"])
            logger.info("    %d comments", matched)

        if daily_c:
            sorted_dates = sorted(daily_c.keys())
            logger.info(
                "  [dedicated comments] %d comments, %s to %s",
                total_comments,
                sorted_dates[0],
                sorted_dates[-1],
            )
            meta = {
                "subreddits": subs,
                "source_files": [f.name for f in comment_files],
                "arctic_shift": True,
                "total_comments": total_comments,
            }
            rows += store_comment_metrics(topic_id, daily_c, "dedicated_", meta)

    missing = [
        s for s in subs if not find_file(s, "posts") and not find_file(s, "comments")
    ]
    return rows, missing


def ingest_broader(topic_id: int, keywords: list[str], subs: list[str]):
    pattern = build_keyword_pattern(keywords)
    post_files = []
    comment_files = []
    for sub in subs:
        f = find_file(sub, "posts")
        if f:
            post_files.append((sub, f))
        f = find_file(sub, "comments")
        if f:
            comment_files.append((sub, f))

    if not post_files and not comment_files:
        return 0, subs

    rows = 0

    # Posts (keyword-filtered)
    if post_files:
        daily = defaultdict(
            lambda: {"post_count": 0, "comment_sum": 0, "score_sum": 0, "subs": set()}
        )
        total_scanned = 0
        total_matched = 0
        for _sub_name, fpath in post_files:
            logger.info(
                "  [broader posts] Scanning %s for %s ...", fpath.name, keywords
            )
            file_daily, scanned, matched = aggregate_daily_posts(
                open_jsonl(fpath), pattern
            )
            total_scanned += scanned
            total_matched += matched
            for dt, vals in file_daily.items():
                daily[dt]["post_count"] += vals["post_count"]
                daily[dt]["comment_sum"] += vals["comment_sum"]
                daily[dt]["score_sum"] += vals["score_sum"]
                daily[dt]["subs"].update(vals["subs"])
            logger.info("    %d/%d posts matched", matched, scanned)

        if daily:
            sorted_dates = sorted(daily.keys())
            logger.info(
                "  [broader posts] %d matches out of %d scanned, %s to %s",
                total_matched,
                total_scanned,
                sorted_dates[0],
                sorted_dates[-1],
            )
            meta = {
                "subreddits": [s for s, _ in post_files],
                "keywords": keywords,
                "source_files": [f.name for _, f in post_files],
                "arctic_shift": True,
                "total_scanned": total_scanned,
                "total_matched": total_matched,
            }
            rows += store_metrics(topic_id, daily, "", meta)

    # Comments (keyword-filtered) -- this is where most recommendation mentions live
    if comment_files:
        daily_c = defaultdict(
            lambda: {"comment_count": 0, "score_sum": 0, "subs": set()}
        )
        total_scanned = 0
        total_matched = 0
        for _sub_name, fpath in comment_files:
            logger.info(
                "  [broader comments] Scanning %s for %s ...", fpath.name, keywords
            )
            file_daily, scanned, matched = aggregate_daily_comments(
                open_jsonl(fpath), pattern
            )
            total_scanned += scanned
            total_matched += matched
            for dt, vals in file_daily.items():
                daily_c[dt]["comment_count"] += vals["comment_count"]
                daily_c[dt]["score_sum"] += vals["score_sum"]
                daily_c[dt]["subs"].update(vals["subs"])
            logger.info("    %d/%d comments matched", matched, scanned)

        if daily_c:
            sorted_dates = sorted(daily_c.keys())
            logger.info(
                "  [broader comments] %d matches out of %d scanned, %s to %s",
                total_matched,
                total_scanned,
                sorted_dates[0],
                sorted_dates[-1],
            )
            meta = {
                "subreddits": [s for s, _ in comment_files],
                "keywords": keywords,
                "source_files": [f.name for _, f in comment_files],
                "arctic_shift": True,
                "total_scanned": total_scanned,
                "total_matched": total_matched,
            }
            rows += store_comment_metrics(topic_id, daily_c, "broader_", meta)

    missing = [
        s for s in subs if not find_file(s, "posts") and not find_file(s, "comments")
    ]
    return rows, missing


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Ingest Arctic Shift Reddit JSONL dumps into signal_snapshot"
    )
    parser.add_argument("--topic-id", type=int, help="Single topic ID")
    parser.add_argument("--all", action="store_true", help="All 11 backtest topics")
    parser.add_argument(
        "--dedicated-only", action="store_true", help="Only ingest dedicated subs"
    )
    parser.add_argument(
        "--broader-only", action="store_true", help="Only ingest broader mention subs"
    )
    args = parser.parse_args()

    if not args.topic_id and not args.all:
        parser.error("Provide --topic-id or --all")

    topic_ids = list(TOPIC_DEDICATED_SUBS.keys()) if args.all else [args.topic_id]
    do_dedicated = not args.broader_only
    do_broader = not args.dedicated_only
    grand_total = 0

    for tid in topic_ids:
        name = TOPIC_NAMES.get(tid, str(tid))
        print(f"\n{'=' * 50}")
        print(f"{name} (topic {tid})")
        print(f"{'=' * 50}")

        if do_dedicated and tid in TOPIC_DEDICATED_SUBS:
            subs = TOPIC_DEDICATED_SUBS[tid]
            rows, missing = ingest_dedicated(tid, subs)
            if rows:
                print(f"  Dedicated: {rows} rows stored")
            elif missing:
                print(f"  Dedicated: SKIPPED -- need files for: {missing}")
                for s in missing:
                    print(f"    {DATA_DIR}/{s}_submissions.jsonl")
            grand_total += rows

        if do_broader and tid in TOPIC_BROADER:
            cfg = TOPIC_BROADER[tid]
            rows, missing = ingest_broader(tid, cfg["keywords"], cfg["subs"])
            if rows:
                print(f"  Broader:   {rows} rows stored")
            elif missing:
                print(f"  Broader:   SKIPPED -- need files for: {missing}")
                for s in missing:
                    print(f"    {DATA_DIR}/{s}_submissions.jsonl")
            grand_total += rows

    print(f"\nDone. Total rows stored: {grand_total}")
