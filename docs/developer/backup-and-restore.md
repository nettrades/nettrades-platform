# Backup & Restore Guide

This document provides comprehensive backup and restore procedures for the NETTRADES.AI platform.

## Overview

A robust backup strategy is essential for production deployments.

| Component | Backup Method | Restore Method |
|-----------|---------------|----------------|
| **PostgreSQL Database** | `pg_dump` (single VM) / CNPG backups (Kubernetes) | `pg_restore` |
| **Odoo Filestore** | File system backup | File restore |
| **Configuration** | Version control (Git) + manual backup | File restore |
| **Model Weights** | File system backup | File restore |
| **NVIDIA Dynamo Models** | File system backup | File restore |

## Backup Strategy

### Single VM (Docker Compose)

#### Nightly backups (scheduled automatically)

Phase 2 of the installer schedules `scripts/backup.sh --auto --remote` every night at 02:00 (#13). The full backup covers:
- every database;
- the Compose volumes;
- the configuration.

It is written to `~/.nettrades/backups` of the deploy user and kept for `NETTRADES_BACKUP_RETENTION_DAYS` (30) days. It is uploaded with restic when `.env` sets `BACKUP_REPOSITORY`.

- **With systemd:**
  - `nettrades-backup.timer` and `nettrades-backup.service` (`deploy/systemd/`) are installed and enabled;
  - a night missed while the machine was off is caught up at the next boot;
  - the service runs as the deploy user at low CPU and I/O priority;
  - a cron line for `backup.sh` added by earlier versions is removed, so the backup never runs twice.
- **Without systemd** (for example WSL without systemd): a cron line does the same.
- **Commands:**
  - see the next run: `systemctl list-timers nettrades-backup.timer`;
  - run one now: `sudo systemctl start nettrades-backup.service`;
  - read its log: `journalctl -u nettrades-backup.service`;
  - change the time: `sudo systemctl edit nettrades-backup.timer`, then `OnCalendar=` (empty) and the new `OnCalendar=`.
- **Older installations:** `source scripts/lib/backup-timer.sh && nettrades_schedule_backups "$PWD" "$USER"` from the install folder.
- **Monitoring:** a successful backup updates the metric `nettrades_backup_last_success_timestamp`, and the `BackupTooOld` alert fires when it is more than a day old.

#### 1. Database Backup (PostgreSQL)

**Manual backup:**

```bash
cd /root/nettrades-platform/deploy/docker
docker exec postgres pg_dump -U odoo odoo > backups/nettrades_$(date +%Y%m%d).sql
```

#### 2. Odoo Filestore Backup

```bash

cd /root/nettrades-platform/deploy/docker
tar -czf backups/filestore_$(date +%Y%m%d).tar.gz ./odoo-data/
```

#### 3. Model Weights Backup

```bash

cd /root/nettrades-platform/deploy/docker
tar -czf backups/models_$(date +%Y%m%d).tar.gz ./dynamo-data/models/
```

#### 4. Full Backup Script

```bash

cd /root/nettrades-platform
./scripts/backup.sh
```


This creates a complete backup in ~/.nettrades/backups/.

#### 5. Recovery kit (key files)

The backup does not hold the Coordinator's key files in
`deploy/docker/secrets/`: OpenBao's unseal files and service token, and the
NODE TLS folders, including the NODE authority's private key. They go in a
**recovery kit**, one passphrase-encrypted file (scrypt, then AES-256-GCM)
that also holds `.env`. Without it, a backup restored on a new computer
can't unseal OpenBao, and every NODE must enrol again.

```bash
./scripts/recovery-kit.sh create          # asks for the passphrase twice
./scripts/recovery-kit.sh check KIT       # test a kit: decrypts, writes nothing
./scripts/recovery-kit.sh info KIT        # when it was made; no passphrase
```

- Make a new kit after installing, and whenever the key files change: after
  `init-openbao.sh`, or after renewing or replacing the NODE authority.
  `backup.sh` reminds you when no kit in the backup folder is newer than the
  key files.
- The administrator screen (**Backup & Restore**) shows when the last kit was
  made, and warns when a key file has changed since. The scripts record the
  two times and the SHA-256 of the kit in the Coordinator's database, never
  the passphrase, a key or where the kit is. If the database was away, the
  next backup makes up for it.
- Keep the kit apart from the backups (offline, for example), and the
  passphrase apart from both. The passphrase is stored nowhere: without it
  the kit can't be opened.
- `--passphrase-file FILE` reads the passphrase from a file, for automation.
  It is never taken from the command line or the environment.

### Kubernetes (CNPG)

```bash

# Take a full cluster backup
kubectl apply -f backup-cnpg.yaml

# List available backups
kubectl get backups.postgresql.cnpg.io -n nettrades


# Restore from backup

```
kubectl apply -f restore-cnpg.yaml
```

## Restore Procedure

### Single VM

```bash

cd /root/nettrades-platform
./scripts/restore.sh ~/.nettrades/backups/nettrades-backup-YYYYMMDD_HHMMSS.tar.gz
```

On a new computer, add the recovery kit, so OpenBao unseals and the NODEs
stay enrolled:

```bash
./scripts/restore.sh ~/.nettrades/backups/nettrades-backup-YYYYMMDD_HHMMSS.tar.gz \
    --recovery-kit /media/usb/nettrades-recovery-kit-YYYYMMDD_HHMMSS.ntkit
```

The kit is checked before anything changes; a wrong passphrase stops the
restore with nothing changed. Its key files go back first, then the
backup's `.env` (which matches the restored databases). The previous key
files, if any, are kept as `deploy/docker/secrets.pre-kit-<time>`. With
`--auto`, give the passphrase in a file: `NETTRADES_RECOVERY_PASSPHRASE_FILE`.
With `--from-remote` on a new computer, run `recovery-kit.sh open KIT` first:
the kit's `.env` holds the backup repository's settings.


### Manual Restore

#### Stop services:

```bash

cd /root/nettrades-platform/deploy/docker
docker compose down
```

#### Restore database:

```bash

docker compose up -d postgres
docker exec -i postgres psql -U odoo < backups/nettrades_YYYYMMDD.sql
```

#### Restore filestore:

```bash

tar -xzf backups/filestore_YYYYMMDD.tar.gz -C ./

```

#### Restore models:

```bash

tar -xzf backups/models_YYYYMMDD.tar.gz -C ./dynamo-data/

```

#### Start services:

```bash

docker compose up -d

```

### Retention Policy

| Backup Type | Retention Period |
|-----------|---------------|
| Daily database dumps | 7 days |
| Weekly filestore backups | 30 days |
| Monthly full backups | 12 months |
| Model weights | Indefinite (keep latest 3 versions) |

### Restore Verification

After restoring, verify:

* Odoo is accessible: `curl http://localhost:8069`

* LangGraph is healthy: `curl http://localhost:8000/health`

* NVIDIA Dynamo is running: `curl http://localhost:8001/v1/models`

* Data integrity: Check key records in Odoo


### Disaster Recovery

In case of complete server failure:

* **Provision a new server** with Ubuntu 24.04

* **Clone the repository** and run deployment

* **Restore from the latest backup** using the restore script, with the
  recovery kit (`--recovery-kit`)

* **Verify all services** are operational