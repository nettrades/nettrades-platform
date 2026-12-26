-- =============================================================================
-- 0031_first_page.sql - what people see at the Coordinator's address (#507)
-- =============================================================================
--   nettrades_first_page          one row, or none: then it is the sign-in of
--                                 NETTRADES. choice says which of the three it
--                                 is. What belongs to the others is kept, so
--                                 an administrator can go back to it.
--   nettrades_first_page_change   a record per change, also in nettrades_audit.
--                                 The page and the logo are recorded by their
--                                 size and SHA-256, not with their content.
--
-- version goes up with every change. The web interface asks with the version
-- it has, and gets the page and the logo only when there is a newer one.
--
-- Expand only (ADR-041): two new tables, and one more part of the view.
-- =============================================================================

CREATE TABLE IF NOT EXISTS nettrades_first_page (
    only_one   BOOLEAN     PRIMARY KEY DEFAULT true CHECK (only_one),
    version    BIGINT      NOT NULL DEFAULT 1,
    choice     TEXT        NOT NULL CHECK (choice IN ('nettrades', 'page', 'address')),
    name       TEXT        NOT NULL DEFAULT '' CHECK (length(name) <= 80),
    welcome    TEXT        NOT NULL DEFAULT '' CHECK (length(welcome) <= 1000),
    address    TEXT        NOT NULL DEFAULT '' CHECK (length(address) <= 2000),
    page       TEXT        CHECK (octet_length(page) <= 2097152),
    logo       BYTEA       CHECK (octet_length(logo) <= 524288),
    logo_type  TEXT        CHECK (logo_type IN ('image/png', 'image/jpeg', 'image/webp')),
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((logo IS NULL) = (logo_type IS NULL)),
    CHECK (choice <> 'page' OR page IS NOT NULL),
    CHECK (choice <> 'address' OR address <> '')
);

CREATE TABLE IF NOT EXISTS nettrades_first_page_change (
    id         BIGSERIAL   PRIMARY KEY,
    previous   JSONB       NOT NULL,
    now        JSONB       NOT NULL,
    changed_by TEXT        NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS nettrades_first_page_change_at
    ON nettrades_first_page_change (changed_at DESC);

CREATE OR REPLACE VIEW nettrades_audit WITH (security_invoker = true) AS
    SELECT 'operational_mode'::text AS domain, lpad(id::text, 19, '0') AS entry,
           'change'::text AS action, 'organisation'::text AS target,
           jsonb_build_object('previous', previous_mode, 'now', mode) AS detail,
           changed_by, changed_at
      FROM nettrades_operational_mode_change
    UNION ALL
    SELECT 'node_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at
      FROM nettrades_node_policy_change
    UNION ALL
    SELECT 'router_policy', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', policy),
           changed_by, changed_at
      FROM nettrades_router_policy_change
    UNION ALL
    SELECT 'model_rule', lpad(id::text, 19, '0'),
           CASE WHEN rule IS NULL THEN 'remove' ELSE 'change' END,
           coalesce(workspace_id, 'organisation'),
           jsonb_build_object('previous', previous, 'now', rule),
           changed_by, changed_at
      FROM nettrades_model_rule_change
    UNION ALL
    SELECT 'inference_provider', lpad(id::text, 19, '0'), action, provider, detail,
           changed_by, changed_at
      FROM nettrades_inference_provider_change
    UNION ALL
    SELECT 'tenancy', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_tenancy_change
    UNION ALL
    SELECT 'rpc_cluster', lpad(id::text, 19, '0'), action, cluster_id::text, detail,
           changed_by, changed_at
      FROM nettrades_rpc_cluster_change
    UNION ALL
    SELECT 'application_key', lpad(id::text, 19, '0'), action, key_id, detail,
           changed_by, changed_at
      FROM nettrades_application_key_change
    UNION ALL
    SELECT 'wireguard', lpad(id::text, 19, '0'), action, peer_id, detail,
           changed_by, changed_at
      FROM nettrades_wireguard_change
    UNION ALL
    SELECT 'job', lpad(id::text, 19, '0'), 'change', name, detail,
           changed_by, changed_at
      FROM nettrades_job_change
    UNION ALL
    SELECT 'key_files', lpad(id::text, 19, '0'), event, 'key files',
           jsonb_strip_nulls(jsonb_build_object(
               'happened_at', happened_at, 'kit_sha256', kit_sha256)),
           'system', recorded_at
      FROM nettrades_key_file_event
    UNION ALL
    SELECT 'node', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_node_change
    UNION ALL
    SELECT 'setting', lpad(id::text, 19, '0'), 'change', key,
           jsonb_build_object('previous', previous, 'now', value),
           changed_by, changed_at
      FROM nettrades_setting_change
    UNION ALL
    SELECT 'file', lpad(id::text, 19, '0'), action, file_id, detail,
           changed_by, changed_at
      FROM nettrades_file_change
    UNION ALL
    SELECT 'review', lpad(id::text, 19, '0'), action, target, detail,
           changed_by, changed_at
      FROM nettrades_review_change
    UNION ALL
    SELECT 'first_page', lpad(id::text, 19, '0'), 'change', 'organisation',
           jsonb_build_object('previous', previous, 'now', now),
           changed_by, changed_at
      FROM nettrades_first_page_change;
