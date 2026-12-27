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

## Is the record complete?

Under **Changes**, *Is this record complete?* says whether the record is as it was written (#621, ADR-038). A record that somebody changed, removed or added in the database is named there, and administrators and auditors get a notification.

How it works (`src/core/audit_chain.py`, migration 0048):

1. A trigger puts each change on a list, in the transaction of the change. It only adds a row, so no change waits for another.
2. The job `audit.chain` takes the list once a minute and makes blocks of it, one replica at a time. A block holds the checksums (SHA-256) of up to 1000 records, and its own checksum includes that of the block before it. So one changed record changes every later block.
3. Once an hour, when something was added, the last checksum is signed with an Ed25519 key that never leaves OpenBao, and kept there in `secret/nettrades-audit/<hour>`. The Coordinator may write each of these checkpoints once. It can't change or delete one.
4. The job `audit.check` goes through the chain once a day. It compares it with all checkpoints of the last 40 days and the last one of each month before, and compares the records with their checksums: 2 million in one check, the longest unchecked first.

So a change is in the chain within a minute, and under a signed checkpoint within the hour. Without OpenBao there are no checkpoints, and the screen says so.

**After a restore** the database can be older than the last checkpoints, and the next check reports that. An administrator explains it on the same screen. The reason becomes part of the record, and the same finding isn't reported again.

**Dropped months.** Where a rule deletes old months ([Settings and retention](settings-and-retention.md)), their blocks keep their checksums and lose the list of records. The chain can still be checked, and the record says which months were dropped.

### Hand it over

*Hand it over* makes a signed file of a period: one line of JSON for each block, record and checkpoint. The person who gets it checks it without the Coordinator, with Python and the package `cryptography`:

```
python3 scripts/check-audit-export.py nettrades-changes-2026-11-01-2026-11-30.jsonl
```

It checks every checksum and signature, and says how many records of the same blocks were left out, because they are of another time, part or person. The file names its public key. To be sure that it is the key of your Coordinator, compare the fingerprint that the program prints with that of an earlier file, or give it with `--fingerprint`.

Each export is itself in the record, with who made it and what it covers.

```
GET  /audit/check      what the last check found (administrators, auditors)
POST /audit/check      check it now
POST /audit/explain    {"reason": "..."}, administrators only
GET  /audit/export?since=...&until=...    also &domain=, and &about= a person or a thing
```

Measured on one computer with 24 threads, with 20 connections that write as fast as they can: 13,100 changes a second with the trigger and 13,200 without it. Then 529,000 records: 34,500 a second get into the chain, a check takes 9 seconds, and an export of everything 10 seconds and 130 MB. The blocks take 40 bytes for each record.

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
3. Give it the trigger `nettrades_audit_waits` like the others in migration 0048. What the view says of a record is part of its checksum, so never change it for a part that is there already.
4. Add its name to `DOMAINS` in `audit.py` and to `PARTS` in `admin.js`.
5. If replicas keep the setting in memory, add the trigger, and what to do in `_apply_changes()` in `app.py`.

`test_changes.py` fails when a change table isn't in the view, and `test_audit_chain.py` when it has no trigger.

Don't announce what happens with every request. `NOTIFY` makes the commits of a database wait for each other for a moment.
