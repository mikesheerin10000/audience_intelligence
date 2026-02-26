import os
import subprocess
import sys
import tempfile
from datetime import date

import streamlit as st

from db.connection import execute_query, execute_write

st.title("Operations")
st.caption("Scan Kindle bestseller lists for organic spikes, "
           "then corroborate with cross-platform signals and backfill historical data.")


def run_command(cmd: list[str], label: str, filter_fn=None):
    with st.status(label, expanded=True) as status:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
        for line in proc.stdout:
            line = line.rstrip()
            if filter_fn is None or filter_fn(line):
                st.text(line.split("] ", 1)[-1] if "] " in line else line)
        proc.wait()
        if proc.returncode == 0:
            status.update(label=f"{label} -- done", state="complete")
            st.toast(f"{label} complete.")
        else:
            status.update(label=f"{label} -- errors", state="error")
            st.toast(f"{label} failed.", icon="⚠️")
    return proc.returncode


@st.cache_data(ttl=300)
def get_topics():
    rows = execute_query(
        "SELECT id, display_name FROM topic ORDER BY display_name"
    )
    return {r["display_name"]: r["id"] for r in rows}


@st.cache_data(ttl=300)
def get_kindle_categories():
    rows = execute_query(
        "SELECT id, category_name, amazon_node_id FROM kindle_category "
        "WHERE tracked = TRUE ORDER BY category_name"
    )
    return rows


def get_all_kindle_categories():
    return execute_query(
        """
        SELECT id, amazon_node_id, category_name, parent_path, tracked
        FROM kindle_category
        ORDER BY tracked DESC, parent_path NULLS LAST, category_name ASC
        """
    )


def set_categories_tracked(category_ids, tracked: bool):
    if not category_ids:
        return
    execute_write(
        "UPDATE kindle_category SET tracked = %s WHERE id = ANY(%s)",
        [tracked, category_ids],
    )


def get_category_stats():
    return execute_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id, kc.tracked,
               COUNT(DISTINCT kr.book_id) as books_tracked,
               COUNT(DISTINCT CASE WHEN kr.snapshot_date >= CURRENT_DATE - INTERVAL '7 days'
                     THEN kr.book_id END) as books_recent,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data,
               MIN(kr.snapshot_date) as first_scan,
               MAX(kr.snapshot_date) as last_scan
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.tracked DESC, kc.category_name
        """,
    )


tab_pipeline, tab_backfills, tab_admin = st.tabs(
    ["Daily Pipeline", "Backfills", "Admin"]
)

# ── Tab 1: Daily Pipeline ──────────────────────────────────────────────

with tab_pipeline:
    st.info(
        "The daily pipeline does two things: **discover** new books spiking in Kindle "
        "bestseller lists, and **score** all tracked topics by measuring their signals "
        "across platforms. Run this once per day. "
        "Use **Quick** to skip discovery and only re-measure + re-score existing topics."
    )

    # Show what the pipeline will process
    topics = get_topics()
    active_topics = execute_query(
        "SELECT id, display_name, status FROM topic "
        "WHERE status IN ('active', 'watching') ORDER BY display_name"
    )

    with st.expander(f"What will be processed ({len(active_topics)} topics)", expanded=False):
        st.markdown(
            "A **topic** is a book or IP being tracked across platforms. "
            "The primary discovery source is **Kindle**: we scan bestseller subcategories "
            "for organic BSR spikes (books rising in rank without price drops). "
            "Promising spikes get promoted to topics, then corroborated with signals from "
            "Google Trends, Reddit, Wikipedia, AO3, Goodreads, YouTube, and Tumblr."
        )

        st.markdown("---")

        st.markdown("**Tracked topics** (status = active or watching):")
        if active_topics:
            topic_list = ", ".join(
                f"{t['display_name']} (#{t['id']})" for t in active_topics
            )
            st.markdown(topic_list)
        else:
            st.warning(
                "No active topics. Run the full pipeline to scan Kindle categories, "
                "or create a topic manually from Kindle Discovery."
            )

        st.markdown("---")
        st.markdown("**How topics get added:**")
        st.markdown(
            "1. **Kindle Discovery** (primary) -- the pipeline scans Kindle bestseller "
            "categories via Keepa for organic BSR spikes. Results appear on the "
            "Kindle Discovery page. Click **Track** to start tracking.\n"
            "2. **Manually** -- go to **Kindle Discovery** > **Create New Topic**, then click "
            "**Set Up & Investigate** on the Topic Detail page to auto-detect sources.\n"
            "3. **Google Trends / Reddit** (supplementary) -- the full pipeline also scans "
            "trending searches and Reddit meta-subs for rising content. These appear in "
            "Kindle Discovery (Other discoveries) and the Daily Brief inbox."
        )

        st.markdown("---")
        st.markdown("**Discovery scan targets** (full pipeline only):")
        from config.categories import TREND_CATEGORIES, META_SUBREDDITS
        categories = get_kindle_categories()
        if categories:
            kindle_cats = ", ".join(c["category_name"] for c in categories)
            st.markdown(f"- **Kindle**: {len(categories)} tracked categories -- {kindle_cats}")
        else:
            st.markdown("- **Kindle**: no tracked categories (run Seed Categories in Admin tab)")
        gt_cats = ", ".join(c.replace("_", " ").title() for c in TREND_CATEGORIES)
        st.markdown(f"- **Google Trends**: {len(TREND_CATEGORIES)} categories -- {gt_cats}")
        st.markdown(f"- **Reddit**: {len(META_SUBREDDITS)} meta-subreddits -- {', '.join(f'r/{s}' for s in META_SUBREDDITS)}")

    run_date = st.date_input("Date", value=date.today())
    date_str = run_date.strftime("%Y-%m-%d")

    c1, c2 = st.columns(2)
    with c1:
        if st.button("Run Full Pipeline", use_container_width=True):
            run_command(
                [sys.executable, "-m", "jobs.daily_discovery", "--date", date_str],
                "Full Pipeline",
            )
    with c2:
        if st.button("Quick (measure + score only)", use_container_width=True):
            run_command(
                [sys.executable, "-m", "jobs.daily_discovery", "--quick", "--date", date_str],
                "Quick Pipeline",
            )

# ── Tab 2: Backfills ───────────────────────────────────────────────────

SIMPLE_SOURCES = ["wikipedia", "ao3", "goodreads", "tumblr", "youtube", "keepa"]
SOURCES_NEEDING_KEYS = {
    "keepa": "KEEPA_API_KEY",
    "tumblr": "TUMBLR_API_KEY",
    "youtube": "YOUTUBE_API_KEY",
}

with tab_backfills:
    st.info(
        "Backfills pull historical data for sources that the daily pipeline "
        "doesn't cover (Wikipedia, AO3, etc.) or that need manual keyword "
        "configuration (Google Trends, Reddit). Run these when onboarding a "
        "new topic or filling gaps in existing data."
    )

    missing_keys = [
        f"`{env}` ({src})"
        for src, env in SOURCES_NEEDING_KEYS.items()
        if not os.environ.get(env)
    ]
    if missing_keys:
        st.warning("Missing API keys: " + ", ".join(missing_keys)
                    + ". Those sources will fail until set.")

    # ── Simple sources (no extra config needed) ────────────────────────

    st.subheader("Standard Sources")
    st.caption(
        "These sources are pre-configured per topic. Pick a scope and click to run."
    )

    topics = get_topics()

    mode = st.radio("Scope", ["All topics", "Single topic"], horizontal=True, key="src_mode")
    topic_arg = []
    if mode == "Single topic":
        selected = st.selectbox("Topic", list(topics.keys()), key="src_topic")
        if selected:
            topic_arg = ["--topic-id", str(topics[selected])]

    def _source_cmd(source):
        base = [sys.executable, "-m", f"scripts.backfill_{source}"]
        if topic_arg:
            return base + topic_arg
        return base + ["--all"]

    rows = [SIMPLE_SOURCES[i:i+3] for i in range(0, len(SIMPLE_SOURCES), 3)]
    for row in rows:
        cols = st.columns(3)
        for col, src in zip(cols, row):
            with col:
                if st.button(src.title(), key=f"bf_{src}", use_container_width=True):
                    run_command(_source_cmd(src), f"Backfill {src.title()}")

    if st.button("Run All Standard Sources", use_container_width=True):
        for src in SIMPLE_SOURCES:
            rc = run_command(_source_cmd(src), f"Backfill {src.title()}")
            if rc != 0:
                st.error(f"Stopped at {src} due to errors.")
                break

    st.divider()

    # ── Google Trends (needs keywords) ─────────────────────────────────

    st.subheader("Google Trends")
    st.caption(
        "Requires manual keywords because pytrends searches by exact query string. "
        "Enter the search terms people would type into Google."
    )

    gt_topic = st.selectbox("Topic", list(topics.keys()), key="gt_topic")
    gt_keywords = st.text_input(
        "Keywords (comma-separated)",
        placeholder='e.g. "fourth wing", "rebecca yarros"',
        key="gt_kw",
    )
    gt_rescore = st.checkbox("Rescore after backfill", value=True, key="gt_rescore")

    if st.button("Backfill Google Trends", use_container_width=True):
        kws = [k.strip() for k in gt_keywords.split(",") if k.strip()]
        if not kws:
            st.error("Enter at least one keyword.")
        else:
            cmd = [sys.executable, "-m", "scripts.backfill_google_trends",
                   "--topic-id", str(topics[gt_topic]),
                   "--keywords"] + kws
            if gt_rescore:
                cmd.append("--rescore")
            run_command(cmd, "Google Trends Backfill")

    st.divider()

    # ── Reddit Mentions (needs keywords + subreddits) ──────────────────

    st.subheader("Reddit Mentions")
    st.caption(
        "Searches broader subreddits for topic mentions. "
        "Requires keywords (search queries) and target subreddits."
    )

    rd_topic = st.selectbox("Topic", list(topics.keys()), key="rd_topic")
    rd_keywords = st.text_input(
        "Keywords (comma-separated)",
        placeholder='e.g. "heated rivalry", "rachel reid"',
        key="rd_kw",
    )
    rd_subs = st.text_input(
        "Subreddits (space-separated)",
        placeholder="e.g. RomanceBooks MM_RomanceBooks",
        key="rd_subs",
    )
    rd_rescore = st.checkbox("Rescore after backfill", value=True, key="rd_rescore")

    if st.button("Backfill Reddit Mentions", use_container_width=True):
        kws = [k.strip() for k in rd_keywords.split(",") if k.strip()]
        subs = rd_subs.split()
        if not kws:
            st.error("Enter at least one keyword.")
        elif not subs:
            st.error("Enter at least one subreddit.")
        else:
            cmd = [sys.executable, "-m", "scripts.backfill_reddit_mentions",
                   "--topic-id", str(topics[rd_topic]),
                   "--keywords"] + kws + ["--subreddits"] + subs
            if rd_rescore:
                cmd.append("--rescore")
            run_command(cmd, "Reddit Mentions Backfill")

    st.divider()

    # ── Kindle Category Scan ───────────────────────────────────────────

    st.subheader("Kindle Category Scan")
    st.caption(
        "Scans Kindle bestseller lists via Keepa to find trending books. "
        "Requires KEEPA_API_KEY."
    )

    categories = get_kindle_categories()
    cat_options = {r["category_name"]: r["id"] for r in categories}

    scan_mode = st.radio("Scope", ["All tracked", "Single category"],
                         horizontal=True, key="kindle_scan_mode")
    scan_cat_id = None
    if scan_mode == "Single category" and cat_options:
        cat_name = st.selectbox("Category", list(cat_options.keys()), key="scan_cat")
        if cat_name:
            scan_cat_id = cat_options[cat_name]

    scan_top_n = st.number_input("Top N books per category", value=50,
                                 min_value=1, max_value=500, key="scan_topn")

    if st.button("Scan Kindle Categories", use_container_width=True):
        cmd = [sys.executable, "-m", "scripts.scan_kindle_categories"]
        if scan_cat_id:
            cmd += ["--category-id", str(scan_cat_id)]
        else:
            cmd.append("--all")
        cmd += ["--top-n", str(scan_top_n)]
        run_command(cmd, "Kindle Category Scan")

# ── Tab 3: Admin ────────────────────────────────────────────────────────

with tab_admin:
    st.subheader("Kindle Categories")
    st.caption("Admin tools for category tracking, warm-up backfills, and spike detection.")

    with st.expander("How this works", expanded=False):
        st.markdown(
            """
```text
Track categories → scan bestsellers (daily or warm-up) → kindle_ranking
                                              |
                                              v
                                       detect spikes → kindle_bsr_alert
                                              |
                                              v
                                   Kindle Discovery inbox + Daily Brief inbox
```"""
        )

    all_cats = get_all_kindle_categories()
    tracked = [c for c in all_cats if c.get("tracked")]
    untracked = [c for c in all_cats if not c.get("tracked")]

    def _cat_label(c):
        parent = c.get("parent_path") or "Other"
        node = c.get("amazon_node_id") or ""
        return f"{parent} · {c['category_name']} ({node})"

    col_track, col_untrack = st.columns(2)
    with col_track:
        to_track = st.multiselect(
            "Add tracked categories",
            options=[int(c["id"]) for c in untracked],
            format_func=lambda cid: _cat_label(next(x for x in untracked if int(x["id"]) == int(cid))),
            key="ops_kindle_track_categories",
        )
        if st.button("Track selected", use_container_width=True, disabled=not bool(to_track)):
            set_categories_tracked([int(x) for x in to_track], True)
            st.rerun()

    with col_untrack:
        to_untrack = st.multiselect(
            "Stop tracking categories",
            options=[int(c["id"]) for c in tracked],
            format_func=lambda cid: _cat_label(next(x for x in tracked if int(x["id"]) == int(cid))),
            key="ops_kindle_untrack_categories",
        )
        if st.button("Untrack selected", use_container_width=True, disabled=not bool(to_untrack)):
            set_categories_tracked([int(x) for x in to_untrack], False)
            st.rerun()

    with st.expander("Warm up history (recommended)", expanded=False):
        st.caption(
            "Backfills Kindle ranking history for the *current* top-N books in each category (via Keepa). "
            "This is what gives you enough history for spike detection."
        )
        if not os.environ.get("KEEPA_API_KEY"):
            st.warning("Missing `KEEPA_API_KEY` — warm-up will fail until it’s set.")

        warm_col1, warm_col2, warm_col3 = st.columns([2, 1, 1])
        with warm_col1:
            warm_categories = st.multiselect(
                "Categories to warm up",
                options=[int(c["id"]) for c in tracked],
                default=[int(c["id"]) for c in tracked][:3],
                format_func=lambda cid: _cat_label(next(x for x in tracked if int(x["id"]) == int(cid))),
                key="ops_kindle_warmup_categories",
            )
        with warm_col2:
            warm_top_n = st.number_input("Top N", min_value=10, max_value=200, value=50, step=10, key="ops_kindle_warm_topn")
        with warm_col3:
            warm_run = st.button("Warm up now", type="primary", use_container_width=True, disabled=not bool(warm_categories))

        if warm_run:
            for cid in warm_categories:
                run_command(
                    [sys.executable, "-m", "scripts.scan_kindle_categories", "--category-id", str(cid), "--top-n", str(int(warm_top_n))],
                    f"Warm up: {next(x['category_name'] for x in tracked if int(x['id']) == int(cid))}",
                    filter_fn=lambda line: ("history rows" in line) or ("Scanning category" in line) or ("complete" in line) or ("Done." in line) or ("Failed" in line) or ("Tokens remaining" in line),
                )
            st.rerun()

    with st.expander("Generate BSR alerts", expanded=False):
        st.caption("Runs the spike detector on existing `kindle_ranking` data and writes `kindle_bsr_alert` rows.")
        det_col1, det_col2, det_col3 = st.columns([2, 1, 1])
        with det_col1:
            detect_categories = st.multiselect(
                "Categories to detect",
                options=[int(c["id"]) for c in tracked],
                default=[int(c["id"]) for c in tracked],
                format_func=lambda cid: _cat_label(next(x for x in tracked if int(x["id"]) == int(cid))),
                key="ops_kindle_detect_categories",
            )
        with det_col2:
            corroborate = st.toggle("Corroborate", value=False, help="Adds web corroboration (slower + external calls).", key="ops_kindle_detect_corroborate")
        with det_col3:
            detect_run = st.button("Detect spikes", use_container_width=True, disabled=not bool(detect_categories))

        if detect_run:
            cmd = [sys.executable, "-m", "scripts.detect_kindle_spikes"]
            for cid in detect_categories:
                cmd += ["--category-id", str(cid)]
            if not corroborate:
                cmd.append("--no-corroborate")
            run_command(
                cmd,
                "Detecting Kindle BSR spikes",
                filter_fn=lambda line: ("Detected" in line) or ("Running" in line) or ("Stored" in line) or ("ERROR" in line) or ("WARNING" in line),
            )
            st.rerun()

    with st.expander("Category coverage", expanded=False):
        stats = get_category_stats()
        if stats:
            import pandas as pd
            rows = []
            for c in stats:
                rows.append(
                    {
                        "Tracked": bool(c.get("tracked", False)) if "tracked" in c else None,
                        "Category": c["category_name"],
                        "Node ID": c["amazon_node_id"],
                        "History days": int(c["days_with_data"] or 0),
                        "Books Tracked": c["books_tracked"],
                        "Active (7d)": c["books_recent"],
                        "First Scan": str(c["first_scan"]) if c["first_scan"] else "—",
                        "Last Scan": str(c["last_scan"]) if c["last_scan"] else "never",
                    }
                )
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.info("No kindle_category rows found.")

    st.divider()

    st.subheader("Database")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("Run Migrations", use_container_width=True,
                      help="Apply all pending SQL migrations from db/migrations/"):
            run_command(
                ["bash", "-c",
                 'set -euo pipefail; for f in db/migrations/*.sql; do '
                 'echo "Applying $f ..."; '
                 'psql postgresql://fandom:fandom@localhost:5432/fandom_radar < "$f"; '
                 'done; echo "All migrations applied."'],
                "Migrations",
            )
    with c2:
        if st.button("Seed Categories", use_container_width=True,
                      help="Load default Kindle categories and genre mappings"):
            run_command(
                [sys.executable, "-m", "scripts.seed_categories"],
                "Seed Categories",
            )

    st.divider()

    st.subheader("Tests")
    if st.button("Run Tests", use_container_width=True):
        run_command(
            [sys.executable, "-m", "pytest", "tests/", "-v"],
            "Tests",
        )

    st.divider()

    st.subheader("Arctic Shift Ingest")
    st.caption("Bulk-load historical Reddit data from Arctic Shift JSONL dumps.")
    a1, a2, a3 = st.columns(3)
    with a1:
        if st.button("All", key="arctic_all", use_container_width=True):
            run_command(
                [sys.executable, "-m", "scripts.ingest_arctic_shift", "--all"],
                "Arctic Shift (All)",
            )
    with a2:
        if st.button("Dedicated Only", key="arctic_ded", use_container_width=True):
            run_command(
                [sys.executable, "-m", "scripts.ingest_arctic_shift", "--all", "--dedicated-only"],
                "Arctic Shift (Dedicated)",
            )
    with a3:
        if st.button("Broader Only", key="arctic_broad", use_container_width=True):
            run_command(
                [sys.executable, "-m", "scripts.ingest_arctic_shift", "--all", "--broader-only"],
                "Arctic Shift (Broader)",
            )

    st.divider()

    st.subheader("Arctic Shift Download (from cURL)")
    st.caption(
        "Paste a cURL command copied from the Arctic Shift download tool. "
        "This saves the file into `data/arctic_shift` so it can be ingested."
    )

    curl_text = st.text_area(
        "cURL command",
        height=180,
        placeholder="curl 'https://arctic-shift.photon-reddit.com/...' -H '...' --data-raw '...'",
        key="arctic_curl_text",
    )
    out_name = st.text_input(
        "Output filename (optional)",
        placeholder="e.g. RomanceBooks_posts_2024-01-01_2024-12-31.jsonl",
        key="arctic_curl_out",
    )
    ingest_mode = st.selectbox(
        "After download, ingest",
        ["Skip ingest", "All topics", "Dedicated only", "Broader only"],
        index=0,
        key="arctic_curl_ingest",
    )

    if st.button("Download from cURL", use_container_width=True, key="arctic_curl_download"):
        if not curl_text.strip():
            st.error("Paste the cURL command first.")
        else:
            curl_file = None
            try:
                with tempfile.NamedTemporaryFile(delete=False, suffix=".curl", mode="w", encoding="utf-8") as fh:
                    fh.write(curl_text.strip())
                    curl_file = fh.name
                cmd = [sys.executable, "-m", "scripts.arctic_shift_download", "--curl-file", curl_file]
                if out_name.strip():
                    cmd += ["--out", out_name.strip()]
                rc = run_command(cmd, "Arctic Shift Download")
                if rc == 0 and ingest_mode != "Skip ingest":
                    ingest_cmd = [sys.executable, "-m", "scripts.ingest_arctic_shift", "--all"]
                    if ingest_mode == "Dedicated only":
                        ingest_cmd.append("--dedicated-only")
                    elif ingest_mode == "Broader only":
                        ingest_cmd.append("--broader-only")
                    run_command(ingest_cmd, f"Arctic Shift Ingest ({ingest_mode})")
            finally:
                if curl_file and os.path.exists(curl_file):
                    os.remove(curl_file)

    st.divider()

    st.subheader("BSR Backtest")
    st.caption(
        "Test BSR spike detection accuracy on a category's historical data. "
        "This is a development/analysis tool, not a routine operation."
    )
    if cat_options:
        bt_cat_name = st.selectbox("Category", list(cat_options.keys()), key="bt_cat")
        bt_top_n = st.number_input("Top N", value=50, min_value=1, max_value=500, key="bt_topn")
        c1, c2, c3 = st.columns(3)
        with c1:
            bt_start = st.date_input("Start date", key="bt_start")
        with c2:
            bt_end = st.date_input("End date", key="bt_end")
        with c3:
            bt_step = st.number_input("Step (days)", value=7, min_value=1, key="bt_step")
        bt_skip_ingest = st.checkbox("Skip ingest (use cached data)", key="bt_skip")

        if st.button("Run BSR Backtest", use_container_width=True):
            cmd = [sys.executable, "-m", "scripts.backtest_bsr_detection",
                   "--category-id", str(cat_options[bt_cat_name]),
                   "--top-n", str(bt_top_n),
                   "--start-date", bt_start.strftime("%Y-%m-%d"),
                   "--end-date", bt_end.strftime("%Y-%m-%d"),
                   "--step-days", str(bt_step)]
            if bt_skip_ingest:
                cmd.append("--skip-ingest")
            run_command(cmd, "BSR Backtest")
    else:
        st.info("No tracked Kindle categories found. Seed categories first.")
