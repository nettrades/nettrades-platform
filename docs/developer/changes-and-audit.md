# Changes and audit

What administrators change is written down, reaches every server of the Coordinator at once, and can be looked up in one place (#275). The code is `src/core/changes.py` and `src/core/audit.py`, on migration 0024.

## Who changed what

**Changes** in the administrator screen shows who changed which setting, when, and what it was before. The same through the API, for administrators and auditors:

```
GET /audit                              the newest first, 50 at a time
GET /audit?domain=operational_mode      one part of the platform
GET /audit?changed_by=prn_...           one person
GET /audit?target=nd-...                one thing
GET /audit?since=2026-12-01T00:00:00Z&until=2027-01-01T00:00:00Z
GET /audit?before=<next>                the next page
```

Each change has a `domain`, `action`, `target`, `detail`, `changed_by`, `changed_by_name` and `changed_at`. The `next` of an answer is the place of the next page, or `null` on the last one.

The records are written by the code that makes a change, in the same transaction: there is no change without its record. `nettrades_audit` is a view over these tables; nothing is copied.

Measured with 2.2 million records: 2 to 4 ms for a page, wherever it is in the history, and 30 ms for one person's.

## Changes reach every server

Each replica of the Coordinator keeps some settings in memory, so that no request waits for the database. When one of them is changed, a trigger announces it on the PostgreSQL channel `nettrades_changes` as the transaction commits. Every replica listens and reads the setting again.

| Changed | What each replica does | If it can't hear of it |
|---|---|---|
| Operational mode, inference providers, routing policy, rules for the models | Reads them again | They are read every 5 seconds |
| A NODE is revoked | Forgets its credential and stops sending it work | The credential is read again after 30 seconds |

So nothing depends on the announcement; it makes changes quick. `/ready` says `"changes": "listening"` or `"reconnecting"`. A replica that is reconnecting still serves requests.

People, roles and API keys need no announcement: they are read from the database with each request.

The listener needs a connection of its own to PostgreSQL. It can't go through PgBouncer in transaction mode.

## Adding a kind of change

1. Give its table the columns `id`, `changed_by` and `changed_at`, and an index on `changed_at DESC`.
2. Add it to the view `nettrades_audit` in the same migration, as a plain `SELECT` without `WHERE` or a join. Only then does PostgreSQL stop reading after one page.
3. Add its name to `DOMAINS` in `audit.py` and to `PARTS` in `admin.js`.
4. If replicas keep the setting in memory, add the trigger, and what to do in `_apply_changes()` in `app.py`.

`test_changes.py` fails when a change table isn't in the view.

Don't announce what happens with every request. `NOTIFY` makes the commits of a database wait for each other for a moment.
