# Backup and Restore

The Coordinator backs itself up every night. This page says what is in a backup, what you have to keep yourself, and how to restore it. Try a restore once before you need it.

## What is in a backup

| In it | Not in it |
|---|---|
| Every database, at one moment | Model files: they are large and can be downloaded again. The backup lists them |
| OpenBao: a snapshot it makes itself, complete while it is in use. The volumes: uploaded files, Grafana | The key files in `deploy/docker/secrets/`: they are in the [recovery kit](#recovery-kit) |
| `.env`, `docker-compose.yaml` and the engine's settings | |

It is one file that only its owner can read. It holds passwords, so keep copies of it as carefully as the server, or [encrypt it](#encrypted-backups).

## The nightly backup

Phase 2 of the installer schedules `scripts/backup.sh --auto --remote` every night at 02:00 (#13).

It is written to `~/.nettrades/backups` of the deploy user and kept for `NETTRADES_BACKUP_RETENTION_DAYS` (30) days. It is uploaded with restic when a [second place](#on-the-administrators-page) is chosen, or `.env` sets `BACKUP_REPOSITORY`. There, 7 daily, 4 weekly and 12 monthly copies are kept.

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

## On the administrator's page

**Backup & Restore** in the administration, and **Organisation → Backups** in the Launcher (#636), show:

- the last backup, the next one, and those on the server;
- **Back up now**;
- **a second place**, where every backup is kept as well: a folder such as a network drive, a [restic REST server](https://github.com/restic/rest-server), S3 storage, a computer with SSH, or Backblaze B2. Before it is used, a small file is written there, read again and removed.

Administrators may change this; operators and auditors may look. Every change is in the [record](changes-and-audit.md).

**How it works.** The Coordinator can't reach the server or the backups. `scripts/backup-console.py` runs on the server once a minute (`nettrades-backup-console.timer`, or cron without systemd), tells the Coordinator what backups there are, and takes at most one order with it. An order can't name a command or a file.

**Passwords.** What you enter for a place is encrypted at once with a key that only the server can open. The server writes it into `deploy/docker/.env`. The Coordinator, its database and the page never hold it in readable form.

**A place that you choose here:**

- gets encrypted archives only (`BACKUP_ENCRYPT=true`). Make a new [recovery kit](#recovery-kit) after choosing one, because the kit holds the keys;
- gets a new backup password, unless there are NETTRADES backups already. Then enter theirs;
- needs `restic` on the server: `sudo apt install restic`. The version in Ubuntu 24.04 (0.16.4) works;
- needs a certificate that the server trusts. For your own certificate authority, use `update-ca-certificates` on the server;
- with SSH: the key of the deploy user, and one connection by hand, so that the server knows the other computer.

**In 100% Sovereign AI,** you can only choose a place on your own computers. If one elsewhere was chosen before, nothing is sent there while the mode is on, and the backups on the server go on.

**Restoring isn't on the page.** It replaces everybody's data and stops the Coordinator, so a person [does it on the server](#restore). The page names the command.

To turn this off, run `sudo systemctl disable --now nettrades-backup-console.timer`. To see what the server reports, run `./scripts/backup-console.py --show`.

## A backup now

```bash
cd ~/nettrades-platform
./scripts/backup.sh                             # on this computer
./scripts/backup.sh --remote                    # and to BACKUP_REPOSITORY
./scripts/backup.sh --output-dir /mnt/backups   # to another folder
./scripts/backup.sh --encrypt                   # encrypted, this once
```

It refuses to start without enough free space. If a step fails, there is no backup and the old ones stay.

## Encrypted backups

With `BACKUP_ENCRYPT=true` in `deploy/docker/.env`, every archive is encrypted (`.tar.gz.gpg`, AES-256), so you can keep copies on a network drive or a USB disk. What restic sends to `BACKUP_REPOSITORY` is always encrypted.

1. Set `BACKUP_ENCRYPT=true` and make a backup: `./scripts/backup.sh`. It makes the key, in `deploy/docker/secrets/backup/`.
2. Make a new [recovery kit](#recovery-kit): it holds that key. **If the server is lost, only the kit opens the backups.**

On the same computer, `restore.sh` opens them by itself. On another one it needs `--recovery-kit`, and says so before it changes anything. The parts of an encrypted archive are put together in `~/.nettrades/backups` on this computer, never in the folder it goes to.

## Recovery kit

The backup does not hold the Coordinator's key files in
`deploy/docker/secrets/`: OpenBao's unseal files and service token, and the
NODE TLS folders, including the NODE authority's private key. They go in a
**recovery kit**, one passphrase-encrypted file (scrypt, then AES-256-GCM)
that also holds `.env`. Without it, a backup restored on a new computer
can't unseal OpenBao, an encrypted one can't be opened, and every NODE must
enrol again.

```bash
./scripts/recovery-kit.sh create          # asks for the passphrase twice
./scripts/recovery-kit.sh check KIT       # test a kit: decrypts, writes nothing
./scripts/recovery-kit.sh info KIT        # when it was made; no passphrase
./scripts/recovery-kit.sh open KIT --into DIR   # its files, into an empty folder
```

- Make a new kit after installing, and whenever the key files change: after
  `init-openbao.sh`, or after renewing or replacing the NODE authority.
  `backup.sh` reminds you when no kit in the backup folder is newer than the
  key files.
- The page **Backups** (in the web console, and in the Launcher under
  **Organisation**) shows when the last kit was made, and warns when there is
  none or a key file has changed since: at once after a second place was chosen
  or given up there. The scripts record the
  two times and the SHA-256 of the kit in the Coordinator's database, never
  the passphrase, a key or where the kit is. If the database was away, the
  next backup makes up for it.
- **While there is no kit, or only one that is out of date, administrators are
  reminded**: a day after the installation, then every
  [`backup.kit_reminder_days`](settings-and-retention.md) (7), and the day
  after a key file changed. The reminder is a notification, and an e-mail to
  whoever gets those about security. A new kit ends it.
- Keep the kit apart from the backups (offline, for example), and the
  passphrase apart from both. The passphrase is stored nowhere: without it
  the kit can't be opened.
- `--passphrase-file FILE` reads the passphrase from a file, for automation.
  It is never taken from the command line or the environment.

## Restore

```bash
cd ~/nettrades-platform
./scripts/restore.sh ~/.nettrades/backups/nettrades-backup-YYYYMMDD_HHMMSS.tar.gz
```

Before it changes anything, the restore unpacks the backup and reads every part of it to the end. It stops, says why, and changes nothing when:

- a part is damaged or missing its end;
- there is something in it that `backup.sh` doesn't write, such as a link in place of a file;
- the data needs more space than the disk has. A backup is unpacked in the folder for temporary files: name one on a bigger disk with `TMPDIR=/path`.

A volume of a service that this version doesn't have any more stays in the backup file, and the restore names it.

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

**The restored one is in force.** With a recovery kit, the restore also gives
this installation a new number, which its NODE authority signs. A NODE that has
worked with it refuses the installation before it, also when somebody starts
that one again (#669). People and applications don't notice such a number, so
keep the old Coordinator stopped. A trial on another computer changes nothing
for your NODEs, as long as they can't reach it at your Coordinator's address.

`--from-remote` takes the newest backup from `BACKUP_REPOSITORY`, and `--snapshot=ID` an older one.

Then check it:

```bash
./scripts/nettrades doctor
```

and sign in at `https://your-address/admin`: the people, the keys and the settings are those of the backup.

### What was decided since the backup

A backup is older than what people decided after it. So before the restore replaces the database, it reads these decisions, and it writes them into the restored one before any service starts:

| Decided since the backup | After the restore |
|---|---|
| Conversations that people deleted | Deleted again |
| What people wanted [the assistant to forget](memory.md) | Deleted again |
| [Rules for conversations](conversation-rules.md), holds, and who may read conversations for an audit | As they were just before the restore |
| The record of deletions, holds and reading | Complete |
| [Data deleted at a person's request](../user/people-and-roles.md#when-somebody-asks-you-to-delete-their-data) | Deleted again |
| Closed accounts; roles and memberships taken away | Still closed and taken away |
| Revoked API keys, invitations, join tokens, NODEs and VPN connections | Still revoked |
| A stricter operational mode | Still the stricter one |

Nothing is given back this way: people, keys and roles added since the backup are gone, and you add them again. The restore prints what it carried over.

- **If the decisions can't be written,** the services stay stopped and the message names the copy of the previous database.
- **If the database of before can't be read,** because the disk is lost, the restore says so. Look at the list above by hand then.
- **The record of changes** is as old as the backup. The next check reports that, and an administrator [explains it](changes-and-audit.md#is-the-record-complete) under **Changes**.
- **On a new computer** there is nothing to carry over: its database belongs to another installation.

## When the server is lost

1. Prepare a new server with Ubuntu 24.04.
2. Clone the repository and [install the Coordinator](getting-started.md#path-b-the-coordinator-enterprise-server).
3. Restore the newest backup with the recovery kit, as above.
4. If the web address changed, run `./scripts/nettrades-setup.sh coordinator --domain=ADDRESS`.

## On Kubernetes

[Kubernetes deployment](kubernetes-deployment.md) is a design for later. There, CloudNativePG makes the backups of the databases.
