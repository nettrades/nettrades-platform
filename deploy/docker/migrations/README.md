# Coordinator database migrations

One folder per database. `src/core/schema_migrate.py` applies them
automatically, through the `infra-migrate` Compose service, before the
control plane starts. Nobody runs them by hand (ADR-041).

## Rules

1. **File names** are `NNNN_short_name.sql`: four digits, numbered from
   `0001` with no gaps.
2. **Never edit a migration that has shipped.** The runner records each
   file's SHA-256 and refuses to start if an applied file has changed. To
   change something, add the next number.
3. **Each file runs in one transaction**, together with its entry in
   `nettrades_schema_migrations`. If any statement fails, nothing in the
   file is applied. So don't put `BEGIN`/`COMMIT` or `CREATE DATABASE` in a
   file. The one exception is an [online file](#online-files).
4. **Expand, then contract.** Release N's schema must work with release
   N−1's code, because a failed upgrade rolls back by starting the previous
   images.
   - Add columns as nullable or with a default.
   - Drop or rename a column or table only in a later release, at least two
     minor releases after the code stopped using it.
   - There are no down migrations.
5. **Large data changes** (backfills over many rows) don't belong in a
   migration file. Run them as resumable background jobs in the application,
   while it keeps serving.

6. **Nobody waits for a migration.** People may be working with the tables
   while it runs, and a table may have millions of rows. See the next part.

## Tables that people use

A new table can be made in any way: nobody uses it yet. For a table that is
there already:

| You want | Write | Why |
|---|---|---|
| A column | `ADD COLUMN x text` or with a fixed `DEFAULT` | Changes no rows |
| A column that points to another table | `ADD COLUMN x text REFERENCES other (id)` | Every value is empty, so there is nothing to check |
| A rule for a new column, or a new rule | `ADD CONSTRAINT name CHECK (...) NOT VALID`, and `VALIDATE CONSTRAINT` in an online file after it | New rows are checked at once, the old ones while people work |
| One more value in a rule | `DROP CONSTRAINT name, ADD CONSTRAINT name CHECK (...) NOT VALID` | The old rows kept the stricter rule, so they needn't be checked again. Copy the list of the **newest** migration that has this rule: a value that is left out can't be stored any more |
| An index | `CREATE INDEX CONCURRENTLY` in an online file | An ordinary one stops every write until it is ready |
| Changed values | A background job (rule 5) | |

`ADD COLUMN x text CHECK (...)` in one go reads the whole table while everybody
waits: give the rule a line of its own, with `NOT VALID`.

### Online files

A file with `CONCURRENTLY` runs without a transaction, one step after the other,
while people read and write. Put it after the file that makes the columns:

```sql
-- 0072_message_lists.sql
CREATE INDEX CONCURRENTLY IF NOT EXISTS message_person ON message (person, id DESC);
ALTER TABLE message VALIDATE CONSTRAINT message_kind;
```

It may contain only these steps, because each of them can be done again after an
interruption:

- `CREATE [UNIQUE] INDEX CONCURRENTLY IF NOT EXISTS name ON table (...)`
- `DROP INDEX CONCURRENTLY IF EXISTS name`
- `ALTER TABLE name VALIDATE CONSTRAINT name`

Write a table that is in parts (by month, by person) like any other: the runner
builds the index part by part and puts them together. When the power goes, the
next start removes a half-built index and goes on with the rest.

An update has 30 minutes to start the new version. An index that needs longer
belongs into a background job, as in `src/core/agent_memory.py`.

### What the runner does

A statement that changes a table waits until nobody uses the table, and
everybody who comes later queues behind it. So the runner waits two seconds at
most, undoes this try, lets everybody through and tries again, for five minutes.
After that the update stops, says so, and the database is as it was before that
file.

### What CI checks

`src/core/tests/test_migration_rules.py` applies every migration to a real
PostgreSQL and asks it what the migration did. A new one fails when it

- reads a whole existing table while others can't write to it,
- removes or renames a table or column, or changes its type,
- needs a value that the version before doesn't give.

A table that stays small in every installation, or a column that no supported
version uses any more, is named in a list in that file, with the reason.

## Checking the state

```bash
docker compose run --rm infra-migrate python schema_migrate.py --status \
  --dir /app/deploy/docker/migrations/nettrades_infra
```
