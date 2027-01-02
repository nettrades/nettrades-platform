# Settings and retention

How the platform behaves is set on a screen, not in a file (#277). **Settings** in the administrator screen, and in a Launcher that administers the Coordinator, shows each setting with what it does, its limits and its default. The code is `src/core/settings.py` and `src/core/retention.py`, on migration 0025.

## Where a setting belongs

| Place | What | Why |
|---|---|---|
| `deploy/docker/.env` | Addresses, ports, sizes of this installation | Needed before the database is there |
| OpenBao | Passwords, keys and tokens | Secrets are never on a screen or in a database |
| `nettrades_infra` | How the platform behaves | An administrator can see and change it, and each change is recorded |

Some settings have rules of their own, so they have their own tables and screens: the operational mode, the [NODE policy](inference-api.md), [which model answers](model-rules.md), the [first page](#the-first-page), the [routing](ai-router.md) and the [background jobs](background-jobs.md).

## The API

```
GET /settings                                    admin, operator, auditor
PUT /settings/retention.requests_days            admin
    {"value": 180}      null: the default again
```

A value outside the limits is refused with 422 and changes nothing. Only what was changed is stored, so a new version can bring a better default. Every change is shown under [Changes](changes-and-audit.md).

## How long records are kept

| Setting | Records | Default | Limits |
|---|---|---|---|
| `retention.requests_days` | Requests to the models: who asked which model, when, how long it took. Never the question or the answer | 365 | 30–3650 |
| `retention.signins_days` | Sign-ins and refused sign-ins, with the address | 365 | 30–3650 |
| `retention.egress_days` | What has [left the organisation](one-way-out.md) and questions to its [business systems](connector-architecture.md): who, when, how it went; and their sums by day | 365 | 30–3650 |
| `retention.notifications_days` | Notifications | 90 | 1–3650 |
| `retention.job_runs_days` | Runs of the background jobs | 30 | 7–365 |
| `retention.file_changes_days` | Uploads, refused uploads and deletions of [files](files.md). Never the content or the name | 365 | 30–3650 |
| `retention.workflow_runs_days` | Runs of [workflows](workflows.md), with what each step gave. Encrypted, and only the person who began a run can read it | 30 | 1–3650 |
| `retention.deleted_files_days` | The content of deleted files, which nobody can open any more | 7 | 0–365 |
| `retention.review_changes_days` | Who [asked an expert](expert-review.md), who was asked and who answered. Never the texts | 365 | 30–3650 |
| `retention.conversation_changes_days` | Who deleted, downloaded or uploaded [conversations](conversations.md), and how many. Never the texts | 365 | 30–3650 |
| `reviews.answer_minutes` | How many minutes an expert has for a question before the next one is asked | 240 | 5–20160 |
| `reviews.use_ratings` | Whether experts whose answers helped are asked a little more often | 1 (yes) | 0–1 |
| `reviews.show_ratings` | Whether administrators see how each expert is rated | 0 (no) | 0–1 |
| `notifications.check_seconds` | How often an open web page looks for new [notifications](notifications.md), in seconds | 60 | 15–3600 |
| `feedback.ask_days` | How often a person is asked [how a session went](expert-review.md#how-a-session-went), in days; 0 is never | 14 | 0–365 |
| `feedback.examples` | Whether people who rate an answer can let administrators [read it with its question](expert-review.md#examples). Off: nobody is offered it, and earlier ones can't be read | 1 (yes) | 0–1 |
| `learning.experts` | Whether a model of your own [can learn from the answers of your experts](good-answer-fine-tuning-loop.md#examples-from-the-answers-of-experts). Only what is asked after it was turned on | 0 (no) | 0–1 |
| `learning.wait_days` | How many days after an expert's answer a model [may learn from it](good-answer-fine-tuning-loop.md#examples-from-the-answers-of-experts) | 7 | 0–365 |
| `learning.enough` | After how many new answers of experts administrators [hear that a model can learn](good-answer-fine-tuning-loop.md#by-itself); 0 is never | 100 | 0–5000 |
| `learning.by_itself` | Whether the server then [trains the next model and has it compared](good-answer-fine-tuning-loop.md#by-itself), outside the working hours | 0 (no) | 0–1 |
| `keys.people_may_make` | Whether people can make [API keys](application-keys.md) for themselves | 1 (yes) | 0–1 |
| `mcp.enabled` | Whether people can connect [other AI programs](mcp-server.md) to this Coordinator | 0 (no) | 0–1 |
| `mcp.connected_systems` | Whether these programs may also ask [the connected business systems](mcp-server.md#the-connected-business-systems), for the person who signed in | 0 (no) | 0–1 |
| `retention.mcp_calls_days` | How long the records of [what those programs did](mcp-server.md#records) are kept, in days | 365 | 30–3650 |
| `api.description_for_everybody` | Whether everybody who is signed in can read [what the API can do](api-reference.md#in-an-installation). If not, administrators, operators and auditors can | 0 (no) | 0–1 |
| `signin.provider_hours` | After how many hours somebody has to sign in again who uses the [organisation's own sign-in](identity.md#people-who-leave) | 24 | 12–720 |
| `keys.pause_days` | After how many days without a sign-in the API keys of such a person pause | 7 | 1–90 |
| `signin.recent_minutes` | How many minutes after signing in a person can take [the most sensitive steps](identity.md#steps-that-need-a-recent-sign-in). After that they confirm first that it's them | 15 | 5–480 |
| `people.forgot_password` | Whether people who forgot their password [can get a link by e-mail](identity.md#forgot-password). It needs a mail server | 1 (yes) | 0–1 |
| `assistants.files` | People may [save an assistant as a file](agent-studio.md#as-a-file), and add one from a file | 1 (yes) | 0–1 |
| `keys.max_days` | How many days a new API key can last; 0 means that it doesn't have to end | 365 | 0–3650 |
| `backup.kit_reminder_days` | How often administrators are reminded while there is no good [recovery kit](backup-and-restore.md#recovery-kit), in days | 7 | 1–90 |
| `connections.on_computers` | Whether the model on a person's own computer may ask [the connected systems](connector-architecture.md#from-a-persons-computer) | 0 (no) | 0–1 |
| `connections.keep_changes_days` | How long [changes that people approved](connector-architecture.md#changes) are kept with their values, in days | 365 | 1–3650 |
| `wireguard.computers` | Whether NODEs and GPU workers have [a private network of their own](wireguard.md#a-network-of-their-own-for-nodes-and-gpu-workers) | 0 (no) | 0–1 |
| `computers.update_by_themselves` | Whether NETTRADES on people's computers [updates by itself](launcher-architecture.md#updates-in-an-organisation) | 1 (yes) | 0–1 |
| `computers.update_wait_days` | How many days those computers wait with a new version after it came out | 0 | 0–30 |
| `support.keep_days` | How many days the Coordinator keeps the last [support file](diagnosis.md#a-file-for-somebody-who-helps) | 14 | 1–365 |
| `web.search` | People may begin [chats that search the web](../user/web-search.md). It needs a search service under Connections | 0 (no) | 0–1 |
| `agents.stopped` | [All agents are stopped](building-agents.md#stopping-all-agents) | 0 (no) | 0–1 |

A year is the default of ADR-038 for audit records. The records of who changed which setting are not deleted.

A background job looks once a day. When a setting can't be read, it deletes nothing. A shorter time deletes the older records for good, so the screen asks first.

## Records by the month

The first three and the records of files grow with every person and request, so their tables are partitioned by month (UTC). The job makes the next three months and drops the old ones as a whole:

- Dropping a month takes about 0.1 seconds with 2 million records in it. It leaves nothing to clean up.
- A month goes when all of it is older than the setting. So a record can stay up to a month longer.
- A record is always stored, also when its month isn't there yet: it waits in a default partition until the job makes the month.
- `nettrades_keep_months()` does the work in the database. The Coordinator's own account can neither create nor drop a table. The function does it for the tables of events only, and never for what is younger than 30 days.

## How large a file can be

`files.document_mb` (50), `files.image_mb` (20), `files.audio_mb` (200) and `files.dataset_mb` (2048): see [Files](files.md).

## The first page

What people see at the Coordinator's address, without a path (#507). An administrator chooses it under **Settings**, and visitors see the change within a few seconds:

| Choice | What people see |
|---|---|
| **Sign-in** (default) | The organisation's name, logo and welcome text, with a button to sign in. Then the chat opens. Who is signed in already goes straight to the chat |
| **Your own page** | One HTML file of up to 2 MB, with its styles and pictures inside it (`data:` addresses) |
| **Another address** | The browser goes on to it: the organisation's website, or a path such as `/experts` |

`/chat` and `/admin` open with each choice, so a wrong one locks nobody out.

- **The own page runs in a sandbox** (the browser's [CSP `sandbox`](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/sandbox)): no scripts, no forms, nothing loaded from elsewhere, and no access to the cookies of this site. Links work.
- A logo is a PNG, JPEG or WebP picture of up to 512 KB. SVG files can hold scripts, so they aren't accepted.
- Each change is under [Changes](changes-and-audit.md), the page and the logo with their size and SHA-256.

```
GET /first-page        admin, operator, auditor
PUT /first-page        admin
    {"choice": "address", "address": "https://www.example.org"}
```

A request changes what it names and keeps the rest. With `"version"`, the number from the last answer, it is refused with 409 when somebody else changed the page meanwhile. The code is `src/core/first_page.py` and `deploy/docker/nettrades-ui/app/first.py`, on migration 0031.

## Working hours

On the screen it is **Settings → Working hours**, in the Launcher and in the admin console (`launcher/hours-admin.js`). `GET /working-hours` shows when the organisation works, whether that is now, and when it changes. An administrator sets it with `PUT /working-hours`:

```json
{"hours": {
  "time_zone": "Europe/London",
  "week": {"mon": [["08:00", "12:30"], ["13:30", "18:00"]], "tue": [["22:00", "06:00"]]},
  "closed": [{"first": "2026-12-24", "last": "2027-01-02", "name": "Winter break"}],
  "holidays": {"country": "GB", "part": "ENG"}
}}
```

- A day that is left out is free. A time that ends before it begins goes on into the next day. A closure is whole days, the first and the last one included.
- `holidays` may be left out. With it, the public holidays of the country, or of that part of it, are free days in every year. `GET /working-hours/holidays` lists the countries and their parts, `GET /working-hours/holidays/GB?part=ENG` the holidays of the next twelve months. They come from the package [holidays](https://pypi.org/project/holidays/), which is in the image and asks nothing on the internet. A government can still announce another day at short notice: add it as a closure.
- The times are local, also after the clocks change in spring and autumn.
- **What waits:** background jobs that are marked `quiet` ([Background jobs](background-jobs.md)), such as the daily check of the record of changes. They start when the hours are over, and after a day at the latest, because some organisations work day and night. An administrator can start one at any time.
- **What stops in time:** a training that the platform began [by itself](good-answer-fine-tuning-loop.md#by-itself), 20 minutes before the hours begin. Without working hours it doesn't begin one.
- Nothing is set at first, and then nothing waits. `{"hours": null}` takes the hours away again.
- This is about the organisation. Who works when is asked and kept nowhere.

## Adding a setting

Add it to the list in `settings.py` and read it with `await settings.value(pool, key)`. It is then in the API and on both screens. Add a setting together with the code that uses it.

## What happened to Odoo's settings

The modules kept settings in Odoo's `ir.config_parameter`. Each one has its place:

| Odoo | Here |
|---|---|
| `ask_someone.reputation_weight`, `distance_weight`, `max_distance_km`, `online_bonus`, `available_bonus`, `reputation_threshold`, `default_field_id` | Settings, added with the expert loop that uses them (#238) |
| `ask_someone.geocoding_provider`, `geocoding_api_key` | Decided with the expert loop (#238). A key for such a service would be in OpenBao |
| `ask_someone.platform_fee_percent` | Retired here: payments belong to the HUB |
| `nettrades.enable_multimodal`, `multimodal_vlm_model`, `multimodal_vlm_endpoint` | Retired: a model that reads pictures is a registered engine, and the [AI Router](ai-router.md)'s list says so |
| `nettrades.enable_robotics`, `robotics_vla_model`, `enable_iot`, `iot_mqtt_broker`, `iot_mqtt_port`, `enable_edge_deployment`, `edge_default_quantization` | Retired: the Coordinator's code doesn't read them |
| `nettrades.version` | Retired: the release has its version |
