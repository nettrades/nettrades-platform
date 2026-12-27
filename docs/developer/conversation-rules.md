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
| `unrecorded` | Whether people may chat without a record | `false` |

What a rule leaves out (`null`), a wider one says: a kind in a workspace, then the workspace, then the kind, then the organisation. `keep_days` is different: the longest that applies counts, and it comes before `delete_days`.

## Holds

A hold keeps what it covers, whatever the rules say and whatever people delete: people, workspaces, days, or what these have in common. It counts at once and is named, with a reason. It also holds what belongs to a closed account or an archived workspace. Who ends it says why, and it goes on for seven days. The screen still shows the last 50 that have ended, with both reasons.

## Chats on a NODE

The Launcher saves chats with the models of a computer [on that computer](node-architecture.md#what-the-node-saves-9). On a NODE of the organisation the same rules count for them (#644). Each NODE gets them with the answer to its heartbeat, as `policy.chats`, and keeps them, so they count without a connection too.

- **Which rules:** the one for the whole organisation, and the one for the kind `models`. A NODE doesn't know who uses it or which workspace they are in, so the exceptions of workspaces don't count there.
- **Which chats:** those that began after the computer joined. Older ones are the person's own.
- **Holds:** while a hold covers everybody, with or without days, no NODE removes a chat. A hold of some people or workspaces can't cover chats on NODEs; the screen says so.
- **The person sees it:** the choice of a time in the Launcher is greyed out, with the rule in words, and before a chat is deleted the Launcher says whether the organisation keeps it.
- **What it can't do:** the chats stay on that computer. The organisation can't read them from the Coordinator, and they are gone when the computer is lost. Someone who has full control of their computer can remove the NODE's data. Where records have to be complete, people should use the web chat, which is kept on the Coordinator.

## Why nothing is deleted by mistake

- Every change is a new version. One by which more would be deleted counts after seven days. Until then a conversation is deleted only if the version before **and** the new one say so. Administrators and auditors are told, and it can be taken back.
- The screen says how many conversations a change deletes before it is saved.
- Rules that can't be read delete nothing: the job fails, and administrators are told.
- Each transaction that deletes reads the rules and holds anew, under a lock that a change and a hold wait for. A hold that was accepted is never too late for what is still there.
- Every change, hold and deletion is in the record of changes, without the text. The reasons for a hold and for its end are only with the hold.

## The API

```
GET    /conversation-rules                    the rules, those that count until then, the holds, and the last ones that have ended
PUT    /conversation-rules                    {"version": 4, "rules": [{"delete_days": 365}]}: all of them
POST   /conversation-rules/preview            {"rules": [...]}: how many more they would delete
POST   /conversation-rules/holds              {"name", "reason", "people", "workspaces", "first_day", "last_day"}
POST   /conversation-rules/holds/{id}/end     {"reason"}: ends in seven days
POST   /conversation-rules/holds/{id}/go-on   it doesn't end after all
GET    /conversations/rules                   for a person: what counts for theirs
```

Administrators change them; auditors see them. `version` is the one that was looked at: when somebody else was faster, the answer is 409. None of it shows what is in a conversation.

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

## Reading other people's conversations

An audit or a legal matter can need what people wrote. No role includes that, also not the administrator's. An administrator gives **one person** an access: a reason, whose conversations (people, workspaces, or what both have in common), of which days, and for 1 to 90 days. The person signs in as always and reads on the page `/reading`. The code is `src/core/conversation_access.py`, on migration 0042; the administrator's screen is `launcher/conversations-access.js`.

- **Administrators and auditors are told** of each new access, and so is its reader. Who has another administrator beside them can't give it to themselves.
- **Every look is recorded before anything is shown**, in the same transaction: who, with which access, at which conversation. If it can't be recorded, nothing is shown. The reason and the text aren't in the record of changes.
- **A copy** can be taken only if the access allows it. It is a line of JSON per conversation, with every message and the files.
- **It shows what the organisation keeps**: every version of a message, and what its person took off their list. What the rules let go isn't shown, unless a hold keeps it.
- An administrator can end an access at once. It also ends when its reader's account is closed. While a copy is being taken, the access is checked again every 20 conversations.
- **An application key and a service have no way in.**

The chat tells people that a named person can be allowed to read for an audit. That is not enough for every law: the organisation tells its people beforehand, and checks with its lawyer whether an assessment is needed ([ICO on monitoring workers](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/employment/monitoring-workers/specific-data-protection-considerations-for-different-ways-or-methods-of-monitoring-workers)). That who decides about an access isn't who reads, and that both are recorded, is also how [Microsoft Purview](https://learn.microsoft.com/purview/insider-risk-solution-privacy) does it.

```
GET    /conversation-access                              for administrators and auditors: those that are open
POST   /conversation-access                              {"reader", "reason", "days", "people", "workspaces",
                                                          "first_day", "last_day", "may_download"}
DELETE /conversation-access/{id}                         ends it at once
GET    /conversation-access/mine                         for a person: what they may read
GET    /conversation-access/{id}/conversations           50 at a time, the last one first
GET    /conversation-access/{id}/conversations/{person}/{conversation}
GET    /conversation-access/{id}/download                if it allows a copy
```

An access names at most 100 people and 100 workspaces. Measured in a database in memory, with 1.5 million conversations in 1,001 workspaces:

| The first page of | |
|---|---|
| One person | 3 ms |
| 100 people | 43 ms |
| A workspace with a million conversations, also for later pages | 8 ms |
| 100 workspaces | 1.1 s |

## Chats without a record

Where `unrecorded` is `true`, the web chat offers **🕶 Chat without a record**. Only the open page has what is said. The Coordinator stores no text, but it records that the person asked, when, and which model answered. A question to an expert is kept as always.

The Coordinator refuses a person's question without a conversation (403) where it isn't allowed, whatever page or program sends it. A change counts at once, because it deletes nothing. A hold can't cover such a chat, and the screen says so. Programs with an application key have no conversations, so this rule isn't about them.

Google's assistant has [the same choice for administrators](https://knowledge.workspace.google.com/admin/generative-ai/gemini-app/enable-temporary-chats-in-gemini-app), also off at first where an organisation archives its chats.

## What agents remember

LangGraph keeps the state of each run in the database `checkpoints`, so that a run can go on after a fault. The code that removes it is `src/core/agent_memory.py`, in the job `agents.forget`, once a day:

- **A person's question to the agents** is removed as soon as it is answered. If the process stops before that, the job does it a day later.
- **A program's conversation** (`POST /invoke` with a `thread_id`) follows the rules for conversations with agents. It isn't known to whom it belongs, so the longest time of all workspaces counts, and nothing is removed while there is any hold.

Measured in a database in memory, with 300,000 runs of five steps each: 60,000 old ones removed in 5.7 s, and 0.08 s when there is nothing to remove.

## Deleting a person's data

When somebody asks for it, an administrator has their data deleted ([how](../user/people-and-roles.md#when-somebody-asks-you-to-delete-their-data)). The code is `src/core/identity/erasure.py`, on migration 0043.

- **What counts:** "keep at least" and holds. "People may delete" and "delete after" are about ordinary days, so they don't keep anything after such a request.
- **A question to an expert** is held like a conversation, and its person can't delete it while a hold covers it.
- **The account has to be closed first.** After that it can't be opened again or given a role. Only an owner starts it for an owner.
- **The job `people.erase`** does the work, at once and then every day, for as long as something is kept. Each step can be done again. While the sign-in service doesn't answer, the rest is deleted, and the account is tried again.
- **The record** has when it was started, by whom, and how many of each are gone. The records of changes only have IDs of people and invitations. A page looks the names up when it shows them.
- **A restored backup** gets the requests back, and the job goes on from there.

```
GET  /identity/people/{id}/erasure    for administrators and auditors: what goes, what stays and why
POST /identity/people/{id}/erasure    {"received_on"}: starts it, and answers with the same
```
