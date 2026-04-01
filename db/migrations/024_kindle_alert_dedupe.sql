WITH ranked AS (
    SELECT id,
           ROW_NUMBER() OVER (
               PARTITION BY book_id, category_id, asin, detected_date
               ORDER BY updated_at DESC, created_at DESC, id DESC
           ) AS rn
    FROM kindle_bsr_alert
)
DELETE FROM kindle_bsr_alert
WHERE id IN (
    SELECT id
    FROM ranked
    WHERE rn > 1
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_kindle_bsr_alert_dedup
    ON kindle_bsr_alert(book_id, category_id, asin, detected_date);
