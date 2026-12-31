-- =============================================================================
-- 0077_rating_examples_list.sql - the list of 0076, the newest first (#609)
-- =============================================================================
-- An online file: people go on rating while it runs. Only few ratings are in
-- the index, because few come with the permission.
-- =============================================================================
CREATE INDEX CONCURRENTLY IF NOT EXISTS nettrades_answer_rating_examples
    ON nettrades_answer_rating (rated_at DESC, request_id DESC)
    WHERE conversation_id IS NOT NULL;
ALTER TABLE nettrades_answer_rating
    VALIDATE CONSTRAINT nettrades_answer_rating_example;
