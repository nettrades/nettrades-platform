-- Saved instructions for the model, which a person chooses for a conversation
-- (#296, internal/preset). body is a JSON object with the name and the
-- instructions, encrypted with the data key of the computer for this place.
CREATE TABLE preset (
    id         TEXT PRIMARY KEY,
    body       BLOB NOT NULL,
    changed_at INTEGER NOT NULL
) STRICT, WITHOUT ROWID;
-- The instructions that a conversation has: a copy, encrypted like its title,
-- so a change of the saved ones changes no conversation. Empty: none.
ALTER TABLE conversation ADD COLUMN instructions BLOB;
