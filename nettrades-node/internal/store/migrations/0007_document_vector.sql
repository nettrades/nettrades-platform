-- What each passage means, as 512 numbers (#647), encrypted. It fills by itself
-- once the person has the model for it. All rows are of that one model
-- (internal/embedder); another model would get a table of its own.
CREATE TABLE document_vector (
    document TEXT NOT NULL REFERENCES document (id) ON DELETE CASCADE,
    number   INTEGER NOT NULL,
    vector   BLOB NOT NULL,
    PRIMARY KEY (document, number)
) STRICT, WITHOUT ROWID;
