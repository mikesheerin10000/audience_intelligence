import json
import logging
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from config.settings import ENSEMBLEDATA_API_TOKEN, OPENROUTER_API_KEY  # noqa: E402

logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

SERPAPI_KEY = None
try:
    from config.settings import SERPAPI_KEY  # noqa: F811
except ImportError:
    pass

TEST_CASES = [
    ("Fourth Wing", "Rebecca Yarros"),
    ("The Tenant", "Freida McFadden"),
    (
        "Miles High: A Motorcycle Club Romance (The Grimm Tales of Smoky Vale Book 4)",
        "Gianni Holmes",
    ),
]

SOURCES = [
    {
        "name": "google_trends",
        "keys": {"SERPAPI_KEY": SERPAPI_KEY},
        "fn": lambda title, author: __import__(
            "engine.corroboration", fromlist=["corroborate_google_trends"]
        ).corroborate_google_trends(title, author),
    },
    {
        "name": "wikipedia",
        "keys": {},
        "fn": lambda title, author: __import__(
            "engine.corroboration", fromlist=["corroborate_wikipedia"]
        ).corroborate_wikipedia(title, author),
    },
    {
        "name": "reddit",
        "keys": {},
        "fn": lambda title, author: __import__(
            "engine.corroboration", fromlist=["corroborate_reddit"]
        ).corroborate_reddit(title, author),
    },
    {
        "name": "tiktok",
        "keys": {"ENSEMBLEDATA_API_TOKEN": ENSEMBLEDATA_API_TOKEN},
        "fn": lambda title, author: __import__(
            "engine.corroboration", fromlist=["_corroborate_tiktok"]
        )._corroborate_tiktok(title, author),
    },
    {
        "name": "instagram",
        "keys": {
            "ENSEMBLEDATA_API_TOKEN": ENSEMBLEDATA_API_TOKEN,
        },
        "fn": lambda title, author: __import__(
            "engine.corroboration", fromlist=["corroborate_instagram_for_book"]
        ).corroborate_instagram_for_book(None, title, author),
    },
    {
        "name": "youtube",
        "keys": {"ENSEMBLEDATA_API_TOKEN": ENSEMBLEDATA_API_TOKEN},
        "fn": lambda title, author: __import__(
            "engine.corroboration", fromlist=["corroborate_youtube"]
        ).corroborate_youtube(title, author),
    },
    {
        "name": "web_intel",
        "keys": {"OPENROUTER_API_KEY": OPENROUTER_API_KEY},
        "fn": lambda title, author: __import__(
            "engine.corroboration", fromlist=["corroborate_web_intel"]
        ).corroborate_web_intel(title, author),
    },
]


def _truncate(obj, max_len=120):
    s = json.dumps(obj, default=str)
    return s if len(s) <= max_len else s[:max_len] + "..."


def main():
    passed = 0
    failed = 0
    skipped = 0

    for title, author in TEST_CASES:
        print(f"\nValidating corroboration sources with: {title} by {author}\n")
        print(f"{'Source':<16} {'Keys':<30} {'Status':<8} {'Result'}")
        print("-" * 100)

        for source in SOURCES:
            name = source["name"]
            keys = source["keys"]

            missing = [k for k, v in keys.items() if not v]
            if missing:
                key_str = ", ".join(f"{k}=no" for k in keys)
                print(
                    f"{name:<16} {key_str:<30} {'SKIP':<8} (missing {', '.join(missing)})"
                )
                skipped += 1
                continue

            key_str = ", ".join(f"{k}=yes" for k in keys) if keys else "(no key needed)"

            start = time.time()
            try:
                result = source["fn"](title, author)
                elapsed = time.time() - start

                if result is None:
                    print(
                        f"{name:<16} {key_str:<30} {'EMPTY':<8} returned None ({elapsed:.1f}s)"
                    )
                    failed += 1
                elif isinstance(result, dict) and result.get("status") == "error":
                    print(
                        f"{name:<16} {key_str:<30} {'FAIL':<8} {_truncate(result)} ({elapsed:.1f}s)"
                    )
                    failed += 1
                else:
                    print(
                        f"{name:<16} {key_str:<30} {'PASS':<8} {_truncate(result)} ({elapsed:.1f}s)"
                    )
                    passed += 1
            except Exception as e:
                elapsed = time.time() - start
                print(
                    f"{name:<16} {key_str:<30} {'FAIL':<8} {type(e).__name__}: {e} ({elapsed:.1f}s)"
                )
                failed += 1

    print()
    print(f"Results: {passed} passed, {failed} failed, {skipped} skipped")
    sys.exit(1 if failed > 0 else 0)


if __name__ == "__main__":
    main()
