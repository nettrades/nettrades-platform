-- =============================================================================
-- 0023_jobs.sql: work that runs in the background, once, on any replica of
-- the Coordinator (#273, ADR-029, ADR-043). src/core/jobs.py uses it.
-- =============================================================================
--   nettrades_job         one row per job. The schedule is for regular ones.
--     every_seconds       what an administrator set; NULL: the code's default,
--                         so a new version can change a default.
--     next_run_at         when it is due.
--     failures            runs in a row that failed; 0 after one that worked.
--     notified_at         when administrators were last told about it.
--
--   nettrades_job_change  a record per change of these settings.
--
--   nettrades_job_run     the queue and the history: one row per run, whether
--                         the schedule or a request asked for it.
--     state               queued -> running -> done or failed. A run that
--                         failed and may be tried again is queued again.
--     dedupe_key          the idempotency key of a request: the same job and
--                         key make one run, however often they are asked for.
--     lease_owner, lease_until
--                         the runner that has it, and until when that counts.
--                         A runner that is alive renews it; another one takes
--                         the run when it has ended.
--     error               the kind of failure; never a message that could hold
--                         a secret or a person's text.
--
-- For many runs: the three indexes below hold only the rows that wait or run,
-- so asking for work costs the same with a hundred finished rows as with a
-- hundred million. Runs change often, so the table is cleaned up early
-- (autovacuum), and the finished ones are deleted in small portions.
--
-- Expand only (ADR-041): three new tables, and one more kind of notification.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_job (
    name          TEXT        PRIMARY KEY CHECK (name ~ '^[a-z][a-z0-9_.]{2,63}$'),
    enabled       BOOLEAN     NOT NULL DEFAULT TRUE,
    every_seconds INTEGER     CHECK (every_seconds BETWEEN 10 AND 31536000),
    next_run_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    failures      INTEGER     NOT NULL DEFAULT 0 CHECK (failures >= 0),
    notified_at   TIMESTAMPTZ,
    changed_by    TEXT        NOT NULL DEFAULT 'system',
    changed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_job_change (
    id         BIGSERIAL   PRIMARY KEY,
    name       TEXT        NOT NULL,
    detail     JSONB       NOT NULL,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS nettrades_job_run (
    run_id       BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job          TEXT        NOT NULL CHECK (job ~ '^[a-z][a-z0-9_.]{2,63}$'),
    scheduled    BOOLEAN     NOT NULL DEFAULT FALSE,
    dedupe_key   TEXT        CHECK (length(dedupe_key) BETWEEN 1 AND 200),
    payload      JSONB       NOT NULL DEFAULT '{}'::jsonb
                             CHECK (pg_column_size(payload) <= 65536),
    state        TEXT        NOT NULL DEFAULT 'queued'
                             CHECK (state IN ('queued', 'running', 'done', 'failed')),
    attempt      INTEGER     NOT NULL DEFAULT 0,
    max_attempts INTEGER     NOT NULL DEFAULT 1 CHECK (max_attempts BETWEEN 1 AND 100),
    run_after    TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_owner  TEXT,
    lease_until  TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at   TIMESTAMPTZ,
    finished_at  TIMESTAMPTZ,
    error        TEXT        CHECK (length(error) <= 500),
    CONSTRAINT nettrades_job_run_lease CHECK (
        (state = 'running') = (lease_owner IS NOT NULL AND lease_until IS NOT NULL)),
    CONSTRAINT nettrades_job_run_end CHECK (
        (state IN ('done', 'failed')) = (finished_at IS NOT NULL))
) WITH (
    fillfactor = 80,
    autovacuum_vacuum_scale_factor = 0.01,
    autovacuum_analyze_scale_factor = 0.02
);

-- What is waiting, the longest first; and what is running, by its lease.
CREATE INDEX IF NOT EXISTS nettrades_job_run_waiting
    ON nettrades_job_run (run_after, run_id) WHERE state = 'queued';
CREATE INDEX IF NOT EXISTS nettrades_job_run_leases
    ON nettrades_job_run (lease_until) WHERE state = 'running';
-- A regular job never overlaps itself.
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_job_run_no_overlap
    ON nettrades_job_run (job) WHERE scheduled AND state IN ('queued', 'running');
CREATE UNIQUE INDEX IF NOT EXISTS nettrades_job_run_once
    ON nettrades_job_run (job, dedupe_key) WHERE dedupe_key IS NOT NULL;
-- The history of a job, and what is old enough to delete.
CREATE INDEX IF NOT EXISTS nettrades_job_run_history
    ON nettrades_job_run (job, run_id DESC);
CREATE INDEX IF NOT EXISTS nettrades_job_run_old
    ON nettrades_job_run (finished_at) WHERE finished_at IS NOT NULL;

ALTER TABLE nettrades_notification
    DROP CONSTRAINT IF EXISTS nettrades_notification_kind_check;
ALTER TABLE nettrades_notification
    ADD CONSTRAINT nettrades_notification_kind_check CHECK (kind IN (
        'node_offline', 'node_online', 'failover', 'mode_changed',
        'provider_failed', 'invitation_accepted', 'security', 'job_failed'));
