# Workflows

People build workflows without code (#977, ADR-042): look up the open leads, write a letter for each, and sum them up. LangGraph runs them, and it is the only engine. For those who build them there is a [guide](../user/workflows.md).

| File in `src/core` | What it does |
|---|---|
| `workflow_format.py` | What a workflow is: its steps, what each may say, and how values go from one to the next |
| `workflow_runs.py` | Makes a LangGraph graph of it, runs it in the background and keeps what each step gave |
| `assistants.py` | Keeps the workflows: a workflow is an [assistant](agent-studio.md) with steps |
| `workflow_examples.py` | Examples to begin with. The page offers what is in this list |
| `routes/workflows.py` | The API |

Migration 0091 has the tables.

## Why a workflow is an assistant

Both are something that people build, try, share and change. So they share the versions, the encryption, who may see and change them, offering one to everybody and the record of changes. Three things differ:

- A workflow isn't asked in a chat. Somebody begins a **run** of it.
- A new version always waits until its owner **publishes** it. Until then only the owner can run it.
- It can't be saved as a file yet.

An assistant never becomes a workflow, nor the other way round.

## What a workflow looks like

It is an outline: steps, and steps inside steps. Nobody draws lines between them, so there are no loose ends and no circles that never stop.

```json
{
  "format": 1,
  "asks": [{"name": "customer", "label": "Which customer?", "needed": false}],
  "steps": [
    {"id": "leads", "kind": "system", "capability": "crm.leads.search",
     "arguments": {"text": "{{input.customer}}"}},
    {"id": "each", "kind": "for_each", "list": "{{leads}}", "most": 10, "steps": [
      {"id": "letter", "kind": "ask", "instructions": "Write a friendly reminder for {{item.name}}."}
    ]}
  ]
}
```

| Kind | What it does | It gives |
|---|---|---|
| `ask` | Asks a model, or an assistant. `gives` names the fields that the answer must have | The answer, as text or with these fields |
| `documents` | Searches the documents of the workspace | The passages that fit best |
| `system` | Asks a connected business system. It can only read | A list of entries |
| `if` | Goes one way or the other: `steps` or `otherwise` | What the last step of that way gave |
| `for_each` | Does its steps for each entry of a list, 25 unless `most` says otherwise, and 100 at most | A list: what its last step gave for each entry |

**References** stand for values: `{{input.customer}}` is what the person filled in, `{{leads}}` what a step gave, `{{leads.0.name}}` a field of its first entry, `{{leads.count}}` how many there are, and `{{item}}` the entry that a loop is at. A step can refer only to steps that are always done before it. That is checked when the workflow is saved.

Limits: 100 steps, 4 levels deep, 20 questions at the start, and 2,000 steps done in one run.

## The API

```
GET    /studio/workflows/steps            the kinds of steps, what the connected systems can be asked, and examples
POST   /studio/workflows/check            {"workflow"}: is it right? If not, which step and why
GET    /studio/workflows                  one's own, the shared ones and those for everybody; limit, before
POST   /studio/workflows                  {"name", "about", "workflow", "shared"}
GET    /studio/workflows/{id}             everything in it; ?version=3
PUT    /studio/workflows/{id}             a new version, which waits. "version" is the one that was changed
POST   /studio/workflows/{id}/publish     {"version": 3}: this one runs from now on, also an earlier one
POST   /studio/workflows/{id}/runs        {"input": {"customer": "..."}}: begins a run; "version" to try one
GET    /studio/workflow-runs              one's own runs; workflow, limit, before
GET    /studio/workflow-runs/{run}        what each step gave
POST   /studio/workflow-runs/{run}/stop   it begins no further step
```

Sharing a workflow, its versions, offering and deleting it are under `/studio/assistants/{id}`, as for every assistant.

## The page

It is our own, in plain JavaScript and SVG, without a library: nothing to license, to build or to keep up to date. The Launcher, the admin console and the web page `/workflows` show the same files.

| File in `launcher` | What it does |
|---|---|
| `workflows-admin.js`, `.css` | The list, and what the parts share |
| `workflow-editor.js` | Building one: changes, undo, saving, publishing |
| `workflow-run.js` | Running one, and watching it |
| `workflow-canvas.js`, `.css` | The picture: cards, lines, the mouse and the keyboard |
| `workflow-step.js` | The settings of a step, and what a step gave |
| `workflow-outline.js` | What a workflow is: moving, copying, undo, and where each card goes. Without a page, so tests can run it alone |

- **The picture follows from the outline.** `layout()` computes every place, so nobody arranges cards, and the picture is never stored.
- **The server says what there is.** `GET /studio/workflows/steps` names the kinds, their fields, and in `form` how each is asked for (`MAKE` in `workflow-step.js`). A new kind, field or example needs no change of the page. What the page doesn't know, it keeps and shows as it is.
- **The server checks.** The page sends each change to `/check`, and marks the step that isn't right.
- **Every card is a button in a list,** so the keyboard and a screen reader get along with it. The lines are only for the eye.
- **Changes that aren't saved** stay in memory when another page of the Launcher is opened, and the list offers to go on with them. They are never written to the disk.
- The web pages pass on only what is in `deploy/docker/nettrades-ui/app/workflows.py`, and the Launcher what is in `OWN` of `coordinator-api.js`: the same list, which a test compares.

`launcher/test-e2e/web-workflows.js` does all of it in a real window. 100 steps, the most there can be, are drawn in about 20 ms.

## Whose rights a run has

- **Those of the person who began it,** never those of whoever built it. They are looked up before every step: somebody who has left the workspace gets nothing more.
- **Only that person sees the run.** Neither the owner of the workflow nor an administrator does. The database keeps to this by itself (Row-Level Security).
- **A question to a model** counts like every other: the organisation's [rules](model-rules.md), quotas and records hold.
- **What comes from a system or a document is data.** In the instructions the model sees only its name, and the value stands between marks below them.
- **Nothing is changed in a system,** and nothing is searched on the web. Changes come with approvals (#293).

## When something goes wrong

- **The server stops in the middle:** another runner goes on. Each result is stored when its step is done, and a step that has one isn't done again.
- **A step fails:** the run ends there and says which step and why. If one of several systems doesn't answer, that is a failure too: half an answer would look like a whole one.
- **An administrator [stops the agents](building-agents.md#stopping-all-agents):** runs wait, and go on when agents may work again.
- **A new version is published:** runs that have begun keep theirs.

States: `queued`, `running`, `held`, then `done`, `failed` or `stopped`.

## What is kept

| Where | What | How long |
|---|---|---|
| `nettrades_workflow_run`, `nettrades_workflow_step` | What the person filled in and what each step gave, encrypted | `retention.workflow_runs_days` after the end: 30 days unless an administrator [changes it](settings-and-retention.md) |
| `checkpoints` (LangGraph) | At which entry each loop is, and nothing else | Until the run ends |

When a [person's data are deleted](conversation-rules.md#deleting-a-persons-data), their runs go too.

## When the format changes

What people built must open in every later release, so:

1. **Add a field or a kind** to `KINDS` in `workflow_format.py`, with its work in `_WORK` of `workflow_runs.py`. The page draws it from `GET /studio/workflows/steps`. Give a new kind an icon and a colour in `workflow-canvas.js` and `.css`; without them it gets those of an unknown one.
2. **Change what a step means** only as a new `v` of its kind. The old one stays.
3. **Change the outline itself** only as a new `format`, with a function that turns the one before it into it.
4. **Put an example** into `src/core/tests/workflows/`. Never change or delete one that is there.

A release that doesn't know a field, a kind or a version refuses it and says so. It never leaves it out.

## Size

Measured on one computer with a model that answers at once: a run of 201 steps took 4.5 seconds, so NETTRADES itself needs about 22 ms for a step; the rest is the time of the models and systems. With 200,000 ended runs of one person, a page of the list took 24 ms, wherever it starts, one run with 201 results 33 ms, and beginning one 37 ms. Each run is a [background job](background-jobs.md), so more replicas do more of them at the same time.

## Not built yet

A start at a set time, steps that wait for a person or change something, several steps at the same time, building one by describing it, and saving one as a file ([#977](https://github.com/nettrades/nettrades-platform/issues/977)).
