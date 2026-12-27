# How long conversations are kept

The administrator decides how long people's [conversations](conversations.md) stay on the Coordinator, and who may delete them (#622). Until then nothing is deleted by itself, and people delete their own. The code is `src/core/conversation_rules.py`, on migration 0041; the screen is `launcher/conversations-admin.js`, in the web console and in the Launcher under **Organisation**.

The platform makes it possible to follow a law. Which laws count, and for how long, the organisation decides with its lawyer.

## The rules

A rule is for the whole organisation, for a workspace, for a kind of conversation (`models`, `agents`), or for a kind in a workspace.

| Field | Meaning | Without a rule |
|---|---|---|
| `keep_days` | Kept at least so long after the last message | 0 |
| `delete_days` | Deleted so long after the last message; 0 is never | 0 |
| `people_delete` | `yes`: what a person deletes is removed as soon as `keep_days` allows it. `list`: it leaves their list and is kept as any other. `no`: people can't delete | `yes` |

What a rule leaves out (`null`), a wider one says: a kind in a workspace, then the workspace, then the kind, then the organisation. `keep_days` is different: the longest that applies counts, and it comes before `delete_days`.

## Holds

A hold keeps what it covers, whatever the rules say and whatever people delete: people, workspaces, days, or what these have in common. It counts at once and is named, with a reason. It also holds what belongs to a closed account or an archived workspace. After somebody ends it, it goes on for seven days.

## Why nothing is deleted by mistake

- Every change is a new version. One by which more would be deleted counts after seven days. Until then a conversation is deleted only if the version before **and** the new one say so. Administrators and auditors are told, and it can be taken back.
- The screen says how many conversations a change deletes before it is saved.
- Rules that can't be read delete nothing: the job fails, and administrators are told.
- Each transaction that deletes reads the rules and holds anew, under a lock that a change and a hold wait for. A hold that was accepted is never too late for what is still there.
- Every change, hold and deletion is in the record of changes, without the text. The reason of a hold is only with the hold.

## The API

```
GET    /conversation-rules                    the rules, those that count until then, and the holds
PUT    /conversation-rules                    {"version": 4, "rules": [{"delete_days": 365}]}: all of them
POST   /conversation-rules/preview            {"rules": [...]}: how many more they would delete
POST   /conversation-rules/holds              {"name", "reason", "people", "workspaces", "first_day", "last_day"}
DELETE /conversation-rules/holds/{id}         ends in seven days
POST   /conversation-rules/holds/{id}/go-on   it doesn't end after all
GET    /conversations/rules                   for a person: what counts for theirs
```

Administrators change them; auditors read. `version` is the one that was looked at: when somebody else was faster, the answer is 409. None of it shows what is in a conversation.

## The jobs

- `conversations.clean` removes what people deleted, every ten minutes and after each deletion.
- `conversations.expire` removes what is older than the rules allow, once a day.

Both go through one workspace and one kind after the other, so a workspace that keeps everything costs nothing. They delete at most 200 conversations or 5,000 messages at a time.

Measured in a database in memory, with 3 million messages of 15,000 people, 10,001 workspaces and a hold of 1,000 people:

| | |
|---|---|
| Remove 128,342 old conversations with 1.28 million messages | 113 s |
| Store a question and its answer meanwhile, 8 people at a time | 20.7 ms, 99 % within 28.8 ms (before: 20.2 and 28.7) |
| Look again when only held ones are left | 0.5 s |
| Count what a change would delete | up to 5.9 s; after 15 s it stops and says that there are more than it can count |

## Not there yet

These are the next parts of #622: chats without a record, reading somebody else's conversations with a right of its own, answering a person's request to delete their data, applying deletions again to a restored backup, and what agents remember of a run without a conversation.
