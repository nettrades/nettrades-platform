# Agent Studio

People build assistants without code (#288, ADR-042): a "contract helper", for example, that knows how the organisation writes and answers from three chosen documents. The code is `src/core/assistants.py`, on migration 0061. The screen is `assistants.js` in the web chat; the [user page](../user/assistants.md) says how to use it.

An assistant has:

| Field | What it is |
|---|---|
| `name`, `about` | Up to 80 and 300 characters |
| `instructions` | What the model is told before every question, up to 20,000 characters |
| `starters` | Up to 6 questions that the chat can offer to begin with |
| `model` | A name from `GET /v1/models`. Without one, the person or the [rules](model-rules.md) choose |
| `documents` | `{}` for all documents of the workspace, `{"file_ids": [...], "limit": 6}` for up to 100 chosen ones, or nothing |
| `checks` | Up to 20 questions with what a good answer says: [below](#checks-before-a-new-version-is-used) |

An assistant with steps is a [workflow](workflows.md): it isn't asked in a chat, but runs from its first step to its last.

## The API

```
GET    /studio/assistants                       one's own, the shared ones and those for everybody, the newest first; limit, before
POST   /studio/assistants                       the fields above, and "shared": "private" or "workspace"
GET    /studio/assistants/{id}                  everything in it; ?version=3 for an earlier version
PUT    /studio/assistants/{id}                  the fields above, and "version": the one that was changed
DELETE /studio/assistants/{id}
PUT    /studio/assistants/{id}/sharing          {"shared": "workspace"}
PUT    /studio/assistants/{id}/offer            {"version": 3}: for everybody in the organisation
DELETE /studio/assistants/{id}/offer            only its own workspace has it again
GET    /studio/assistants/{id}/versions         who made which version, and when
POST   /studio/assistants/{id}/versions/{n}/restore   {"version": 4}: the latest one
POST   /studio/assistants/{id}/versions/{n}/checks/{i}    asks version n its question i
GET    /studio/assistants/{id}/file             as a signed file; ?version=3
POST   /studio/assistants/from-file/look        the file: what is in it, before it is added
POST   /studio/assistants/from-file             the file: add it; ?keep_model=false leaves its model out
```

The header `X-NETTRADES-Workspace` names the workspace; whoever is in only one can leave it out.

## Who may do what

- An assistant is in one workspace. It is private until its owner shares it there.
- Whoever sees an assistant can use it and read what is in it.
- Only its owner changes it. An administrator can delete a shared one.
- Only people who are signed in: a service and an application key have no way in.
- The database keeps this apart too: every query runs with Row-Level Security for the person and the workspace.

## For the whole organisation

An administrator can offer a shared assistant to everybody. They offer **one version**, the one that they looked at.

| | In its own workspace | Everywhere else |
|---|---|---|
| Which version answers | The one in use | The offered one |
| After its owner changes it | The new one, at once | Still the offered one, until an administrator offers the new one |
| What can be read | Every version | The offered version |
| Who can change or delete it | Its owner; an administrator can delete it | Nobody |

- `offered` is that version, and `here` says whether the assistant belongs to the workspace that was asked about.
- Offering another version than the one in use gives 409: somebody changed it since the administrator looked.
- An assistant that answers from chosen documents can't be offered, because people elsewhere can't read them (422). One that answers from **all** documents can: it searches those of the workspace in which it is asked.
- Its owner takes it back in its own workspace, and an administrator in any. It is also taken back when its owner stops sharing it.
- The database keeps to this by itself: from another workspace the policies allow only reading, and only the offered version.

## Versions

Every change makes a new version, and none is ever changed afterwards. Going back makes a new version with the content of the old one. If somebody else has changed the assistant in the meantime, the answer is 409 and nothing is lost.

`latest` is the last version and `in_use` the one that answers. They differ only while a version waits for its checks. A change names the latest one.

## Checks before a new version is used

```json
{"question": "How long is the notice period?",
 "says": ["three months | 3 months"],
 "never": ["legal advice"],
 "names_passage": true}
```

- **`says`:** each line must be in the answer. `|` stands between several ways to say it; one of them is enough. **`never`:** none of them is in it. **`names_passage`:** the answer names a passage that it was given, such as `[1]`. Large and small letters, spaces and the kind of quotation marks make no difference. A word is also found inside a longer one.
- **A new version with checks waits.** The one before it goes on answering until every check has passed. Then the new one is used, by itself. Without checks a version is used at once.
- **Two exceptions:** the first version replaces nothing, so it is used at once. Going back to a version that has been in use stays one action.
- **Each request asks one question**, so a browser shows how far it is, and what has been answered stays when something breaks off. It is an ordinary question: with the rights of the owner, the organisation's rules for models, and a place in the queue. Its temperature is 0. When no model answers, nothing is stored, because that says nothing about the assistant.
- **Only the owner** runs them and sees the answers, which can come from documents that others may not read. The answers are encrypted like the versions.
- **Why words, and not a model that judges:** the same answer always gets the same result, everybody sees why it failed, and it costs nothing. What a check can't say this way, a person reads: the answer is shown.

## Asking one

```json
{"messages": [{"role": "user", "content": "Is this clause usual?"}], "nettrades": {"assistant": "ast_..."}}
```

- The model gets the instructions in its system message, before the person's own.
- If the assistant names a model, that one is asked. The organisation's rules for models still apply.
- Its documents are searched as for [any question](documents.md), with the rights of the person who asks. If the question names documents itself, those are used.
- The answer names it: `"nettrades": {"assistant": {"id": "ast_...", "version": 3, "name": "Contract helper"}}`, in the first event when it is streamed. A conversation that is kept says so too, and `nettrades_inference_request` has the ID and the version.

| Code | When |
|---|---|
| 404 `assistant_not_found` | There is none for this person in this workspace |
| 403 `assistant_not_allowed` | The question comes with an application key |
| 503 `assistant_unavailable` | It can't be read right now. There is no answer without it |

## As a file

An assistant leaves as one file and can be added on another Coordinator (`src/core/agent_packages.py`). It is a ZIP file, uncompressed, of at most 256 kB:

```text
letters.nettrades.zip
├── plugin.json                  an Agent Plugin 1.1: name, version, description
├── skills/letters/SKILL.md      the instructions, as an Agent Skill
└── ai.nettrades/                what only NETTRADES reads
    ├── assistant.json           name, about, starters, model
    ├── permissions.json         what it asks for: today no tools, no network
    ├── files.json               the SHA-256 checksum of each file above
    └── signature.json           an Ed25519 signature of files.json, and the public key
```

- **The name `ai.nettrades`** is a name and no address: nothing is asked there. The [standard](https://agent-plugins.org/specification) wants a domain name of the maker, written backwards, so that two makers never use the same folder.
- **Never in it:** documents, checks, chats, the ID or name of a person, workspace or Coordinator. The file only says that the assistant answered from documents.
- **The signature** is made with the key `nettrades-packages`, which never leaves OpenBao. Checking it needs no connection. It says that nothing was changed since then, not whose key it is: both sides see the short form of the key and can compare it.
- **A file is refused** when it holds any other file, when it asks for more than assistants can do here, or when it differs in one byte from what NETTRADES writes for the same content. It is read in memory and never unpacked to a disk.
- **Added** is always a new, private assistant of the person, without documents. The record of changes says who saved or added one, with the checksum of the file and the key.
- **Off:** `assistants.files` in the [settings](settings-and-retention.md).

| Code | When |
|---|---|
| 403 | An administrator has turned the files off |
| 413, 422 | The file is too large, was changed, or isn't an assistant. The answer says which |
| 503 | OpenBao can't be reached, so nothing can be signed. Files can still be added |

## What is kept

Each version is encrypted with a key of its own, which comes from [the files' key](files.md). The [record of changes](changes-and-audit.md) says who made, changed, shared, offered or deleted which assistant, never what is in it.

A deleted assistant is gone with all its versions; the conversations with it stay. When a [person's data are deleted](conversation-rules.md#deleting-a-persons-data), their private assistants go. Shared ones stay, because others use them.

## Size

Up to 200 of a person's own in one workspace, and any number of shared ones. Measured in a database in memory, with 600,000 assistants in 1,001 workspaces, half of them in one and 20,000 offered to everybody: 9 ms for a page of the list, wherever it starts and in every workspace, and 4 ms for one assistant.

## Not built yet

Tools and skills, checks in the saved file, documents for the whole organisation, and adding a saved assistant on a NODE ([#288](https://github.com/nettrades/nettrades-platform/issues/288)). An assistant can only answer. It can't act until the rules for what an agent may do are there (#293).
