# Projects

A project is for a few people in a [workspace](identity.md) who work on something together (#281). It has instructions for the model, documents of its own, and the chats that each of them has about it. The code is `src/core/projects.py`, on migrations 0065 and 0066. In the web chat it is **📁 Projects**: `static/projects.js`, with the list of documents that the page Documents has too (`static/documents-list.js`). [What people see](../user/projects.md).

## Who sees what

| | A member | A manager | Everybody else |
|---|---|---|---|
| Read the project and its documents, ask in it | Yes | Yes | No |
| Add documents, and delete one's own | Yes | Yes | No |
| Change the project, delete any document, say who is in it, delete it | No | Yes | No |

- **"Everybody else" has no exceptions:** the rest of the workspace, its administrators, the organisation's administrators, services and application keys. For them a project and its documents don't exist (404), and they are in no list and no search.
- **Chats aren't shared.** A chat in a project uses its instructions and documents, but only the person who writes it can read it.
- **A project always has a manager.** The last one can't leave, and can't be made a member. When the accounts of all managers are closed, an administrator finds the project in `GET /projects/without-manager`, with its name and the number of members and nothing else. They can name a manager or delete it.
- **Whoever leaves the workspace leaves its projects** in the same moment. Coming back to the workspace doesn't bring them back into a project.

### How it is kept apart

The database does it, so a mistake in the code can't show a document to the wrong person. Files, documents and passages have a `project_id`. Row-Level Security shows a row that has one only when the transaction names a person who is a member of that project. A program that names nobody gets the workspace's own files and no others. That is so for services, for assistants, and for an older version of the Coordinator that still runs during an update.

A search leaves out the documents of other projects from the start, so they don't push anything out of the results.

## The API

```
GET    /projects                        one's own, the newest first; limit, before
POST   /projects                        {"name", "about", "instructions"}
GET    /projects/without-manager        for administrators
GET    /projects/{id}
PUT    /projects/{id}                   the same fields, and "version": the one that was changed
DELETE /projects/{id}
GET    /projects/{id}/members
GET    /projects/{id}/people?text=      people of the workspace to add, by a part of their name
PUT    /projects/{id}/members/{who}     {"role": "member"} or "manager"
DELETE /projects/{id}/members/{who}     take somebody out, or leave
```

Documents and chats use the addresses that are there already:

| | |
|---|---|
| Add a document | `POST /files?kind=document&name=…&project=prj_…` |
| List them | `GET /documents?project=prj_…`, `GET /files?project=prj_…` |
| Read or delete one | `GET /files/{id}/content`, `DELETE /files/{id}`, as for every file |
| Search | `POST /documents/search` with `"project": "prj_…"`: the workspace's documents and the project's |
| Begin a chat in it | `POST /conversations` with `{"project": "prj_…"}` |
| Its chats | `GET /conversations?project=prj_…`: the person's own |
| Move a chat | `PUT /conversations/{id}/project` with `{"project": "prj_…"}`, or `null` to take it out |

A document stays in the project that it was added to. If two people change a project at the same time, the second gets 409 and nothing is lost.

## In an answer

A question that belongs to a chat gets the project of the chat. A program can't choose another one. A question without a chat names it: `"nettrades": {"project": "prj_…"}`.

- **Instructions.** The model gets those of the project first, then those of an [assistant](agent-studio.md), then the person's own.
- **Documents.** The project's documents are searched for each question. The model uses the passages where they help, and may answer without them. When the question asks for the workspace's documents too, or an assistant names some, both are searched, and the [stricter rule](documents.md#answers-from-the-documents) counts: answer from the passages, or say that they don't have it.
- **The answer says** `"nettrades": {"project": {"id": "prj_…", "name": "…"}, "sources": […]}`.
- **Rights are looked up for each question.** Whoever was taken out can still read their chat, and can't go on with it until they take it out of the project.

| Code | When |
|---|---|
| 404 `project_not_found` | The person isn't in the project, or it was deleted |
| 403 `project_not_allowed` | The question comes from an application key or a service |
| 503 `project_unavailable` | It can't be read right now. There is no answer without it |

Questions to [agents](agent-studio.md) don't use the project yet.

## What is kept

The name, the description and the instructions are encrypted with a key of the project's own, which comes from [the files' key](files.md). The [record of changes](changes-and-audit.md) says who made, changed or deleted a project and who was added or taken out, never what is in it.

- **Deleting a project** deletes its documents as [every file](files.md) is deleted. The chats stay with the people they belong to.
- **When a [person's data are deleted](conversation-rules.md#deleting-a-persons-data),** the projects that nobody else is in go with them. Others go on, with what the person added.
- **After a restore** nobody gets back into a project that they were taken out of since the backup, and a project that was deleted is deleted again.

## Size

A person can be in 200 projects of a workspace. A project has up to 500 members and 1,000 files.

Measured with 50,000 people, 100,000 projects, 800,000 memberships and a million files in one workspace, on a database in memory:

| | Median | Most |
|---|---|---|
| A person's projects | 2.7 ms | 5.4 ms |
| The files of a project | 2.2 ms | 2.9 ms |
| The files of the workspace | 2.4 ms | 3.0 ms |
| One file, with the check of who asks | 2.1 ms | 2.6 ms |

The time follows what is shown, not how much there is. Nothing is kept in a process, so any replica answers any request.

## Not built yet

The screen in the Launcher's own chat, a notification for somebody who is added, agents in a project, and a measured set of questions for the quality of the answers ([#281](https://github.com/nettrades/nettrades-platform/issues/281)).
