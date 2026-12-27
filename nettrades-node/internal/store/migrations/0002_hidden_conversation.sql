-- A conversation that its person deleted and that the organisation keeps for
-- a time (#644): it is in no list, and removed when the rules allow it.
ALTER TABLE conversation ADD COLUMN hidden_at INTEGER;
