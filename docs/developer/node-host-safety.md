# NODE host safety and idle capacity

**Status:** design, for review. **Date:** 2026-12-17. **Applies to:** the NODE (single-machine engine, `nettrades-netsvc` + `llama-server`) and the GPU worker (`rpc-server`), and one Coordinator settings screen.

## 1. Problem

A NODE runs on someone's computer. Today it can take that computer over:

- The engine starts with `-ngl 99`, every layer on every GPU, and leaves no GPU memory for the desktop. Only a one-off check before loading (`launcher/vram-admission.js`) looks at memory at all.
- It runs at normal priority and polls the CPU while waiting (`--poll 50`).
- Nothing limits its system memory. When memory runs out, Linux may kill the desktop session instead of the engine.
- On Windows, long GPU work on the card that drives the monitor makes Windows reset the display driver after 2 seconds (Timeout Detection and Recovery).
- The GPU worker (`rpc-server`) has no limits at all.

In the November demo, the AMD rig running six GPU workers only stayed usable once Ubuntu was switched to headless mode by hand.

The opposite problem also exists. Office computers sit unused for hours: at night, at weekends, and during long meetings. A NODE that always holds back for a desktop nobody is using wastes that capacity.

## 2. Goals and non-goals

**Goals**

1. A NODE never makes its computer unusable, and never crashes it.
2. When nobody is using the computer, the NODE uses more of the GPU. When someone comes back, it gives the GPU back within about two seconds.
3. It works the same way on Windows, Linux and macOS, and on computers with no desktop at all.
4. It is simple and safe from a legal point of view (section 3).

**Non-goals**

- Turning the monitor off ourselves. The operating system does that. Reports show that forcing monitor power states is unreliable (monitors that blank without powering off, NVIDIA displays that never come back).
- Freeing the desktop's own GPU memory. That would mean stopping the display server.
- Learning anyone's usage pattern.

## 3. Legal by design: no record of anyone's activity

NETTRADES does not monitor people. The design avoids creating any data about a person's activity, so the monitoring rules for workers (UK GDPR, ICO guidance of October 2023) have nothing to apply to.

| Rule | How it is met |
|---|---|
| Signals are read live and forgotten | Idle seconds, locked/unlocked and session present are read every few seconds, used for one decision, and dropped. |
| Nothing about activity is stored | No history, no idle log, no learned pattern, no per-hour table. Mode changes are not logged at the default log level. |
| Nothing about activity leaves the computer | The NODE tells the Coordinator only its **capacity** (for example "GPU slots: 4, VRAM for work: 40 GB"). It never sends "in use", "away" or "locked". |
| Capacity is not turned back into presence | Capacity does drop when someone uses the computer, so the Coordinator keeps only each NODE's **latest** capacity (overwritten on every heartbeat, as `nettrades_rpc_node` does today). It never keeps a history of it, and no report shows it over time. |
| The schedule is about the organisation, not people | Working hours are set once for the whole organisation (or a group of machines), like office opening hours. |
| The operating system's own data stays where it is | On Windows, the NODE reads Windows' active hours (two numbers Windows already keeps) on that computer only. It never copies them anywhere. |

A one-paragraph notice for staff is in section 11. Whether that notice is needed is for each organisation's lawyer, but the design gives it nothing about individuals to disclose.

## 4. Signals the NODE reads

All signals are read by the background service (`nettrades-netsvc`) unless noted otherwise. Every signal has a safe default: if a signal can't be read, the NODE assumes someone is using the computer.

| Signal | Windows | Linux | macOS | No desktop (server) |
|---|---|---|---|---|
| **Idle seconds** (no keyboard or mouse) | The service can't see input from session 0, so the Launcher reports `powerMonitor.getSystemIdleTime()` every 5 s over its local API. Without the Launcher: unknown. | logind `IdleHint`/`IdleSinceHint` for graphical sessions. Fallback: GNOME `org.gnome.Mutter.IdleMonitor` on the user's bus. Electron's idle time is **not** used on Linux (it can read 0 on Wayland). | IOKit `HIDIdleTime` (readable by the service) | n/a |
| **Screen locked** | Service session-change notifications (`SERVICE_CONTROL_SESSIONCHANGE`: `WTS_SESSION_LOCK` / `UNLOCK`) | logind `LockedHint` | `CGSessionCopyCurrentDictionary` (via the Launcher) | n/a |
| **Anyone signed in at the console** | WTS session enumeration | logind: any active session of type `x11`/`wayland` on a seat | console user present | none means always available |
| **Quiet hours** | Organisation schedule (section 6), else Windows active hours: `HKLM\Software\Policies\Microsoft\Windows\WindowsUpdate` (`SetActiveHours`, `ActiveHoursStart`, `ActiveHoursEnd`), else `HKLM\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings` (`ActiveHoursStart`, `ActiveHoursEnd`) | Organisation schedule, else the NODE's local setting (Launcher → Settings → "Working hours of this computer") | as Linux | n/a |
| **On battery** | `GetSystemPowerStatus` | UPower `OnBattery` | IOKit power sources | n/a |
| **GPU temperature** | from the existing GPU probes (`internal/gpu`) | same | same | same |

**Linux has no "active hours" like Windows.** The Linux equivalent is the organisation schedule. If there is none, the local setting in the Launcher applies: one start and end hour, plus working days, Monday to Friday by default. The same setting exists on Windows and macOS. On Windows it is pre-filled from Windows' active hours.

**What counts as "the computer is in use":**
- **In use:** the console is unlocked and the last input was within the idle threshold.
- **Not in use:** the screen is locked, no one is signed in at the console, or there has been no input for longer than the threshold.
- **Remote sessions (RDP, SSH) do not count.** They don't use the local GPU for display.

## 5. Modes

| Mode | Enters when | Concurrent requests | Engine priority | Power cap (optional) |
|---|---|---|---|---|
| **Paused** | on battery; GPU above the temperature limit; the user pressed "Pause NETTRADES" | 0 (requests queue or go to another NODE) | low | lowest |
| **Shared** | the computer is in use, or a signal is unknown | 1 | low (`--prio -1`) | e.g. 70 % |
| **Available** | not in use for the idle threshold: 15 minutes by default, 2 minutes in quiet hours, at once if the screen is locked or no one is signed in | all slots the engine was started with | normal | none |

**Leaving Available is immediate.** The first input or an unlock moves the NODE to Shared within one poll (2 s):
- new requests are limited at once;
- requests already running finish, with no cut-off. Each request is short, and the engine priority is already low.

**Entering Available waits for the full threshold.** That way a short break never triggers it. Entering Shared has no wait.

**Dedicated machines** have no desktop or are marked "dedicated" by an admin. They are always Available, except when Paused.

### Why changing mode needs no engine restart

GPU memory for the desktop can't be freed while a desktop exists, so the memory reserve is **the same in every mode**. Only compute is shared differently. The engine is started once with the slots it needs when Available (`--parallel N`). The daemon's request gate, which already proxies `/v1/chat/completions`, admits 1 or N at a time according to the mode. A mode change is therefore instant and never reloads the model.

## 6. Organisation working hours (Coordinator)

There is one settings screen in nettrades-ui (admin role), stored in `nettrades_infra`:

- the organisation's time zone, working days and hours (several ranges per day are allowed), and closures and public holidays;
- groups of NODEs with their own hours (for example a night shift), or "dedicated" (always available);
- the minutes without input before a computer counts as free: 15 by default, 2 in quiet hours.

Each NODE fetches the schedule with its enrolment credential, keeps the last copy, and applies it locally. If the Coordinator can't be reached, the last copy applies. Times are evaluated in the schedule's time zone, so daylight-saving changes are handled by the time-zone database. The schedule is about the organisation, not about people (section 3).

The Coordinator also uses the schedule to plan large jobs (fine-tuning, batch embeddings) for quiet hours.

## 7. Safety limits (all modes)

| Limit | How | Default |
|---|---|---|
| GPU memory reserve | `llama-server --fit on --fit-target <MiB per GPU>` instead of `-ngl 99`. Supported per device by the pinned llama.cpp b13047. | 1536 MiB on a GPU that drives a display, 512 MiB on others. Windows values stay below 4096 (llama.cpp issue 20308). |
| Short GPU jobs on the display GPU | smaller `--ubatch-size` when a display GPU is used | 128 on a display GPU, 512 otherwise |
| CPU | `--prio -1` (low), `--poll 0` (no busy-waiting), `--threads` = physical cores − 2 (at least 1) | always |
| System memory | systemd `MemoryMax=` and `OOMScoreAdjust=500` on the engine and the GPU worker, so they are stopped first, not the desktop. Windows: a Job Object memory limit. | total RAM − 4 GiB |
| Temperature | Paused above the limit; back to the previous mode 10 °C below it | 85 °C, or the vendor limit if lower |
| Battery | Paused on battery | always |
| GPU power cap | `nvidia-smi -pl`, `rocm-smi --setpoweroverdrive` (admin rights; the service has them). Restored on stop. | off by default; admin setting |

**Which GPU drives a display:**
- NVIDIA: `nvidia-smi --query-gpu=display_active`.
- Linux generally: the DRM card with a connected connector (`/sys/class/drm/card*-*/status`).
- Windows: the adapter that owns the desktop (DXGI outputs).
- If it can't be determined, every GPU is treated as a display GPU.

## 8. Sleep

An idle computer may go to sleep:
- upstream GNOME suspends after 20 minutes on mains power (Fedora after 15);
- Ubuntu turns that off on mains power;
- Windows sleeps after its own timeout.

A sleeping NODE can't serve. The rule:

- **The NODE keeps the system awake only while it has work, and never keeps the screen on.**
  - Linux: a logind inhibitor `what=sleep:idle`, `mode=block`, held while a request is running or queued.
  - Windows: `PowerCreateRequest` + `PowerSetRequest(PowerRequestSystemRequired)`, never `PowerRequestDisplayRequired`.
  - macOS: an IOKit assertion `PreventUserIdleSystemSleep`.
- With no work, the inhibitor is released, and the computer sleeps as its owner configured.
- **Never on battery.**
- Admins who want NODEs available all night set "Keep awake during quiet hours" on the Coordinator. It is off by default, because it uses electricity.

## 9. GPU workers (`rpc-server`)

- The same safety limits apply (systemd limits and priority in `install-spoke.sh`).
- The worker reports a **budget**: free VRAM minus the reserve, per GPU. The Coordinator never places more layers than the budget.
- A running cluster can't give layers back instantly. On a mode change the worker reports its new budget, and the Coordinator uses it for the next placement. On first input, the worker also lowers its priority and its power cap at once.
- Machines used only as GPU workers should be "dedicated" (no desktop). The installer offers to boot them without a desktop (`systemctl set-default multi-user.target`), which is what was done by hand in November.

## 10. Settings summary

| Where | Setting | Default |
|---|---|---|
| Coordinator (admin) | working hours, time zone, holidays, groups | none, meaning Windows active hours or the local setting |
| Coordinator (admin) | idle minutes, quiet-hours idle minutes | 15 / 2 |
| Coordinator (admin) | keep awake during quiet hours | off |
| Coordinator (admin) | GPU power cap when Shared | off |
| Launcher (this computer) | Pause NETTRADES; working hours of this computer; dedicated | off / Mon–Fri 08–18 / off |

The organisation's settings take precedence over the local ones, except "Pause", which the person at the computer can always use.

## 11. Notice for staff (suggested text)

> NETTRADES uses spare capacity on this computer for the organisation's AI work. It checks, moment to moment, whether the computer is being used — like a screensaver does — and steps back when it is. It does not record when or how you use the computer, and it sends nothing about your activity anywhere.

## 12. Testing

- **Unit tests:** the mode state machine (every signal unknown gives Shared; entering Available waits for the threshold; leaving it is immediate; temperature and battery give Paused); schedule evaluation across time zones and daylight-saving changes; Windows registry parsing; and that the daemon never writes idle or lock data to logs or disk.
- **Integration:** the request gate admits 1 or N; a mode change doesn't restart `llama-server` (same process ID).
- **On real machines:**
  - V100 server and AMD rig (Ubuntu 24.04 desktop and headless): logind idle and lock hints, OOM order, desktop responsiveness under load;
  - RTX 5070 Ti PC: no display driver resets during generation, the power request shows in `powercfg /requests`, and sleep resumes when work ends.

## 13. Phases

1. **Safety limits** (section 7) for the engine and the GPU worker. Shared mode is the only mode.
2. **Modes and signals:** idle, lock, session, battery and temperature (sections 4–5) and sleep handling (section 8). Linux and Windows first.
3. **Coordinator schedule** (section 6) and the Launcher's local working hours. Windows active hours as the fallback.
4. **GPU worker budget** and the dedicated install option (section 9). The Coordinator plans large jobs for quiet hours.

## Sources

- llama.cpp: [llama-server manual (`--fit`, `--fit-target`)](https://manpages.debian.org/unstable/llama.cpp-tools/llama-server.1.en.html), [issue 20308 (Windows fit-target overflow)](https://github.com/ggml-org/llama.cpp/issues/20308)
- Windows: [Timeout Detection and Recovery](https://learn.microsoft.com/en-sg/WINDOWS-HARDWARE/DRIVERS/display/timeout-detection-and-recovery), [manage device restarts and active hours](https://learn.microsoft.com/windows/deployment/update/waas-restart), [active hours registry values](https://www.ghacks.net/2016/04/08/windows-10-active-hours/), [session lock notifications for services](https://devblogs.microsoft.com/oldnewthing/20060104-50/?p=32783)
- Linux: [org.freedesktop.login1 (IdleHint, LockedHint, Inhibit)](https://man7.org/linux/man-pages/man5/org.freedesktop.login1.5.html), [KDE thread on logind idle time](https://mail.kde.org/pipermail/plasma-devel/2019-May/098251.html), [KDE bug 449488 (idle time 0 on Wayland)](https://bugs.kde.org/show_bug.cgi?id=449488), [Ubuntu: AC suspend off by default](https://bugs.launchpad.net/bugs/1759008), [Fedora: GNOME suspends after 15 minutes on AC](https://discussion.fedoraproject.org/t/gnome-suspends-after-15-minutes-of-user-inactivity-even-on-ac-power/79801)
- Screen blanking reports: [Red Hat bug 2023064](https://bugzilla.redhat.com/show_bug.cgi?id=2023064), [NVIDIA black screen after DPMS](https://universal-blue.discourse.group/t/gnome-wayland-nvidia-dpms-screen-blanking-should-be-disabled-by-default-black-screen-issue/11461)
- Prior art: [HTCondor desktop policy (15 minutes idle)](https://research.cs.wisc.edu/htcondor/uwcs/policy.html), [Windows intelligent active hours](https://support.microsoft.com/windows/get-updates-when-you-re-away-from-your-pc-with-active-hours-in-windows-09b5376c-7647-4361-1423-c29aa692a8c4)
- Law: [ICO, data protection and monitoring workers](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/employment/monitoring-workers/data-protection-and-monitoring-workers/)
