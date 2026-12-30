-- In which of the chosen folders the assistant may change files, after asking
-- the person each time (#645, ADR-050 decision 3).
ALTER TABLE agent_folder ADD COLUMN changes INTEGER NOT NULL DEFAULT 0 CHECK (changes IN (0, 1));
