-- Backfill category_id into spiking_categories JSON for existing kindle alerts.
-- Resolves via the book's actual rankings to avoid ambiguity from duplicate category names.
-- When multiple categories share a name, picks the one with the most ranking rows for the book.
UPDATE discovery_alert da
SET details = jsonb_set(
    details,
    '{spiking_categories}',
    (
        SELECT jsonb_agg(
            CASE
                WHEN elem ? 'category_id' THEN elem
                ELSE elem || jsonb_build_object('category_id', resolved.cat_id)
            END
            ORDER BY ord
        )
        FROM jsonb_array_elements(da.details->'spiking_categories')
             WITH ORDINALITY AS t(elem, ord)
        LEFT JOIN LATERAL (
            SELECT kc.id AS cat_id
            FROM kindle_category kc
            JOIN kindle_ranking kr
              ON kr.category_id = kc.id
             AND kr.book_id = (da.source_ref->>'book_id')::int
            WHERE kc.category_name = elem->>'category'
            GROUP BY kc.id
            ORDER BY count(*) DESC
            LIMIT 1
        ) resolved ON true
    )
)
WHERE da.source = 'kindle'
  AND da.details ? 'spiking_categories'
  AND jsonb_array_length(da.details->'spiking_categories') > 0;
