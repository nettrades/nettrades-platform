# NODE host safety and idle capacity

**Status:** design, for review. **Date:** 2026-12-17 (revision 2: use cases added, gaps fixed). **Applies to:** the NODE (single-machine engine, `nettrades-node` + `llama-server`), the GPU worker (`rpc-server`), the Launcher settings screen and one Coordinator settings screen.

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
3. It works the same way on Windows, Linux and macOS, on computers with no desktop, and **on a NODE with no Coordinator at all**.
4. It is simple and safe from a legal point of view (section 3).
5. Every behaviour can be seen and adjusted on a settings screen, so the people running NODEs can understand and fix problems themselves (section 11).

**Non-goals**

- Turning the monitor off ourselves. The operating system does that. Reports show that forcing monitor power states is unreliable (monitors that blank without powering off, NVIDIA displays that never come back).
- Freeing the desktop's own GPU memory. That would mean stopping the display server.
- Learning anyone's usage pattern.

## 3. Legal by design: no record of anyone's activity

NETTRADES does not monitor people. The design avoids creating any data about a person's activity, so the monitoring rules for workers (UK GDPR, ICO guidance of October 2023) have nothing to apply to.

| Rule | How it is met |
|---|---|
| Signals are read live and forgotten | Idle seconds, locked/unlocked, session present and "an app is keeping the display on" are read every few seconds, used for one decision, and dropped. Only yes/no answers are used: never the names of apps. |
| Nothing about activity is stored | No history, no idle log, no learned pattern, no per-hour table. Mode changes are not logged at the default log level. |
| Nothing about activity leaves the computer | The NODE tells the Coordinator only its **capacity** (for example "GPU slots: 4, VRAM for work: 40 GB"). It never sends "in use", "away" or "locked". |
| Capacity is not turned back into presence | Capacity does drop when someone uses the computer, so the Coordinator keeps only each NODE's **latest** capacity (overwritten on every heartbeat, as `nettrades_rpc_node` does today). It never keeps a history of it, and no report shows it over time. |
| The reason for a mode is shown only on that computer | The Launcher shows "Shared: this computer is in use" to the person sitting at it (section 11). The Coordinator never sees the reason. |
| The schedule is about the organisation, not people | Working hours are set once for the whole organisation (or a group of machines), like office opening hours. |
| The operating system's own data stays where it is | On Windows, the NODE reads Windows' active hours (two numbers Windows already keeps) on that computer only. It never copies them anywhere. |

A one-paragraph notice for staff is in section 12. Whether that notice is needed is for each organisation's lawyer, but the design gives it nothing about individuals to disclose.

## 4. Signals the NODE reads

All signals are read by the background service (`nettrades-node`) unless noted otherwise. Every signal has a safe default: if a signal can't be read, the NODE assumes someone is using the computer.

| Signal | Windows | Linux | macOS | No desktop (server) |
|---|---|---|---|---|
| **Idle seconds** (no keyboard or mouse) | The service can't see input from session 0, so the Launcher reports `powerMonitor.getSystemIdleTime()` over its local API, every 10 s while nobody touches anything, and at once when somebody does. The Launcher starts at sign-in, in the tray. Without the Launcher: unknown. | logind `IdleHint`/`IdleSinceHint` for graphical sessions. Fallback: GNOME `org.gnome.Mutter.IdleMonitor` on the user's bus. Electron's idle time is **not** used on Linux (it can read 0 on Wayland). | IOKit `HIDIdleTime` (readable by the service) | n/a |
| **An app is keeping the display on** (video call, video, presentation) | `CallNtPowerInformation(SystemExecutionState)` has `ES_DISPLAY_REQUIRED`. It needs no admin rights. | logind `BlockInhibited` contains `idle` (video players, browsers playing video and presentation apps take this inhibitor). | `pmset -g assertions`: `PreventUserIdleDisplaySleep` is 1. | n/a |
| **Screen locked** | Service session-change notifications (`SERVICE_CONTROL_SESSIONCHANGE`: `WTS_SESSION_LOCK` / `UNLOCK`) | logind `LockedHint` | `CGSessionCopyCurrentDictionary` (via the Launcher) | n/a |
| **Anyone signed in at the console** | WTS session enumeration | logind: any active session of type `x11`/`wayland` on a seat | console user present | none means always available |
| **Quiet hours** | Organisation schedule (section 6), else the Launcher's working hours, which are pre-filled from Windows active hours: `HKLM\Software\Policies\Microsoft\Windows\WindowsUpdate` (`SetActiveHours`, `ActiveHoursStart`, `ActiveHoursEnd`), else `HKLM\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings` (`ActiveHoursStart`, `ActiveHoursEnd`) | Organisation schedule, else the Launcher's working hours | as Linux | n/a |
| **On battery** | `GetSystemPowerStatus` | UPower `OnBattery` | IOKit power sources | n/a |
| **GPU temperature and free memory** | from the existing GPU probes (`internal/gpu`) | same | same | same |

**Linux has no "active hours" like Windows.** The Linux equivalent is the organisation schedule. If there is none, the Launcher's working hours apply: one start and end hour, plus working days, Monday to Friday by default. The same setting exists on Windows and macOS.

**What counts as "the computer is in use":**
- **In use:** the console is unlocked, and either the last input was within the idle time or an app is keeping the display on. A two-hour video call with no typing still counts as in use.
- **Not in use:** the screen is locked, no one is signed in at the console, or there has been no input for longer than the idle time and nothing is keeping the display on.
- **Remote sessions (RDP, SSH) do not count.** They don't use the local display.

## 5. Modes

| Mode | Enters when | Work from others (Coordinator) | Requests made on this computer | Engine priority | Power cap (optional) |
|---|---|---|---|---|---|
| **Paused** | GPU above the temperature limit; on battery; the user pressed "Pause NETTRADES" | none (requests go to another NODE or wait) | Temperature: none. Battery: one at a time, as in Shared. Pause: those of the person in the Launcher; other programs are refused, because they would start the model again | low | lowest |
| **Shared** | the computer is in use, or a signal is unknown | 1 at a time | 1 at a time | low | e.g. 70 % |
| **Available** | not in use for the idle time (section 5.2) | all slots | all slots | normal | none |

**Dedicated machines** have no desktop, or are marked "dedicated" on a settings screen. They are always Available, except when Paused.

**Idle boost off.** If an admin turns idle boost off (section 6), the NODE never enters Available. It switches only between Shared and Paused. The safety limits (section 7) stay on whatever the setting.

**Pause** can be chosen for 1 hour, until tomorrow, or until resumed, so a forgotten pause doesn't last for ever. It stops the model, so that the memory of the GPU is free for a game or another program.

### 5.1 When someone comes back

A computer has been idle for 2 hours and the NODE is Available. Someone moves the mouse.

**Default: share the GPU, no unload.** Within one poll (2 seconds):
1. The request gate admits only 1 request at a time. New requests beyond that go to other NODEs or wait.
2. The engine's process priority is lowered at once (`setpriority` / `SetPriorityClass` on the running `llama-server`), and the power cap is applied if one is set.
3. Requests that are already running carry on to the end. They are short (usually seconds), and on the display GPU they run in small batches (section 7), so the desktop stays smooth.
4. **The model stays loaded.** There is no drain and no reload. The next time the computer is idle, the NODE is back to full speed at once.

This works because the GPU memory the desktop needs is **reserved in every mode** (section 7). The monitor never lost its memory, so there is nothing to give back. What the person gets back is GPU **time**.

**Option: free GPU memory when someone uses the computer** ("When this computer is in use: share the GPU / free GPU memory"). This is for computers where people run programs that need a lot of GPU memory: games, 3D, video editing, their own AI tools. When someone comes back:
1. New requests are refused at once and go to other NODEs.
2. Drain: running requests get up to 15 seconds to finish. After that they are stopped, and the Coordinator retries them on another NODE.
3. The model is unloaded, and all GPU memory except the engine's own small footprint is free.
4. When the computer is idle again, the model is reloaded. This takes from about 10 seconds to a minute, depending on model size and disk speed. The NODE reports no capacity until the model is ready.

**Automatic memory protection (both settings).** If another program's GPU memory use grows so far that the free memory on a GPU falls below 256 MiB, the NODE drains and unloads as above, even with "share the GPU". It reloads only once the computer is idle again. This protects someone who starts a game without changing any setting.

### 5.2 Idle time: why 15 minutes, and why 2 minutes in quiet hours

The idle time is how long the computer must go without input before the NODE takes it as free. **It has nothing to do with draining or reloading.** With the default setting, nothing is reloaded at all.

It is a guess about whether the person has really gone:
- **15 minutes in working hours.** People at their desks often go minutes without touching the mouse: reading, on the phone, thinking. A short idle time would make the NODE switch back and forth all day. HTCondor, which has done this on university desktops for decades, uses 15 minutes.
- **2 minutes in quiet hours.** At 21:00 a computer that has been idle for 2 minutes has almost always been left for the night. Waiting 15 minutes would waste 13 minutes of every evening on every computer.
- **At once when the screen is locked or nobody is signed in.** Both mean the person has left.

A wrong guess costs little. If someone comes back early, the NODE gives the GPU back within 2 seconds (section 5.1). So the idle times are **adjustable** on the Coordinator's settings screen, and in the Launcher for a NODE with no Coordinator:
- idle time in working hours: 5 to 120 minutes, 15 by default;
- idle time in quiet hours: 1 to 60 minutes, 2 by default, and never longer than the working-hours value.

With the "free GPU memory" option, a wrong guess costs more: a reload, and a model unloaded under someone who came back. The settings screen suggests longer idle times when that option is chosen (30 and 10 minutes).

### 5.3 Why a mode change needs no engine restart

GPU memory for the desktop can't be freed while a desktop exists, so the memory reserve is **the same in every mode**. Only compute is shared differently. The engine is started once with the slots it needs when Available (`--parallel N`). The daemon's request gate, which already proxies `/v1/chat/completions`, admits 1 or N at a time according to the mode. With the default setting, a mode change is therefore instant and never reloads the model. Only the "free GPU memory" option and the automatic memory protection unload it.

## 6. Settings: the Coordinator, the Launcher, and NODEs without a Coordinator

**Everything that makes a NODE safe runs on the NODE itself.** The safety limits, the signals, the modes, the request gate and the sleep handling don't need a Coordinator. A NODE on its own behaves exactly as a NODE in an organisation does.

There are two settings screens with **the same settings** (the full list is in section 10):

- **The Launcher's settings screen**, on each computer. It is the only screen for a NODE with no Coordinator.
- **The Coordinator's settings screen** in nettrades-ui (admin role), stored in `nettrades_infra`. It sets the values for the whole organisation and for groups of NODEs. It also has what only an organisation has:
  - the organisation's time zone, working days and hours (several ranges per day are allowed), and closures and public holidays;
  - groups of NODEs with their own hours (for example a night shift), or "dedicated" (always available).

**Which value applies:**
1. On an enrolled NODE, a value the Coordinator sets wins. The Launcher shows it greyed out, with "Set by your organisation".
2. A value the Coordinator leaves empty can be set in the Launcher.
3. Pause can always be used by the person at the computer.
4. With no Coordinator, the Launcher's values apply.

Each enrolled NODE fetches the settings with its enrolment credential, keeps the last copy, and applies it locally. If the Coordinator can't be reached, the last copy applies. Times are evaluated in the schedule's time zone, so daylight-saving changes are handled by the time-zone database. The schedule is about the organisation, not about people (section 3).

The Coordinator also uses the schedule to plan large jobs (fine-tuning, batch embeddings) for quiet hours.

Every setting on both screens has a one-line explanation under it, and a link to the troubleshooting table (section 11).

## 7. Safety limits (all modes, cannot be turned off)

| Limit | How | Default |
|---|---|---|
| GPU memory reserve | `llama-server --fit on --fit-target <MiB>` and no `-ngl`. In the pinned llama.cpp b13047, `--fit` only adjusts arguments that are not set, so the `-ngl 99` passed today stops it fitting the model. One value applies to every GPU; values per GPU are possible later. | 1536 MiB on a GPU that drives a display, 512 MiB on others. Windows values stay below 4096 (llama.cpp issue 20308). |
| Short GPU jobs on the display GPU | smaller `--ubatch-size` when a display GPU is used | 128 on a display GPU, 512 otherwise |
| CPU | low priority, `--poll 0` (no busy-waiting), `--threads` = physical cores − 2 (at least 1) | always |
| System memory | systemd `MemoryMax=` and `OOMScoreAdjust=500` on the engine and the GPU worker, so they are stopped first, not the desktop. Windows: a Job Object memory limit. | total RAM − 4 GiB |
| Temperature | No new answers above the limit; on again 10 °C below it ([how](node-architecture.md#the-temperature-limit-173)) | 85 °C |
| Battery | no work from others on battery | always |
| GPU memory protection | drain and unload when free GPU memory falls below 256 MiB (section 5.1) | always |
| GPU power cap | `nvidia-smi -pl`, `rocm-smi --setpoweroverdrive` (admin rights; the service has them). Restored on stop. | off by default; adjustable |

An admin can make the reserve **larger** (for example for computers with big monitors or several of them), but not smaller than the defaults.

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

- **While a request is running or a model is being downloaded, the NODE keeps the system awake, so the work isn't cut off.** It never keeps the screen on. The person can turn this off.
  - Linux: a logind inhibitor `what=sleep`, `mode=block`. Not `idle`, because some desktops then keep the screen on too. Where logind refuses it, the NODE says so once in its log, and the computer sleeps as its owner configured.
  - Windows: `PowerCreateRequest` + `PowerSetRequest(PowerRequestSystemRequired)`, never `PowerRequestDisplayRequired`.
  - macOS: an IOKit assertion `PreventUserIdleSystemSleep`, held by `caffeinate -i`.
- **With no work, the inhibitor is released**, and the computer sleeps as its owner configured.
- **Never on battery.**
- **"Keep awake during quiet hours"** keeps the computer awake in quiet hours even with no work, so it can be given work. It is off by default, because it uses electricity.
- **After waking up**, the NODE checks the engine with a short test request before reporting capacity again. Some GPU drivers lose the engine's GPU state over sleep. If the check fails, the engine is restarted.

## 9. GPU workers (`rpc-server`)

- The same safety limits apply (systemd limits and priority in `install-node.sh`).
- The worker reports a **budget**: free VRAM minus the reserve, per GPU. The Coordinator never places more layers than the budget.
- A running cluster can't give layers back instantly. On a mode change the worker reports its new budget, and the Coordinator uses it for the next placement. On first input, the worker also lowers its priority and its power cap at once.
- Machines used only as GPU workers should be "dedicated" (no desktop). `install-node.sh --dedicated` lets them start [without a desktop](gpu-worker.md#a-computer-that-only-computes).

## 10. Settings summary

Every setting below is on the Coordinator's settings screen and on the Launcher's (section 6). The organisation's values win on an enrolled NODE.

| Setting | Default | Range / choices |
|---|---|---|
| Idle boost (use more of the GPU when the computer is free) | on | on / off |
| Idle time in working hours | 15 min | 5–120 min |
| Idle time in quiet hours | 2 min | 1–60 min, not longer than the working-hours value |
| When this computer is in use | share the GPU | share the GPU / free GPU memory |
| Working hours (time zone, days, hours, holidays) | none: Windows active hours, else Mon–Fri 08:00–18:00 | Coordinator: organisation and groups. Launcher: this computer. |
| Dedicated (always available) | off | on / off; Coordinator: per group |
| Stay awake while it works (section 8) | on | on / off; never on battery |
| Keep awake during quiet hours | off | on / off |
| GPU power cap when Shared | off | off / percentage |
| Temperature limit | 85 °C | 60–85 °C |
| GPU memory reserve | 1536 MiB display GPU / 512 MiB others | only larger |
| Unload the model after no requests for | 60 min | 5 min – 24 h, or never |
| Pause NETTRADES (Launcher only) | not paused | 1 hour / until tomorrow / until resumed |

## 11. Status and troubleshooting

**The Launcher shows what the NODE is doing and why, live**, to the person at that computer only. It is computed from the current signals each time and never stored:

> **Shared** — this computer is in use. NETTRADES is running one request at a time. *Full speed after 15 minutes without input (2 in quiet hours).*

Other reasons it shows: "Available: nobody is using this computer", "Paused: GPU at 87 °C (limit 85 °C)", "Paused: on battery", "Paused by you until 15:00", "Model unloaded: another program needs GPU memory", "Can't tell whether this computer is in use: start the Launcher".

**The Coordinator shows each NODE's capacity now, and the settings in effect.** It doesn't show why (section 3).

| Problem | Likely cause | Fix |
|---|---|---|
| The computer feels slow while I work | power cap off; reserve too small for my monitors | turn on the power cap when Shared; make the reserve larger |
| A game or 3D program stutters or fails to start | the model holds GPU memory | choose "free GPU memory" for this computer, or Pause for 1 hour |
| The NODE never reaches full speed | Windows: the Launcher isn't running; an app keeps the display on; idle boost off | start the Launcher; close the app; check the idle-boost setting |
| The NODE switches to full speed while I'm still at my desk | idle time too short | raise the idle time |
| NODEs give no capacity at night | the computers sleep | turn on "keep awake during quiet hours", or mark them dedicated |
| Electricity use at night is too high | keep-awake is on | turn it off; computers then sleep when there is no work |
| Reloads happen too often | "free GPU memory" with short idle times | raise the idle times (30 and 10 minutes are suggested) |
| NODE always paused | temperature limit reached; on battery; paused | check cooling; plug in; resume |

## 12. Notice for staff (suggested text)

> NETTRADES uses spare capacity on this computer for the organisation's AI work. It checks, moment to moment, whether the computer is being used — like a screensaver does — and steps back when it is. It does not record when or how you use the computer, and it sends nothing about your activity anywhere.

## 13. Use cases, tested against the design

Each use case was walked through the design. **Revision 2** marks a gap the walk-through found, and the change made in this revision to close it.

| # | Situation | What happens | Result |
|---|---|---|---|
| 1 | Office PC idle for 2 hours, NODE Available. Someone moves the mouse. | Shared within 2 s: one request at a time, low priority, running requests finish. No unload or reload. | Pass |
| 2 | As 1, but the person starts a game that needs 10 GB of GPU memory. | Free memory falls below 256 MiB, so the NODE drains (up to 15 s) and unloads. It reloads when the computer is idle again. | Revision 2: memory protection added (5.1) |
| 3 | Video call for 2 hours with no typing. | An app keeps the display on, so the computer counts as in use: Shared all the time. | Revision 2: display-on signal added (4) |
| 4 | Lunch: screen locked for 45 minutes. | Available at once. Unlock gives Shared within 2 s. | Pass |
| 5 | Person leaves at 18:30 without locking; quiet hours start at 18:00; computer sleeps after 30 min. | Available after 2 min. Serves until the computer sleeps when it has no work. Requests in progress are never cut off by sleep. | Pass |
| 6 | As 5, and the admin wants NODEs available all night. | Turns on "keep awake during quiet hours" for the group. | Pass |
| 7 | Computer wakes up next morning. | The engine is checked with a test request before reporting capacity, and restarted if broken. | Revision 2: wake-up check added (8) |
| 8 | Someone works late at 20:00, reading for 3 minutes without input. | Available after 2 min; on the next input Shared within 2 s. If that is annoying, the idle times are adjustable, or Pause for 1 hour. | Pass, with adjustable idle times |
| 9 | Laptop unplugged. | No work from others. The person's own requests in the Launcher still run, one at a time. | Revision 2: own requests on battery allowed (5) |
| 10 | GPU reaches 87 °C. | Paused; back at 75 °C. The Launcher shows why. | Pass |
| 11 | The AMD rig: six GPUs as GPU workers, desktop installed, nobody signed in. | No console session means Available. The display GPU keeps its reserve. The installer offers dedicated mode (no desktop). | Pass |
| 12 | A single NODE with no Coordinator. | Safety limits, modes and sleep handling run on the NODE. All settings are in the Launcher. | Revision 2: all settings in the Launcher too (6, 10) |
| 13 | Coordinator unreachable for a day. | The NODE keeps the last copy of the settings and applies it. | Pass |
| 14 | Night-shift team. | A group of NODEs with its own hours. | Pass |
| 15 | Organisation wants no idle boost at all. | Idle boost off: Shared or Paused only; safety limits stay. | Revision 2: setting added (5, 10) |
| 16 | Windows PC where the person closed the Launcher. | Idle seconds unknown, so Shared, except when locked or signed out (the service sees those). The Launcher starts at sign-in, and its status explains this. | Pass |
| 17 | Admin asks "why is this NODE slow?". | The Coordinator shows capacity and the settings in effect. The person at the computer sees the reason in the Launcher. The troubleshooting table lists fixes. | Revision 2: status and troubleshooting added (11) |
| 18 | Admin wants to know who was at their desk last week. | Not possible: nothing about activity is stored or sent. | Pass (by design) |
| 19 | Clocks change for daylight saving. | Times are evaluated in the schedule's time zone. | Pass |
| 20 | A GPU worker in a running cluster when someone comes back. | Layers can't move: lower priority and power cap at once; new budget for the next placement. The cluster runs slower until then. | Pass, with a known limit (9) |
| 21 | Someone pressed Pause on Friday and forgot. | Pause for 1 hour or until tomorrow ends on its own. | Revision 2: pause durations added (5) |
| 22 | Two monitors at 4K on the display GPU. | The admin makes the reserve larger. It can't be made smaller than the default. | Pass |

## 14. What other software does

| Software | What it does | What NETTRADES takes from it |
|---|---|---|
| **LM Studio** | Model loading guardrails (Strict, Balanced, Relaxed, Off): estimates the memory a model needs and refuses a load that would freeze the computer. `lms load --estimate-only`. GPU offload chosen automatically. Models loaded on demand are unloaded after 60 minutes without requests (TTL), and only the last one is kept (auto-evict). No idle detection: it is an app the person runs themselves. | The admission check before a load (`launcher/vram-admission.js`) uses the same reserve as the engine. "Unload the model after no requests for" (default 60 minutes). GPU layers fitted automatically (`--fit`) instead of `-ngl 99`. |
| **Ollama** | `OLLAMA_GPU_OVERHEAD` reserves GPU memory per GPU for other programs (default 0). `OLLAMA_KEEP_ALIVE` unloads a model after 5 minutes without requests. `OLLAMA_MAX_QUEUE` limits waiting requests. | The reserve is the same idea, but on by default (1536 / 512 MiB), because a NODE runs on computers people use. |
| **BOINC** | "Suspend GPU computing when the computer is in use": in use means input within a set number of minutes. A list of "exclusive applications" suspends work while they run. Local and web preferences that override each other confuse users, judging by many forum threads. Users often report that GPU suspend doesn't work. | Idle time is adjustable. The Launcher shows which value applies and greys out organisation values ("Set by your organisation"). The status line says why a mode was chosen, so "it doesn't work" can be checked. An exclusive-applications list would mean reading program names, so automatic memory protection (5.1) covers games instead. |
| **Folding@home** | A power slider (Light, Medium, Full). GPU work "on idle" only; idle on Linux means the screensaver plus no input; on macOS, about 5 minutes without input. Pauses on battery. Users report it stuck at "waiting for idle". | Battery pause. Idle signals are read from logind and the operating system, not the screensaver. A status line instead of a silent wait. A simple preset (Light / Balanced / Full) may be added on top of the settings later. |
| **HTCondor** | Desktop policy: start jobs after 15 minutes without keyboard input, suspend when someone returns. | The 15-minute default. |

## 15. Testing

- **Unit tests:**
  - the mode state machine (every signal unknown gives Shared; entering Available waits for the idle time; leaving it is immediate; temperature and battery give Paused; idle boost off never gives Available; pause durations end);
  - the use cases in section 13, one test each where the signals can be simulated;
  - setting precedence (Coordinator over Launcher; Pause always local) and the setting ranges;
  - schedule evaluation across time zones and daylight-saving changes;
  - Windows registry parsing;
  - the daemon never writes idle, lock or display-on data to logs or disk.
- **Integration:**
  - the request gate admits 1 or N;
  - a mode change with "share the GPU" doesn't restart `llama-server` (same process ID);
  - "free GPU memory" and memory protection drain within 15 s and reload when idle;
  - the wake-up check restarts a broken engine.
- **On real machines:**
  - V100 server and AMD rig (Ubuntu 24.04 desktop and headless): logind idle, lock and inhibitor hints, OOM order, desktop responsiveness under load;
  - RTX 5070 Ti PC: no display driver resets during generation; the power request shows in `powercfg /requests`; sleep resumes when work ends; a video call keeps the NODE Shared; a game triggers memory protection.

## 16. Phases

1. **Safety limits** (section 7). Shared mode is the only mode. Needs no settings. NODE engine: #171. GPU worker: #172. **Built.**
2. **Modes and signals:** idle, display-on, lock, session, battery and temperature (sections 4–5), "free GPU memory" and memory protection (5.1), sleep handling and the wake-up check (section 8), the Launcher's settings screen and status line (sections 6, 10, 11). Linux and Windows first. After this phase a NODE with no Coordinator is complete. #173.
   - **Built:** memory protection, and "unload the model after no requests" ([how](node-architecture.md#a-model-gives-its-memory-back-173)). After memory protection stopped a model, the next request loads it again at once, with as many layers on the GPU as fit beside the other program. The NODE doesn't know yet whether the computer is idle.
   - **Built:** the computer stays awake while the NODE works (section 8, [how](node-architecture.md#the-computer-stays-awake-173)).
   - **Built:** Pause, on the Launcher's Home ([how](node-architecture.md#pause-173)).
   - **Built:** the check of the engine after waking up (section 8, [how](node-architecture.md#a-model-gives-its-memory-back-173)). The next request loads a model that failed it.
   - **Built:** whether somebody is signed in and the screen isn't locked (Linux and Windows), and several answers for others at the same time when nobody is there ([how](node-architecture.md#several-people-at-the-same-time-944)). Before an answer begins beside others it must fit into the engine's context.
   - **Built:** the temperature limit ([how](node-architecture.md#the-temperature-limit-173)). A GPU worker has none yet.
   - **Built:** the idle time, and whether a program keeps the display on (Linux and Windows), for the same decision. One idle time for the whole day; the shorter one in quiet hours comes with #174.
   - **Not built yet:** the modes for the person's own requests, "free GPU memory", "keep awake during quiet hours", and the status line.
3. **Coordinator settings screen** (section 6): organisation schedule, groups and the shared settings. Windows active hours as the fallback. #174.
4. **GPU worker budget** and the dedicated install option (section 9). The Coordinator plans large jobs for quiet hours. #175.

## Sources

- llama.cpp: [llama-server manual (`--fit`, `--fit-target`)](https://manpages.debian.org/unstable/llama.cpp-tools/llama-server.1.en.html), [issue 20308 (Windows fit-target overflow)](https://github.com/ggml-org/llama.cpp/issues/20308)
- Windows: [Timeout Detection and Recovery](https://learn.microsoft.com/en-sg/WINDOWS-HARDWARE/DRIVERS/display/timeout-detection-and-recovery), [manage device restarts and active hours](https://learn.microsoft.com/windows/deployment/update/waas-restart), [active hours registry values](https://www.ghacks.net/2016/04/08/windows-10-active-hours/), [session lock notifications for services](https://devblogs.microsoft.com/oldnewthing/20060104-50/?p=32783), [powercfg /requests](https://learn.microsoft.com/windows-hardware/design/device-experiences/powercfg-command-line-options)
- Linux: [org.freedesktop.login1 (IdleHint, LockedHint, BlockInhibited, Inhibit)](https://man7.org/linux/man-pages/man5/org.freedesktop.login1.5.html), [KDE thread on logind idle time](https://mail.kde.org/pipermail/plasma-devel/2019-May/098251.html), [KDE bug 449488 (idle time 0 on Wayland)](https://bugs.kde.org/show_bug.cgi?id=449488), [Ubuntu: AC suspend off by default](https://bugs.launchpad.net/bugs/1759008), [Fedora: GNOME suspends after 15 minutes on AC](https://discussion.fedoraproject.org/t/gnome-suspends-after-15-minutes-of-user-inactivity-even-on-ac-power/79801)
- Screen blanking reports: [Red Hat bug 2023064](https://bugzilla.redhat.com/show_bug.cgi?id=2023064), [NVIDIA black screen after DPMS](https://universal-blue.discourse.group/t/gnome-wayland-nvidia-dpms-screen-blanking-should-be-disabled-by-default-black-screen-issue/11461)
- Prior art: [HTCondor desktop policy (15 minutes idle)](https://research.cs.wisc.edu/htcondor/uwcs/policy.html), [Windows intelligent active hours](https://support.microsoft.com/windows/get-updates-when-you-re-away-from-your-pc-with-active-hours-in-windows-09b5376c-7647-4361-1423-c29aa692a8c4)
- Other software: [LM Studio idle TTL and auto-evict](https://lmstudio.ai/docs/app/api/ttl-and-auto-evict), [LM Studio `lms load` (`--estimate-only`, `--gpu`)](https://lmstudio.ai/docs/cli/load), [LM Studio guardrail report](https://github.com/lmstudio-ai/lmstudio-bug-tracker/issues/2051), [Ollama environment variables](https://dev.to/threesevenths/ollama-environment-variables-362j), [BOINC: GPU not pausing while in use](https://boinc.berkeley.edu/forum_thread.php?id=11410), Folding@home power slider (the page about it is gone), [Folding@home GPU on idle](https://forum.foldingathome.org/viewtopic.php?p=275659)
- Law: [ICO, data protection and monitoring workers](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/employment/monitoring-workers/data-protection-and-monitoring-workers/)
