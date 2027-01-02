# Connector Architecture

How NETTRADES asks an organisation's business systems, such as its ERP or CRM. NETTRADES needs none of them: with no system connected, everything else works ([ADR-043](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md)).

For administrators: [Connect your ERP or CRM](../user/business-systems.md).

## The parts

```mermaid
flowchart LR
    A[Agent or route] -->|"connections.ask('crm.leads.search', …)"| C[Coordinator<br/>src/core/connections.py]
    C -->|internal network, shared key| G[Connector Gateway<br/>nettrades-connectors/]
    G -->|HTTPS, the system's API key| S[Business system<br/>Odoo 18, 19, 20 …]
    C -.->|writes credentials, can't read them| O[(OpenBao)]
    O -.->|reads credentials| G
    C --- D[(nettrades_connection<br/>nettrades_egress_audit)]
```

- **The Coordinator** knows the person, the workspace and the operational mode. It decides who may ask what, and records it. It has no vendor's name in it.
- **The Connector Gateway** is a small service of its own. It holds the credentials and speaks to the systems. It keeps no state, so more of them can run side by side, and it needs no database.
- **An adapter** in the gateway knows one kind of system. Today there are two: Odoo and PostgreSQL.
- The gateway also sends [notifications by e-mail](notifications.md#by-e-mail), so that the mail server's password is kept in the same way. The mail server is no business system: agents can't reach it.

## With whose rights

A connection is asked in one of two ways. An administrator chooses with `asks_as`:

| `asks_as` | The system is asked with | Everybody gets |
|---|---|---|
| `one` (at first) | the credential of the connection | what the user of that credential may see |
| `each` | the credential of the person who asks | what they may see in that system themselves |

With `each`, the system decides with its own rights, down to a single record, and the platform needs no copy of them. How it works (`src/core/own_access.py`, #844):

- **Everybody connects themselves once,** on the page with their API keys or in the Launcher under Connect apps. The credential is tried first. It is kept in OpenBao under a random name; `nettrades_connection_access` says whose it is.
- **Without it nothing is asked,** and the person is told how to connect. It never falls back to the credential of the connection, which is only used for the daily test. The gateway refuses that as well, whatever it is asked.
- **Nobody can name the credential of somebody else.** The Coordinator looks it up with the ID of the person who is signed in. An application key or a service has none, so it gets no answer.
- **It goes only to the address that it was given for.** When an administrator changes the address, everybody connects again. The database and the certificate always come from the connection.
- **It is forgotten** when the person removes it, when the connection is removed, and within an hour after an account was closed. A closed account can't ask from the first moment.
- People are told 14 days and 3 days before the day that they gave as its end.

| Request | What it does |
|---|---|
| `GET /my-connections` | The systems of this person's workspaces that are asked as each person, and whether they are connected |
| `PUT /my-connections/{name}` with `{"api_key", "user"?, "key_ends_on"?}` | Tries it, and keeps it. Needs a recent sign-in |
| `DELETE /my-connections/{name}` | Forgets it. Needs a recent sign-in |

`connections.ask` needs `person=`, the principal ID of whoever asks, for such a system.

## Capabilities

An agent asks for a *capability*, never for a table or a vendor. Its arguments and the fields it returns are fixed in `gateway/capabilities.py`, so the answer looks the same with every system.

| Capability | What it finds | Arguments |
|---|---|---|
| `crm.leads.search` | Leads and opportunities | `text`, `open_only` |
| `contacts.search` | Customers, suppliers and other contacts | `text`, `companies_only` |
| `jobs.search` | Open positions | `text`, `id` |
| `applicants.search` | Applicants for a position, without their names | `job_id` |
| `projects.search` | Projects | `text`, `id` |
| `data.views.list` | The open views of a database, with what they hold and the types of their columns | `text` |
| `data.views.query` | Figures from one open view | `view`, `columns`, `filters`, `group_by`, `aggregates`, `sort` |

All take `limit`, from 1 to 100, 20 by default. An argument that isn't a simple value has a JSON Schema in `gateway/capabilities.py`, so a model knows how to fill it in.

**All of them read.** What changes something is separate:

## Changes

A model in the Launcher can propose a change, and the person who asked approves it or not, one by one (`src/core/connected_changes.py`, #293). Nothing changes a business system without a person's yes, and agents on the Coordinator can't propose one yet.

| Change | What it does | Arguments |
|---|---|---|
| `crm.leads.create` | Adds a lead | `name`, `company`, `contact`, `email`, `phone`, `description` |
| `crm.leads.update` | Changes a lead | `id`, and `name`, `expected_revenue` or `deadline` |
| `projects.tasks.create` | Adds a task to a project | `project_id`, `name`, `description`, `deadline` |

`name` is needed for a new lead, and `project_id` and `name` for a new task. Nothing can be deleted.

```mermaid
sequenceDiagram
    participant M as Model
    participant L as Launcher
    participant C as Coordinator
    participant S as Business system
    M->>L: a change
    L->>C: POST /connected-changes
    C->>S: look: the record and its fields
    C-->>L: each field, before and after
    Note over L: the person reads it, and says yes
    L->>C: POST /connected-changes/{id}/approve
    Note over C: "doing" is written and committed
    C->>S: look again: still the same?
    C->>S: make the change, once
    C-->>L: done, failed or unknown
    L-->>M: what became of it
```

- **The person sees what the system and the call say,** never the model's own description of it.
- **What is sent is what was proposed.** The Coordinator keeps the arguments, encrypted. An approval names only the ID.
- **It is checked again just before.** When the record is another by then, nothing is done and the answer says so (`changed`). The switch, the ticks, the workspaces, the mode, the address and the [stop for all agents](building-agents.md#stopping-all-agents) are checked again too. Between that check and the change is a moment in which somebody can still change the record: Odoo's interface has no way to rule that out.
- **A change is sent once.** Only one request can take it from `waiting` to `doing`, and that is committed before the system is asked. It isn't tried again by itself. When no answer comes back, the state is `unknown` and the person is told to look in the system.
- **No answer within 15 minutes is a no.** At most 10 can wait for one person.
- **An administrator ticks each kind of change** for a connection, apart from the questions, and `connections.on_computers` has to be on. The daily test finds out what the credential may change.
- **With whose rights** is as for questions. With one credential for everybody, people can change through NETTRADES what they may not change in the system themselves. So `each` is the better choice when changes are ticked.

| State | Meaning |
|---|---|
| `waiting`, `expired` | Nobody answered yet, or not in time |
| `refused` | The person said no |
| `doing` | Approved, and on its way |
| `done` | The system said that it is done |
| `failed` | Nothing was changed; `said` has the reason |
| `unknown` | It was sent, and no answer came. A job gives a change this state too, when a server stopped in the middle, and tells the person |

| Request | What it does |
|---|---|
| `GET /connected-tools?changes=true` | The tools, with those that change something |
| `POST /connected-changes` with `{"tool", "arguments"}` | Looks, and gives the record and each field, before and after |
| `POST /connected-changes/{id}/approve` or `/refuse` | The person's answer |
| `GET /connected-changes` | What was proposed to this person, and what became of it |

Only a person who is signed in can use them, and only for what was proposed to themselves. An application key gets 403.

Who approved which kind of change, of which record and which fields, and how it ended, is under [Changes](changes-and-audit.md), without the values. The person's own list has the values. It is on the web page `/keys` and under Connect apps in the Launcher (`launcher/my-changes.js`). The values are deleted after [`connections.keep_changes_days`](settings-and-retention.md).

Not there yet: rules that let a change through without a person, a second person for large ones, and limits by amount (ADR-049).

## Ask from Python

```python
import connections

try:
    found = await connections.ask(
        pool, "crm.leads.search", {"text": "office", "open_only": True},
        workspace_id=workspace_id, asked_by=principal_id)
except connections.NotConnected as e:
    ...  # nothing is connected for this: say so, and go on without it
except connections.Unavailable as e:
    ...  # the gateway is away for the moment

for answer in found["answers"]:   # one for each system that answered
    answer["title"], answer["rows"], answer["more"]
for failed in found["failed"]:    # one for each that didn't
    failed["title"], failed["kind"], failed["message"]
```

`await connections.connected(pool, capability, workspace_id=…)` says whether there is a system to ask at all.

An ID in a row means something only in the system it came from. To ask on with it, name that system: `connection=answer["connection"]`.

The rows are data from another system. Treat them as such: a text in them is never an instruction to an agent.

## From a person's computer

A model on a NODE can ask the same systems, for the person who is signed in to the Launcher (`src/core/connected_tools.py`). It is off until an administrator turns on `connections.on_computers`, because the answers are then on that computer.

| Request | What it gives |
|---|---|
| `GET /connected-tools` | The tools that this person may use in their workspace, each with the parameters that it takes |
| `POST /connected-tools` with `{"tool", "arguments"}` | `text` for the model, the `systems` that answered, the ones that `failed`, and how many `records` |

- **Only for a signed-in person.** An application key and the service key get 403.
- **The rules are those of `connections.ask`:** the ticks, the workspaces and the mode, with the person in the record. They and the switch are looked at for each question, so a change counts at once, also in the middle of an answer.
- **At most 12,000 characters** for one question, a row of each system in turn. When there is more, the text says so.
- The computer never gets the credential of a system.
- **It can propose a change** only as [Changes](#changes) says.

An AI program that a person connected gets the same tools through [the MCP server](mcp-server.md#the-connected-business-systems), with a setting of its own.

How the Launcher uses them is in [The assistant's tools on a NODE](node-agent.md#systems-of-the-organisation).

## Errors

Every adapter uses the same kinds, so nobody has to know a vendor's error codes:

| `kind` | Meaning | Try again? |
|---|---|---|
| `invalid` | The question isn't one the capability takes | No |
| `not_allowed` | The connection isn't open for this | No |
| `not_connected` | There is no such connection | No |
| `refused` | The system refuses: a wrong key, a missing right, an app that isn't installed | After an administrator has looked |
| `not_there` | The system doesn't have what was asked for | No |
| `unreachable` | No answer, or a certificate that isn't trusted | Later |
| `busy` | The system asks to wait, or too many questions wait already | Later |
| `bad_answer` | Something answered that isn't this system | After an administrator has looked |
| `changed` | The record isn't any more as the person saw it, so nothing was done | Propose it again |
| `unknown` | A change was sent, and no answer came back | Look in the system first |
| `unavailable` | The gateway or OpenBao isn't ready | Later |

**How far the connection came.** An error can have a `step` beside its kind, the first one that failed: `name`, `address`, `port`, `encryption`, `certificate`, `answer`, `sign_in` or `rights`. The steps before it work, and nobody knows about the later ones. An adapter gets the step with `gateway/steps.py`, which looks through all the causes of an error, because the libraries wrap them. What people read about each step is in `src/core/connection_steps.py`. The Coordinator keeps the step of the last test (`last_test_step`), and `GET /connections` and `GET /mail` have it as `problem`. Somebody who asks a question never gets it: they hear that the system can't be reached.

## Security and privacy

- **A credential goes one way.** The Coordinator writes it to OpenBao and can't read it again. Only the gateway can. It is in no table, answer or log.
- **It is tried before it is used.** A connection is made only when the system accepts the credential. When a new one doesn't work, the old one stays in use.
- **Nothing is open by itself.** A new connection answers no question until an administrator ticks what may be asked and for which workspaces. The gateway checks the ticks again.
- **100% Sovereign AI:** only systems on the organisation's own computers are asked.
- **Changes need a person's yes,** each one: [Changes](#changes).
- **HTTPS only,** with the certificate checked. For an authority of your own, give its certificate with the connection. The gateway follows no redirect.
- **Every question is recorded** in `nettrades_egress_audit`, before it is asked ([What leaves the organisation](one-way-out.md)): who, when, which system, which capability, how it went and how many rows. Never the question or the answer. How long the records stay is [a setting](settings-and-retention.md).
- **Every change** of a connection is under [Changes](changes-and-audit.md).

The gateway's container has a read-only file system and no rights beyond an ordinary program. No port of it is open outside the internal network.

## Odoo

| Odoo | How it is asked | Needs |
|---|---|---|
| 19 and later | JSON-2 | Address, API key; the database when the address has several |
| 18 and older | JSON-RPC, which Odoo removes in version 22 | Address, API key, database, user name |

The adapter finds out the version, and which fields that Odoo has. Its tests use answers recorded from real Odoo 18, 19 and 20 (`src/core/tests/data/odoo_answers.json`). The answers to changes are from Odoo 18 and 20 (`odoo_changes.json`).

Texts become plain text in Odoo: a `description` is escaped, so no HTML of a model gets into a record.

An API key of Odoo lasts three months at most. The platform tells administrators 14 days and 3 days before the date that was given with the key.

## Searching the web

`adapters/web_search.py` asks a search service for the [web chat](../user/web-search.md) (#283): a SearXNG that the organisation runs (`web-searxng`), or the API of Brave (`web-brave`). The administrator connects it like a business system, with the same vault, the same test and the same record. It isn't one, and that is what the beginning `web-` of its kind says:

- **No agent is offered it.** `connections.offered` and `connections.ask` leave it out. Only `web_search.py` asks it, with the words that a person typed.
- **The setting `web.search` decides,** and not the operational mode, also for connecting and testing it.
- **One service is asked,** so the words go to one place.
- **It gives a title, an address and a few lines.** Addresses that don't begin with `https://` or `http://` are left out, and no page is opened.

Another service is another class in that file, with how it is asked and where its answer holds the results.

## PostgreSQL views

`adapters/sql.py` answers questions from views of an organisation's PostgreSQL database (#764). For administrators: [A database with your figures](../user/business-systems.md#a-database-with-your-figures).

- **What is open** is in the column `views` of `nettrades_connection`, and in the rules that the gateway reads: up to 100 views, with 100 columns each and 2,000 together. `PUT /connections/{name}` takes them all: `{"views": {"report.sales": {"about": "Sales by month", "columns": ["month", "amount"]}}}`. Left out, they stay as they are.
- **`GET /connections/{name}/views?q=`** gives an administrator the views that the account can read, 200 at a time, with the comment that each has in the database. It is recorded like every question to a system.
- **The types come from the database.** The Coordinator asks it only for what wasn't open before, so a view can be closed while it is away.
- **The test** of the connection, and a new credential, also check that every open view and column can be read.
- **With several databases,** a question goes to those that have the view open. If none has, all refuse it, and the record says so.
- **As each person:** everybody gives an account of their own. It must be one that only reads as well, and PostgreSQL decides what it may see.
- **Nobody sends SQL.** A question names one view, columns, filters, groups, sums and an order. Only views and materialised views that are open can be named, and only their open columns. Names are quoted by the driver and values are bound.
- **Filters** are joined with AND, 20 at most: `eq`, `ne`, `lt`, `lte`, `gt`, `gte`, `in` (100 values of one kind at most), `is_null`, and `contains`, which takes capital and small letters as the same and `%` and `_` as they are.
- **Aggregates** are `count`, `sum`, `avg`, `min` and `max`. In the answer they are `aggregate_0`, `aggregate_1` and so on; `sort` names one by its number.
- **It only reads.** Each question is one statement in a read-only transaction. The test of a connection accepts only an account that can read and nothing else, and says which right to take away. The rights of roles that the account is a member of count as its own.
- **Limits:** 8 questions at a time for each connection, 10 seconds, 100 rows, 256 KB, and 4,000 characters for a text. `more` says that there are more rows. When the caller goes away, the statement is cancelled in the database.
- **Always encrypted,** with the certificate and the host name checked: against the usual authorities, or against the connection's own one.
- **Exact numbers, dates and times** come as text, so nothing is rounded.

An account for it, for the administrator of the database:

```sql
CREATE ROLE nettrades_reader LOGIN PASSWORD '...';
GRANT USAGE ON SCHEMA report TO nettrades_reader;
GRANT SELECT ON report.sales TO nettrades_reader;
```

## Why a fast path of its own

A pilot in November 2026 compared a pooled HTTP client that speaks Odoo's own API with a general MCP server in between. The direct way was clearly faster for each call, and an agent makes 10 to 20 calls for one answer. So a system that many organisations use gets an adapter here.

For the many others, an adapter that speaks MCP can be added: it is one more kind of system behind the same capabilities, rules and records. It isn't built yet.

## Add a kind of system

1. Write a module in `nettrades-connectors/adapters/` with `test()`, `call(capability, arguments)` and `close()`. `adapters/__init__.py` says what each returns, and which three more an adapter has that can change something. Use `gateway/web.py` for HTTP: it has the limits for time, size and redirects.
2. Add it to `ADAPTERS` in `adapters/__init__.py`. The gateway names it from then on, and the screen offers it.
3. Give it a name for people under `KINDS` in `launcher/connections-admin.js`.
4. Give an error that isn't a question's own the `step` that it belongs to.
5. Record real answers and test against them, as `src/core/tests/test_connector_gateway.py` does for Odoo.

Nothing in `src/core/` changes, unless the system has no web address: then its scheme and port go into `_PORTS` in `src/core/connections.py`.

## Keep it running

- `scripts/init-openbao.sh ensure` makes the gateway's token and key, also in an existing installation. The `openbao-unseal` service renews the token every day. `scripts/init-openbao.sh rotate-gateway-token` makes a new one.
- The job `connections.check` tests every connection once a day, five at a time, and tells administrators when one stops answering. **Check now** on the page [Diagnosis](diagnosis.md) starts it too.
- A system that is away makes its own answers fail and nothing else. No start and no health check of the Coordinator waits for it.
