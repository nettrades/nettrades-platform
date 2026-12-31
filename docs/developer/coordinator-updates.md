# Updates of the Coordinator

A Coordinator that was installed from a release keeps itself up to date ([ADR-041](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md#adr-041)). It installs only what NETTRADES signed, in the hours that you choose, and goes back to the version that ran before when the new one doesn't work. Nobody has to do anything, except once: a new major version waits until an administrator approves it.

A checkout of the source code has no updater: bring it up to date with git and `scripts/nettrades-setup.sh`.

!!! note "Before the first release"
    No release has been published yet, and the key that signs releases is not in the updater. Until both are there the updater installs nothing.

## Everyday use

```bash
scripts/nettrades updates             # version, last look, last updates
scripts/nettrades upgrade --dry-run   # what an update would do; changes nothing
scripts/nettrades upgrade             # install the newest release now
scripts/nettrades updates approve 2   # let a new major version be installed
scripts/nettrades updates withdraw    # take that back
scripts/nettrades rollback            # back to the version before the last update
journalctl -u nettrades-updater       # everything the updater wrote
```

`upgrade` doesn't wait for the hours, the delay or the rollout, because a person asked for it. Every check still counts. After `rollback` the version you left isn't installed again by itself; the next one is.

## A new major version

Updates such as 1.4.2 or 1.5.0 come by themselves. With 2.0.0 something may work differently, so an administrator decides:

1. `scripts/nettrades updates` says that it is there, and what changes.
2. `scripts/nettrades updates approve 2` lets it be installed in the next night. `scripts/nettrades upgrade --major` installs it at once.

Until then the installed major version keeps getting its updates, security updates first. The approval is for this one major version, and ends when it is installed. It is part of what `updates` shows: who, and when. The delay and the rollout don't count for a version that somebody approved; the signature, the backup and the health gate do. A version in `pin` is approved with that.

## In the administration

**⬆️ Updates** in the admin console, and in the Launcher under **Organisation**, shows the installed version, a new major version with what it changes, and what the updater did. An administrator can:

- approve a new major version, or take that back
- choose the hours, the days to wait, early versions, and whether updates come by themselves
- press **Look for updates** or **Update now**

Operators and auditors see it and change nothing. Administrators get a [notification](notifications.md) when a new major version is there and when an update didn't work. Every choice and every update is in **📜 Changes**.

The updater runs on the server, outside of the containers. Every five minutes it starts `update_console.py` in the Coordinator's container, gives it a report and gets the choices back. So a choice counts within a few minutes, and there is no way from the Coordinator to the server. A choice can't name a file, a release or a command: the updater installs only what NETTRADES signed.

- **The server's file wins.** What `updater.json` names can't be changed on the screen, which says so.
- **The last decision counts**, on the screen or on the server. After `rollback`, a new major version needs a new approval.
- **When the Coordinator doesn't answer,** its last choices count, and updates go on.

## Your choices

Most of them are on the screen above. `/etc/nettrades/updater.json` fixes them on the server, and has a few more. What neither says has the value on the right. A file with a mistake stops the updates and says so: it never falls back to a default you didn't want.

| Setting | Meaning | Without it |
|---|---|---|
| `automatic` | `false`: only when a person starts an update | `true` |
| `window_start`, `window_end` | Hours in which an update may start, local time. They may go past midnight. | `"02:00"`, `"04:00"` |
| `defer_days` | Days to wait after a release, 0 to 30. A security release waits 7 days at most. | `0` |
| `channel` | `"stable"`, or `"early"` to try versions first | `"stable"` |
| `pin` | Stay at one version, for example `"1.4.2"` | none |
| `feed` | Your own copy of the releases: an `https://` address or a folder (`file:///srv/nettrades`) | NETTRADES on GitHub |
| `gate_minutes` | How long a started version has until it is healthy, 1 to 120 | `15` |

The updater uses the computer's proxy settings and trusted certificates.

## What happens in an update

1. **Check.** The signature, the version, the space on the disk, and that the Coordinator is healthy now. Then all downloads: the files, compared with their signed checksum, and every image by its digest. An image that the release doesn't name is refused. The Coordinator works normally all this time.
2. **Backup**, with `scripts/backup.sh`.
3. **Replace** the files, then the services. The new version brings the database up to date before it answers. This waits a few seconds at most for a table that is in use, and builds new indexes while others read and write. The Coordinator doesn't answer for a few minutes.
4. **Health gate** (`scripts/update-gate.sh`): every check of `verify-deployment.sh`, and one answer of the model.

When something fails:

| Where | What happens |
|---|---|
| In step 1 or 2 | Nothing was changed. The next try is in the next night. |
| In step 3 or 4 | The files and services of the previous version come back, and pass the same gate. |
| The power goes, or the computer restarts | `nettrades-updater-recover` goes back when the computer starts. |
| A version fails on three nights | The updater waits for the next version. |
| The previous version doesn't start either | The updater says so and tries again. It names the backup, but doesn't restore it by itself: that would throw away what people did since. A person decides, with `scripts/restore.sh`. |

The database stays as it is when the updater goes back. Every release works with the tables of the next one (see [the rules for migrations](https://github.com/nettrades/nettrades-platform/blob/main/deploy/docker/migrations/README.md)).

`.env`, `secrets`, models, certificates and databases belong to the installation. A release that contains one of them is refused.

## Without a connection to the internet

Copy the release's folder and its images into your network. Check the release where you downloaded it, then install it:

```bash
scripts/nettrades-updater verify /media/usb/v1.5.0
scripts/nettrades upgrade --from=/media/usb/v1.5.0
```

The images have to be reachable under the names in the release, for example through a registry mirror in Docker's settings. One file with the images inside is not built yet.

## What a release consists of

**A patch of version 1 after 2.0.0 is out:** don't mark it as the "latest release" on GitHub. The Launcher learns from that mark that there is a version 2, and finds the patches of its own version beside it (#629).

| File | What it is |
|---|---|
| `coordinator-release.json` | Version, channel, date, oldest version it can follow, checksum of the bundle, every image by digest |
| `coordinator-release.json.sig` | Its Ed25519 signature |
| `nettrades-coordinator-….tar.gz` | Compose files, scripts, settings, and the updater itself |
| `coordinator-stable.json` | The newest release of each major version, and the share of installations that get it now. Not signed, so the share can grow; it can only make an installation wait. The updater reads the one of the latest release: a patch for an older major version has to be put into that one too. |

## Making a release

One tag releases the Launcher and the Coordinator. GitHub builds everything into a draft; nothing reaches an installation before a maintainer has signed and published it.

1. **Raise the version** in `launcher/package.json` and in `scripts/release/release.json`, in one pull request. A test fails when they differ. `release.json` says what a person has to decide:

    | Field | Meaning |
    |---|---|
    | `min_from_version` | The oldest version that can be updated to this one |
    | `security` | `true`: installations wait 7 days at most |
    | `disk_gigabytes` | Space for all images, unpacked. An installation with less doesn't start the update |
    | `changes` | For a new major version: each thing that works differently, in a sentence. The administrator reads them before approving it |

2. **Push the tag** `v1.5.0`, and approve the environment `release` when GitHub asks. `release.yml` makes the draft and the Launcher's installers; `coordinator-release.yml` builds each image for x86 and ARM, stops at a critical problem that has a repair already, and puts the files above into the draft.
3. **Sign** on the computer that holds the key: `scripts/sign-update-metadata.sh v1.5.0 /media/key/nettrades.pem`. It shows what it signs, for the Launcher on Linux and for the Coordinator, and refuses a key that installations don't know.
4. **Review and publish** the draft. 10% of the installations get it first, 50% after 2 days and all after 5. Run the workflow *Update rollout* with 0 to stop it.

**Once, before the first release:** make the key pair with `scripts/make-update-signing-key.sh`. The private half stays offline; the public half goes into `nettrades-updater/internal/updater/key.go` and `launcher/update-signing-key.js`. Without it the workflow stops before it builds anything for the Coordinator. The first release also makes the images' pages on GitHub, which are private at first: the workflow's last job names each one that has to be made public.

**Try it without publishing anything:** `scripts/testing/try-coordinator-release.sh amd64` makes a complete release with a registry on your computer and a key that is thrown away. A pull request that changes how releases or images are made does the same on both kinds of processor.

## Where things are

| Place | Content |
|---|---|
| `nettrades-updater/internal/updater` | The updater, with its tests |
| `src/core/updates.py`, `src/core/update_console.py`, `launcher/updates-admin.js`, migration `0039` | The administration's screen |
| `/var/lib/nettrades-updater` | What it remembers: `state.json`, `history.jsonl`, the files of the previous version |
| `deploy/systemd/nettrades-updater*` | The timer, the update, the recovery at start-up |
| `scripts/test-coordinator-update.sh` | Updates of a small installation with real Docker, including a broken version, a failed migration and a power cut |

The updater runs as the account that owns the installation, not as root.
