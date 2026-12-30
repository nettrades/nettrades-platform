-- Documents that the person added for the assistant (#647, ADR-050). The name
-- and every passage are encrypted with the data key of the computer, each for
-- its own place, so one can't be put where another one was.
CREATE TABLE document (
    id       TEXT PRIMARY KEY,
    name     BLOB NOT NULL,
    size     INTEGER NOT NULL, -- of the file, in bytes
    passages INTEGER NOT NULL CHECK (passages > 0),
    added_at INTEGER NOT NULL
) STRICT;
CREATE TABLE document_passage (
    document TEXT NOT NULL REFERENCES document (id) ON DELETE CASCADE,
    number   INTEGER NOT NULL, -- from 1
    text     BLOB NOT NULL,    -- a JSON object
    PRIMARY KEY (document, number)
) STRICT, WITHOUT ROWID;
