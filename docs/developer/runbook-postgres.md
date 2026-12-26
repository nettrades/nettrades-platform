# Runbook: PostgreSQL won't start

**Don't delete the volume, and don't run `pg_resetwal`.** Both lose data that may still be there.

## How it looks

- `./scripts/nettrades status` says `FAIL postgres`.
- `docker compose ps postgres` stays `unhealthy` for more than five minutes.
- The log of `langgraph-server` says that it can't connect to the database.

Run the commands in `deploy/docker`.

## 1. Read its log

```bash
docker compose logs --tail=50 postgres
```

| It says | It means | Do this |
|---|---|---|
| `syncing data directory (fsync)`, `redo in progress` | It checks its files after the computer went off suddenly | Wait. In WSL2 this can take hours. Don't stop it; follow it with `docker compose logs -f postgres` |
| `No space left on device` | The disk is full | Free some space (`df -h`), then `docker compose up -d postgres` |
| `Read-only file system` | The disk has a fault, or WSL lost it | `mount \| grep ' / '` shows `ro`. Repair the disk first; in WSL, run `wsl --shutdown` in Windows and open it again |
| `could not locate a valid checkpoint record` | Its files are damaged | Restore a backup (step 2) |
| `password authentication failed` | `.env` and PostgreSQL have different passwords | [Change the password](faq.md#how-do-i-change-the-database-password) |

## 2. Restore a backup

```bash
cd ../..
ls -lt ~/.nettrades/backups | head            # the backups on this computer
./scripts/restore.sh ~/.nettrades/backups/nettrades-backup-YYYYMMDD_HHMMSS.tar.gz
```

From the storage in `BACKUP_REPOSITORY` instead: `./scripts/restore.sh --from-remote`.

[Backup and restore](backup-and-restore.md) says what it does, and when you need the recovery kit too.

## 3. Check

```bash
./scripts/nettrades doctor
```
