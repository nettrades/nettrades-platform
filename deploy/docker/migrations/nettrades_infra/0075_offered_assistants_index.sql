-- 0075_offered_assistants_index.sql: the list of assistants for everybody ends
-- after one page, however many assistants there are (#288, 0074). Made while
-- people work.
CREATE INDEX CONCURRENTLY IF NOT EXISTS nettrades_assistant_offered
    ON nettrades_assistant (assistant_id DESC) WHERE offered IS NOT NULL;
