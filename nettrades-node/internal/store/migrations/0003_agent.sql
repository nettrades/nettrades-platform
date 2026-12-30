-- The assistant's tools (#645, ADR-050): the folders that the person chose,
-- and a record of every call. Of the arguments there is only a digest, so
-- the record doesn't say what was looked for.
CREATE TABLE agent_folder (
    path     TEXT PRIMARY KEY,
    added_at INTEGER NOT NULL
) STRICT;
CREATE TABLE agent_call (
    id        INTEGER PRIMARY KEY,
    at        INTEGER NOT NULL,
    run       TEXT NOT NULL,
    caller    TEXT NOT NULL, -- 'launcher', or the ID of an application key
    tool      TEXT NOT NULL,
    arguments TEXT NOT NULL, -- SHA-256
    decision  TEXT NOT NULL  -- 'allowed', or why it wasn't
) STRICT;
CREATE INDEX agent_call_at ON agent_call (at);
