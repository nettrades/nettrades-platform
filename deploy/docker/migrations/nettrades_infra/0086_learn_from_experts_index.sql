-- 0086_learn_from_experts_index.sql: the answers of a workspace that may be learned
-- from are found without reading every question (#239, 0085). Made while people
-- work.
CREATE INDEX CONCURRENTLY IF NOT EXISTS nettrades_review_item_learn
    ON nettrades_review_item (workspace_id, answered_at DESC)
    WHERE state = 'answered' AND training_consent;
