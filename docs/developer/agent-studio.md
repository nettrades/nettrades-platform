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

## The API

```
GET    /studio/assistants                       one's own and the shared ones, the newest first; limit, before
POST   /studio/assistants                       the fields above, and "shared": "private" or "workspace"
GET    /studio/assistants/{id}                  everything in it; ?version=3 for an earlier version
PUT    /studio/assistants/{id}                  the fields above, and "version": the one that was changed
DELETE /studio/assistants/{id}
PUT    /studio/assistants/{id}/sharing          {"shared": "workspace"}
GET    /studio/assistants/{id}/versions         who made which version, and when
POST   /studio/assistants/{id}/versions/{n}/restore   {"version": 4}: the latest one
```

The header `X-NETTRADES-Workspace` names the workspace; whoever is in only one can leave it out.

## Who may do what

- An assistant is in one workspace. It is private until its owner shares it there.
- Whoever sees an assistant can use it and read what is in it.
- Only its owner changes it. An administrator can delete a shared one.
- Only people who are signed in: a service and an application key have no way in.
- The database keeps this apart too: every query runs with Row-Level Security for the person and the workspace.

## Versions

Every change makes a new version, and none is ever changed afterwards. Going back makes a new version with the content of the old one. If somebody else has changed the assistant in the meantime, the answer is 409 and nothing is lost.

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

## What is kept

Each version is encrypted with a key of its own, which comes from [the files' key](files.md). The [record of changes](changes-and-audit.md) says who made, changed, shared or deleted which assistant, never what is in it.

A deleted assistant is gone with all its versions; the conversations with it stay. When a [person's data are deleted](conversation-rules.md#deleting-a-persons-data), their private assistants go. Shared ones stay, because others use them.

## Size

Up to 200 of a person's own in one workspace, and any number of shared ones. Measured in a database in memory, with 600,000 assistants in 1,001 workspaces, half of them in one: 5 ms for a page of the list, wherever it starts, and 3.5 ms more for a question that names an assistant.

## Not built yet

Tools and skills, tests before a new version counts, sharing with the whole organisation, and export to another Coordinator or a NODE ([#288](https://github.com/nettrades/nettrades-platform/issues/288)). An assistant can only answer. It can't act until the rules for what an agent may do are there (#293).
