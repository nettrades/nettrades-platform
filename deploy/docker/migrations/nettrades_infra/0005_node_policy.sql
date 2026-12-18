-- =============================================================================
-- 0005_node_policy.sql: the Coordinator's policy for its NODEs (issue #184,
-- ADR-045 decision 8)
-- =============================================================================
-- Sent to every enrolled NODE with each heartbeat answer, next to the
-- operational mode (0004). The NODE applies "stricter wins" with its local
-- settings.
--
--   nettrades_node_policy (exactly one row, id = 1)
--     chat_completions, responses, messages
--                         which API formats the NODEs serve from their
--                         local models: OpenAI Chat Completions (on by
--                         default, as before), OpenAI Responses and
--                         Anthropic Messages (off until the administrator
--                         switches them on).
--     mode_lapse_seconds  how long a looser mode (Hybrid Mode, Cloud) holds
--                         on a NODE that can't reach the Coordinator; then
--                         it uses 100% Sovereign AI until the next answer.
--                         60 s to 24 h; 15 minutes by default.
--     changed_by, changed_at
--
--   nettrades_node_policy_change (one row per change)
--     previous and policy (JSON), changed_by, changed_at. Written in the
--     same transaction as the change (src/core/node_policy.py::set_policy).
--
-- Expand only (ADR-041): two new tables, nothing existing changes, so the
-- previous release keeps working against this schema.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_node_policy (
    id                  SMALLINT    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    chat_completions    BOOLEAN     NOT NULL DEFAULT TRUE,
    responses           BOOLEAN     NOT NULL DEFAULT FALSE,
    messages            BOOLEAN     NOT NULL DEFAULT FALSE,
    mode_lapse_seconds  INTEGER     NOT NULL DEFAULT 900
                                    CHECK (mode_lapse_seconds BETWEEN 60 AND 86400),
    changed_by          TEXT        NOT NULL DEFAULT '',
    changed_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO nettrades_node_policy (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS nettrades_node_policy_change (
    id          BIGSERIAL   PRIMARY KEY,
    previous    JSONB       NOT NULL,
    policy      JSONB       NOT NULL,
    changed_by  TEXT        NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
