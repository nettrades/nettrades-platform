# Launcher Architecture

The Launcher is an Electron program. On a person's own computer it needs no Docker, no WSL and no copy of the source. On a computer with a Coordinator it also installs, updates and looks after that. [What each screen does](../user/launcher.md) is for the people who use it; this page is for those who change it.

## What runs

- **The main process** (`launcher/main.js` and `launcher/main/`) starts the NODE's program, keeps the settings and answers the page.
- **The page** (`launcher/index.html` and `launcher/page/`) is what a person sees. It has no access to files, programs or keys. It can only ask for what `launcher/preload.js` lists.
- **The NODE's program** `nettrades-node` (Go) downloads models, checks that they fit into the memory, runs the engine and serves the local API. The Launcher starts it, or uses the one that runs in the background. [More about it](node-architecture.md).

The settings are in `config.json` in the Launcher's own data folder. The token of the local API is in the keychain of the system, or in a file that only the person can read. The chat keeps no history yet (#9).

## Where to find what

| Folder or file | What is in it |
|---|---|
| `main/` | One file for each subject. `context.js` has `registerSafe`, which every answer to the page goes through. The list is at the top of `main.js` |
| `preload.js` | Two tables: `REQUESTS`, what the page may ask for, and `NEWS`, what it is told |
| `page/` | The screens. `shell.js` has the list of screens and the menu, `parts.js` the building blocks (`h`, `fill`, `action`, `ask`, `openDialog`, ...), `start.js` starts the page |
| `styles/` | `base.css` has all the colours of both themes; the other files use its names |
| `*.js` beside `main.js` | Parts without a window: rules, checks and texts, each with unit tests. Panels such as `model-rule.js` and `people-admin.js` are shared with the Coordinator's admin console |
| `test/` | Unit tests |
| `test-e2e/` | Tests that open the real page in Electron with a stand-in for the main process |

A NODE works without a Coordinator. So only the files for a Coordinator on this computer use its folder, its `.env` or Docker: `coordinator-host.js`, `coordinator.js`, `deploy.js`, `containers.js`, `backups.js`, `docker-models.js`, `join-tokens.js` and `vpn.js`. `test/node-path.test.js` checks this for every other file, also through what it requires.

## Adding a screen

1. Add it to `SCREENS` in `page/shell.js`: its name, and words that somebody may type to find it. The menu, the tabs and **Ctrl+K** take it from there.
2. Write `views['its-id'] = () => h('div', {}, head('Title', 'One sentence'), ...)` in a file in `page/`. For a new file, add a `<script>` line in `index.html` before `page/start.js`.
3. If it needs something new from the main process: `registerSafe('channel', ...)` in a file in `main/`, and a line in `REQUESTS` in `preload.js`. Check every value that comes from the page.
4. If all people need it, add it to `SIMPLE_SCREENS` in `view-level.js`. The others appear after **Show all screens**.
5. Give its requests an answer in `test-e2e/every-screen-stub-preload.js`, and run `npm test`.

These rules are tested:

- Text goes into the page as text, never as HTML. The Content Security Policy also blocks HTML strings, inline scripts and inline styles.
- Every request in the page has a line in `preload.js` and an answer in `main/`, and the other way round.
- `test:every-screen` opens each screen in both themes, in the usual and the smallest window, on a computer with a Coordinator, on a new one, and where nothing answers. Nothing may be cut off, unnamed or hard to read ([WCAG 2.2 AA](https://www.w3.org/TR/WCAG22/#contrast-minimum)). With `SHOTS=folder` it saves the pictures, which is how those in the README were made.
- `test:csp` clicks every button.
- No file is longer than 650 lines.

## Will the model fit?

The NODE's program reads the graphics cards and their memory. For each model the Launcher says whether it runs well on this computer. One that doesn't fit isn't started, unless the person allows it under **Settings, Models**.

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

- An update downloads in the background and installs the next time NETTRADES quits or restarts.
- The Launcher restarts by itself only when the person asked for it: **Settings, Updates, Restart by itself at night**, off at first, with the hours. It then waits until nobody has used the computer for 15 minutes, and until no answer, download or installation is on its way.
- Once a downloaded update has waited 24 hours, the Launcher shows a notice: "Restart to finish the update to NETTRADES X. It also installs when you close the app." The notice offers **Restart now** and **Later**, and it blocks nothing. Later hides it until the Launcher starts again.
- **Restart now** waits while a chat or a model download is still running, and says so.
- **Settings, Updates** shows whether automatic updates are on, the version, the last check and any update ready, with **Restart now**. **Downloads** shows how far one is. A person can't turn updates off.
- For a Coordinator on this computer the same screen shows what its own updater says, and starts an update. [Its hours are set on the server](coordinator-updates.md).
- Only an administrator can turn automatic updates off, by managed policy:
  - **Windows:** the `AutoUpdate` value, a `REG_DWORD` set to `0`, under `HKLM\SOFTWARE\Policies\NETTRADES\Launcher` (Group Policy or Intune).
  - **Linux:** `/etc/nettrades/launcher-policy.json`, containing `{"autoUpdate": false}`.
  - **macOS:** `/Library/Application Support/NETTRADES/launcher-policy.json`, with the same content (MDM).

  The policy file is obeyed only if it and its folder are owned by root and no one else can write to them. Settings then says "turned off by your administrator". The environment variable `NETTRADES_DISABLE_AUTO_UPDATE=1`, set by an administrator for the service or the session, also still turns updates off.

### Updates in an organisation

On a computer that joined a Coordinator, the organisation decides too (#321). Under **Settings, NETTRADES on people's computers**, an administrator chooses:

- whether those computers update by themselves (yes at first);
- how many days they wait with a new version after it came out, 0 to 30 (0 at first). That leaves time to try it on a computer that doesn't belong to the organisation.

The NODE gets the rule with each heartbeat and keeps it, so it also holds without a connection. The Launcher asks the NODE each time before it looks for an update:

| What the NODE says | What the Launcher does |
|---|---|
| Update by themselves, no wait | As on any other computer |
| Wait N days | Shows the version and the day it comes. Downloads nothing before |
| Don't update | Looks for nothing, and says that the organisation decides |
| Joined, but the rule didn't come yet or can't be read | Looks for nothing until it does |

A new major version comes to these computers after their Coordinator has it, so an administrator approves it once, on the Coordinator, and nobody approves twice (ADR-041, decision 6). Until then the patches of the installed version go on. The Launcher shows the new version without a button. While the Coordinator's version isn't known, because no updater runs beside it, the person is asked as on a computer of their own.

An update that was already downloaded when the rule came still installs when NETTRADES closes. The rule can only hold back an update. It can't turn on updates that this computer's own managed policy turned off. The file itself still comes from GitHub, with the same checks of its signature.

### Signing a Linux release (maintainer)

1. Once: `scripts/make-update-signing-key.sh /secure/place/release.key`. Paste the printed public key into `launcher/update-signing-key.js` and merge it. Keep the private key offline, with a backup: Launchers in the field accept only this key.
2. For each release, after the draft is built and before publishing it: `scripts/sign-update-metadata.sh vX.Y.Z /secure/place/release.key`. It downloads each `latest-linux*.yml` from the draft, shows what it signs, signs it, checks the signature and uploads the `.sig` files.
3. Publish the release.

The staged rollout percentage (`stagingPercentage`, changed later by `rollout.yml`) is not signed, so widening or pausing a rollout needs no new signature. A change to the version or the hashes does.
