# Launcher Architecture

The NETTRADES Launcher (Electron) is the primary entry point. It operates in two modes.

## 1. Local Mode (Default — the mass-market Node)

- **Install:** signed `.exe` / `.dmg` / `.AppImage` / `.deb`. No Docker, no WSL, no repo clone.
- **State:** SQLite WAL (`~/.nettrades/node.db`) — `journal_mode = WAL`, `synchronous = NORMAL`, 5s busy timeout.
- **Secrets:** OS keychain (DPAPI / Keychain / Secret Service).
- **Inference:** spawns the bundled `nettrades-node` daemon (Go) from `~/.nettrades/bin/`. The daemon spawns `llama-server` (arguments as an array, never a shell string). The Launcher polls the daemon's `/health` until ready.
- **UI:** serves `nettrades-ui` at `https://<domain>/chat` and `/admin` (and on `127.0.0.1:3002`).
- **First run:** creates `node.db`, generates a local admin token (shown once), launches the model catalog. Zero prompts.

## 2. Coordinator Mode (Enterprise)

- The user provides a Coordinator URL (e.g., `https://ai.company.com`).
- The Launcher acts as a thin client, authenticating via OIDC/API Key.
- Inference requests route to the Coordinator's LangGraph API, which handles RBAC and load balancing.

## Hardware Detection & Admission Control

The Go daemon probes hardware (NVML for NVIDIA, `rocm-smi` for AMD, sysfs for Intel, IOKit for Apple) and reports VRAM to the Launcher. The Launcher displays a green/amber/red badge.

**Crucial invariant:** the Launcher refuses to start a model that would exceed detected VRAM (Weights + KV Cache) unless the user explicitly overrides it.

## Update Mechanism

`electron-updater` checks the published GitHub Releases every 6 hours (`launcher/updater.js`). Releases are built as drafts; nothing reaches users until a maintainer publishes one.

- **Windows:** the installer is code-signed, and the updater re-runs it silently.
- **macOS:** the app is Developer-ID signed and notarized; auto-update requires both.
- **Linux (AppImage), #193:** AppImages carry no code signature, so the update metadata is signed instead. Each release's `latest-linux.yml` (and `latest-linux-arm64.yml`) gets a `.sig` file: an Ed25519 signature over the version and the SHA-512 hashes in it. The signing key is kept by a maintainer, outside the build system. After downloading an update, the Launcher (`launcher/update-signature.js`):
  1. fetches the metadata and its signature for that version;
  2. checks the signature with the public key built into the Launcher (`launcher/update-signing-key.js`);
  3. checks the downloaded AppImage's SHA-512 is one of the signed hashes.

  Only then may the update install. Until a public key is built in, Linux automatic updates stay off.

### When an update installs (ADR-041)

- An update downloads in the background and installs the next time NETTRADES quits or restarts. The Launcher never restarts by itself.
- Once a downloaded update has waited 24 hours, the Launcher shows a notice: "Restart to finish the update to NETTRADES X. It also installs when you close the app." The notice offers **Restart now** and **Later**, and it blocks nothing. Later hides it until the Launcher starts again.
- **Restart now** waits while a chat or a model download is still running, and says so.
- Settings → Updates shows whether automatic updates are on, the version, the last check and any update ready. It also has **Restart now** when an update is ready. It has no switch: a person can't turn updates off.
- Only an administrator can turn automatic updates off, by managed policy:
  - **Windows:** the `AutoUpdate` value, a `REG_DWORD` set to `0`, under `HKLM\SOFTWARE\Policies\NETTRADES\Launcher` (Group Policy or Intune).
  - **Linux:** `/etc/nettrades/launcher-policy.json`, containing `{"autoUpdate": false}`.
  - **macOS:** `/Library/Application Support/NETTRADES/launcher-policy.json`, with the same content (MDM).

  The policy file is obeyed only if it and its folder are owned by root and no one else can write to them. Settings then says "turned off by your administrator". The environment variable `NETTRADES_DISABLE_AUTO_UPDATE=1`, set by an administrator for the service or the session, also still turns updates off.

### Signing a Linux release (maintainer)

1. Once: `scripts/make-update-signing-key.sh /secure/place/release.key`. Paste the printed public key into `launcher/update-signing-key.js` and merge it. Keep the private key offline, with a backup: Launchers in the field accept only this key.
2. For each release, after the draft is built and before publishing it: `scripts/sign-update-metadata.sh vX.Y.Z /secure/place/release.key`. It downloads each `latest-linux*.yml` from the draft, shows what it signs, signs it, checks the signature and uploads the `.sig` files.
3. Publish the release.

The staged rollout percentage (`stagingPercentage`, changed later by `rollout.yml`) is not signed, so widening or pausing a rollout needs no new signature. A change to the version or the hashes does.