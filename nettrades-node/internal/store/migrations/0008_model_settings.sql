-- What the person chose for one model (#296, internal/modelset). Empty: as the
-- program decides. A model without a row has no settings of its own. Windows
-- and macOS open the same file for every spelling, so the name has one row.
CREATE TABLE model_settings (
    model          TEXT PRIMARY KEY COLLATE NOCASE,
    context_length INTEGER,
    graphics_card  TEXT,
    temperature    REAL
) STRICT, WITHOUT ROWID;
