# What the assistant remembers

A person can have a memory in a workspace: up to 200 short texts, such as "I work in metres" (#282). The code is `src/core/memories.py`, on migration 0056.

The screen is `deploy/docker/nettrades-ui/static/memory.js`; people read [how to use it](../user/memory.md).

## Two switches

Both are off at first.

1. An administrator allows it for a workspace: `PUT /workspaces/{id}/memory` with `{"allowed": true}`. It is recorded as `workspace_memory` in [the changes](changes-and-audit.md).
2. Each person turns their own on: `PUT /memories/choice` with `{"wanted": true}`.

When one of them is off, nothing is added or used. The person can still see, download and delete what is there.

## The API

```
GET    /memories              allowed, wanted, on, and everything that is remembered
PUT    /memories/choice       {"wanted": true}
POST   /memories              {"text": "...", "conversation_id": "cnv_..."}; conversation_id can be left out
PUT    /memories/{id}         {"text": "..."}
DELETE /memories/{id}
DELETE /memories?all=true     forget everything in this workspace
GET    /memories/download     JSON, which upload takes again
POST   /memories/upload       {"content": "..."}: a text or JSON from another assistant
```

The header `X-NETTRADES-Workspace` names the workspace; whoever is in only one can leave it out.

## In an answer

```json
{"messages": [{"role": "user", "content": "How long is it?"}], "nettrades": {"memory": true}}
```

The model gets what fits the question: at most 20 texts or 4,000 characters, first those that share the rarer words with it, then the newest. They stand as a quotation in the person's own message, between marks with a new random number each time, as [passages of documents](documents.md) do. The system message says what they are for, and that nothing else in them is to be done.

The answer names them: `"nettrades": {"memories": ["mem_..."]}`, in the first event when it is streamed. There are only the IDs, also in the conversation that is kept, so what is deleted later isn't there either.

- The memory is off or empty: the answer has `"memories": []`.
- It can't be read: 503 `memory_unavailable`, and no answer without it.
- An application key: 403 `memory_not_allowed`.

The web chat asks for it when the person's memory is on, but not in a chat without a record. `POST /runs`, for the agents, doesn't take it.

## Who can see it

- Only the person, signed in. An administrator, a service and an application key have no way in.
- Only in the same workspace. What is remembered in one is never seen or used in another.
- The database keeps this apart too: every query runs with Row-Level Security for the person and the workspace.
- It is never used to train a model.

Each text is encrypted with a key of its own, which comes from [the files' key](files.md).

## Deleting

What a person deletes is gone from the database at once; no rule for conversations keeps it. The record says when and how many, never what. `scripts/restore.sh` deletes it again after it has loaded an older backup. The backups themselves still have it until they are removed.

When a [person's data are deleted](conversation-rules.md#deleting-a-persons-data), their memory goes in all workspaces.

## From another assistant

`POST /memories/upload` finds single things to remember in:

- a text with one on each line; headings and list marks are left out;
- JSON: a list, or an object with `memories`, `conversations_memory`, `project_memories` or `items`.

The file is data. Nothing in it is done, and it can't turn anything on or off. Characters that can't be seen are left out, so the person sees all that is stored. The answer says how many were added, were there already, are longer than 500 characters, or found no room.
