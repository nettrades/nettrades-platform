-- What the NODE keeps on its computer (#9).
-- Times are milliseconds since 1970, UTC.

-- Single values of this program, such as which key the conversations have.
CREATE TABLE note (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT, WITHOUT ROWID;

-- Application keys (internal/appkeys): the hash of each, never the key.
CREATE TABLE app_key (
    id         TEXT    PRIMARY KEY,
    name       TEXT    NOT NULL,
    last4      TEXT    NOT NULL,
    scopes     TEXT    NOT NULL, -- with a space between them
    sha256     TEXT    NOT NULL UNIQUE CHECK (length(sha256) = 64),
    created_at INTEGER NOT NULL,
    expires_at INTEGER,
    last_used  INTEGER
) STRICT, WITHOUT ROWID;

-- Conversations (internal/history). The title and the messages are encrypted.
CREATE TABLE conversation (
    id           TEXT    PRIMARY KEY,
    title        BLOB    NOT NULL,
    -- Empty: it is the person's own. Else the organisation that this
    -- computer belonged to when it began.
    organisation TEXT    NOT NULL,
    created_at   INTEGER NOT NULL,
    changed_at   INTEGER NOT NULL
) STRICT, WITHOUT ROWID;
CREATE INDEX conversation_changed ON conversation (changed_at DESC, id DESC);

CREATE TABLE message (
    conversation_id TEXT    NOT NULL REFERENCES conversation (id) ON DELETE CASCADE,
    place           INTEGER NOT NULL CHECK (place >= 0),
    body            BLOB    NOT NULL,
    PRIMARY KEY (conversation_id, place)
) STRICT, WITHOUT ROWID;
