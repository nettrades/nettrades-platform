# Archive — Handoff and State Documents

THIS IS JUST FOR REFERENCE PURPOSES

# DEMO tested distributed sovereign inference across heterogeneous hardware, with fail-loud failover - DONE

**Purpose:** Historical record of the NETTRADES distributed-inference demo. These
files are preserved so that future agents and developers encountering the same
infrastructure, compiler, routing, or failover problems can find the fix without
rediscovering it from scratch.

**These are not authoritative for current code.** They record what was true at
the time of writing. [`docs/developer/overview.md`](../developer/overview.md) says
where to look for the state of today.

---

## Reading order (newest first)

| File | Date | Supersedes | Notes |
|---|---|---|---|
| `TRANSITIONS-2026-12.md` | 2026-12 | — | The checklists of the demo (done), and an earlier plan for what came next. |
| `CURRENT-STATE-2026-11-29.md` | 2026-11-29 | all handoffs | What ran on that day. Dated **after** the last handoff. |
| `HANDOFF-2026-10-31.md` | 2026-10-31 | HANDOFF-2026-10-29 | Most recent handoff. Records the demo as 3/4 verified, with Claim 2 blocked by a PCIe D3hot hardware fault. |
| `HANDOFF-2026-10-29.md` | 2026-10-29 | HANDOFF-2026-10-27 | ROCm header patches and the AMD RPC rebuild. |
| `HANDOFF-2026-10-27.md` | 2026-10-27 | HANDOFF-2026-10-24 | The `install-spoke.sh` "landmine" list (11 hardening items). |
| `HANDOFF-2026-10-24.md` | 2026-10-24 | HANDOFF-2026-10-23 | V100 Volta constraints; deletion of `deploy-v100-hub.sh`; introduction of `phase-inference.sh`. |
| `HANDOFF-2026-10-23.md` | 2026-10-23 | HANDOFF-2026-10-19 | Multi-session code fixes (idempotent `register_node`, `_find_warm_spare`, `record_heartbeat`, drain handling). |
| `HANDOFF-2026-10-19.md` | 2026-10-19 | — | First handoff in this series. iLO recovery, Ubuntu install via virtual media. |
| `DEMO-STATE.md` | pre-demo | — | The four demo claims with exact commands and expected output. Useful for rehearsals. |

If two files disagree, the newer date wins. `CURRENT-STATE.md` wins over all.

---

## Open items that are still documented here (not yet resolved in code)

These are *real* open items as of the most recent handoff. If you are working
on the codebase and any of these still apply, address them before adding new
features.

### 1. `install-spoke.sh` is still the vanilla version

`HANDOFF-2026-10-27.md §3` lists **eleven** hardening items required before
`install-spoke.sh` can be re-run safely. `HANDOFF-2026-10-31.md §5.1` records
that **eight** of those items are still missing from the script on disk.

**Re-running `install-spoke.sh --force` on a working AMD rig will destroy it.**
The AMD rig referenced in these documents was hand-patched; the repo script
does not reproduce it.

Items still missing (from `HANDOFF-2026-10-31.md §5.1`):

- [ ] §3.2 `apt purge rocminfo`
- [ ] §3.4 `export HIP_DEVICE_LIB_PATH`
- [ ] §3.5 `CMAKE_PREFIX_PATH=/opt/rocm`
- [ ] §3.6 symlink `hipcc` / `hipconfig` to `/usr/local/bin`
- [ ] §3.8 `--skip-build` looks at `build/bin/`, not `/usr/local/bin/`
- [ ] §3.9 `git clone --depth 1` without tag pin
- [ ] §3.10 `LD_LIBRARY_PATH` in systemd unit
- [ ] §3.11 `HSA_OVERRIDE_GFX_VERSION` in systemd unit

### 2. Obsolete scripts still in `scripts/`

`HANDOFF-2026-10-31.md §8.2–8.4` identifies four scripts that should be moved
to `attic/` or deleted:

- `scripts/migrate-to-gpu.sh`
- `scripts/phase-add-gpu.sh`
- `scripts/install-odoo-modules-OLD.ps1`
- `scripts/add-wireguard-user.sh` (also has a hardcoded IP — fix or delete)

### 3. `scripts/lib/verify.sh` exists but is not wired in

`HANDOFF-2026-10-31.md §8.5`: the verification gates exist but are not invoked
by `phase-deploy.sh`, `phase-modules.sh`, or `install-spoke.sh`. Wiring them
in would have caught most of the ~35 bugs in `BUG-CATALOG.md` at the phase
where they occurred.

### 4. HAL files have no callers

`HANDOFF-2026-10-31.md §8.6`: `scripts/vendor/*.py` and `scripts/lib/detect.py`
exist but nothing references them. `install-spoke.sh` still does inline
hardware detection. This is Phase 2 of the "Deployable on Any Hardware" plan.

---

## Claim 2 status — contradiction between handoff and CURRENT-STATE

`HANDOFF-2026-10-31.md` (2026-10-31) records Claim 2 (distributed RPC across
six AMD GPUs) as **blocked** by a PCIe D3hot fault on `card6`.

`CURRENT-STATE.md` (2026-11-29) records Claim 2 as **passed**.

Both are correct for their dates. The D3hot fault was cleared (or the card was
replaced, excluded, or the demo proceeded on five GPUs) between the last
handoff and the current-state snapshot. The four-claim pass in
`CURRENT-STATE.md` is the demo that was actually delivered.

---

## Placeholder convention

All handoffs use angle-bracket placeholders instead of real network
identifiers. The full set:

| Placeholder | Replaced value |
|---|---|
| `<HUB-LAN-IP>` | V100 server LAN address |
| `<HUB-ALT-IP>` | V100 alternate-NIC address |
| `<ILO-IP>` | V100 iLO management address |
| `<ILO-FACTORY-IP>` | V100 iLO factory-default address |
| `<WORKER-LAN-IP>` | AMD rig LAN address |
| `<WORKER-HOSTNAME>` | AMD rig hostname |
| `<DEV-LAN-IP>` | Windows dev PC LAN address |
| `<DEV-HOSTNAME>` | Windows dev PC hostname |
| `<ROUTER-IP>` | Router LAN address |
| `<ROUTER-MODEL>` | Router make and model |
| `<SUBNET>` | LAN subnet (e.g. `192.168.1.0/24`) |
| `<REMOTE-HOST>` / `<CONTABO-IP>` | Remote host (Contabo) address |
| `<operator>` | Unix user account on the V100 |
| `<user>` | Generic SSH user on hub or spoke |
| `<PCI-BDF>` | PCI bus:device.function address (e.g. `0000:13:00.0`) |
| `<MDNS-NAME>` | mDNS service name (e.g. `NETTRADES-v100-subhub`) |
| `<token>` / `<ROTATED-TOKEN>` | Generated spoke registration token |

If you find a real value where a placeholder should be, fix it before
checking in.

---

## Encoding note

These documents contain em-dashes and other Unicode punctuation. If your
editor shows `�` where a `—` should be, the file has been saved with the
wrong encoding. Re-save as UTF-8.

---

## Adding a new handoff

When a work session is done, append a new entry following the pattern at the
bottom of the most recent handoff:

```markdown
## YYYY-MM-DD — [one-line summary]

### Completed
- [Work item]: [file:line or command], [verification result]

### Verified
- [Command]: [observed result]

### Blocked / needs input
- [Question for the developer]

### Next session should start with
- [Specific work item]