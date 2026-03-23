# TikTok Book Detection

This document describes how the TikTok scan pipeline turns raw TikTok posts into book-level rows on the TikTok page and New Discoveries.

## Summary

The current pipeline is caption-based.

1. The TikTok scan fetches recent posts for each tracked hashtag group from EnsembleData.
2. The scan stores raw post metadata in `tiktok_post`.
3. The backend sends post captions to the LLM-based extractor in `engine/book_extractor.py`.
4. The extractor returns specific `book_title` and optional `book_author` values for posts that mention a real book.
5. Those matches are written back to `tiktok_post` and aggregated into `tiktok_book_mention`.
6. `engine/tiktok_book_detector.py` evaluates recent activity by book and flags spiking books using 7-day vs 30-day comparisons.

## Data Flow

### 1. Scan hashtag groups

`/api/operations/tiktok/scan` launches:

- `python -m scripts.scan_tiktok_hashtags`
- `python -m scripts.detect_tiktok_spikes`

The scan step fetches posts per hashtag, dedupes them across the group, buckets them by day for hashtag-level metrics, and stores top posts in `tiktok_post`.

Relevant files:

- `api/routes/operations.py`
- `scripts/scan_tiktok_hashtags.py`
- `sources/tiktok.py`

### 2. Extract book mentions from captions

After posts are fetched for a group, `scripts.scan_tiktok_hashtags.py` calls:

- `extract_books_from_posts(all_posts)`
- `upsert_book_mentions(group_id, extractions, all_posts)`

The extractor prompt instructs the model to:

- return only posts that mention a specific book
- include author when present
- ignore trope or genre hashtags by themselves
- normalize obvious abbreviations to canonical titles

Only caption or description text is used here. The current implementation does not analyze:

- on-screen text
- video frames
- audio or speech

That means a TikTok that shows a cover on screen but never names the book in the caption can be missed.

Relevant file:

- `engine/book_extractor.py`

### 3. Persist matches

For each extracted match, the pipeline:

- updates `tiktok_post.book_title`
- updates `tiktok_post.book_author`
- aggregates counts and views into `tiktok_book_mention`
- attempts to map the title onto an existing `topic_id`

This makes book mentions queryable by group and across groups.

### 4. Detect spiking books

`engine/tiktok_book_detector.py` looks at daily book activity from `tiktok_post` and compares:

- 7-day average
- 30-day average

It currently checks `post_count` and `total_views`. A book is flagged only if it clears the configured minimum thresholds for improvement and velocity ratio.

When alerts are stored, the detector also attaches corroboration from other sources such as Kindle, Reddit, Wikipedia, and Google Trends.

## What the UI Shows

The TikTok page uses this data in two ways:

- `Spiking Books`: books with a recent acceleration versus baseline
- `Trending Books`: books with the most cumulative traction across tracked groups

The Dashboard `New Discoveries` section can also surface TikTok book alerts from the same backend detection path.

## Limitations

- Caption-only extraction means some real book mentions will be missed.
- Generic titles can create false positives and need human review.
- Title normalization is only as good as the prompt and returned model output.
- TikTok history is limited compared with longer-lived sources like Reddit or Kindle.

## Relevant Files

- `api/routes/operations.py`
- `scripts/scan_tiktok_hashtags.py`
- `scripts/detect_tiktok_spikes.py`
- `sources/tiktok.py`
- `engine/book_extractor.py`
- `engine/tiktok_book_detector.py`
- `api/routes/tiktok/books.py`
