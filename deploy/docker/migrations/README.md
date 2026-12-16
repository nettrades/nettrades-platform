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
   file is applied. So don't put `BEGIN`/`COMMIT`,
   `CREATE INDEX CONCURRENTLY` or `CREATE DATABASE` in a file.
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

## Checking the state

```bash
docker compose run --rm infra-migrate python schema_migrate.py --status \
  --dir /app/deploy/docker/migrations/nettrades_infra
```
