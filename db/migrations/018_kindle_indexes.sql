-- Kindle performance indexes
-- Uses CONCURRENTLY to avoid blocking writes on live DB

-- Speeds up the per-category skip check in scan_kindle_categories
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_kindle_ranking_cat_date
    ON kindle_ranking (category_id, snapshot_date);

-- Speeds up /book/full BSR lookup and _book_categories_with_timeline
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_kindle_ranking_book_date
    ON kindle_ranking (book_id, snapshot_date);
