-- =============================================================================
-- 0065_rating_examples.sql - a rated answer that administrators may read
-- (#609, ADR-039)
-- =============================================================================
-- Who rates an answer can allow, for this one answer, that administrators read
-- it with its question, to make the assistant better. conversation_id and
-- answer_number then say where the answer is. Both are empty without that
-- permission, which is how every rating starts.
--
-- There is no copy of the texts. They stay encrypted in the person's
-- conversation, so what the person deletes is gone from here too.
-- src/core/ratings.py does the work. The index is in 0066.
--
-- Expand only (ADR-041): columns that may be empty. An older version runs with
-- them, and keeps the permission when it changes a rating.
-- =============================================================================
ALTER TABLE nettrades_answer_rating
    ADD COLUMN IF NOT EXISTS conversation_id TEXT,
    ADD COLUMN IF NOT EXISTS answer_number INTEGER;

ALTER TABLE nettrades_answer_rating
    DROP CONSTRAINT IF EXISTS nettrades_answer_rating_example,
    ADD CONSTRAINT nettrades_answer_rating_example
        CHECK ((conversation_id IS NULL) = (answer_number IS NULL)) NOT VALID;
