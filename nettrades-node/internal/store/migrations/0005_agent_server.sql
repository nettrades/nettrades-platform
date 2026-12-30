-- Programs with tools (MCP servers) that the person added for the assistant
-- (#646, ADR-044 decision 4). The values of env can be secrets: they are
-- encrypted with the key of the saved conversations. program and tools are
-- what the person approved; empty: nothing yet.
CREATE TABLE agent_server (
    name     TEXT PRIMARY KEY,
    command  TEXT NOT NULL,
    args     TEXT NOT NULL, -- a JSON list
    env      BLOB,          -- a JSON object, encrypted
    env_names TEXT NOT NULL, -- a JSON list
    enabled  INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    program  TEXT NOT NULL DEFAULT '', -- SHA-256 of the program and how it is started
    tools    TEXT NOT NULL DEFAULT '', -- a JSON list
    added_at INTEGER NOT NULL
) STRICT;
