# The assistant's tools on a NODE

A model on a NODE can look things up on the computer and answer from what it found. Where the person allows it, it can also change text files, and asks before each change (#645, [ADR-050](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md#adr-050)). The loop runs in the NODE's daemon (`nettrades-node/internal/agent`), so the same rules hold for the Launcher and for every program. Nothing leaves the computer.

The tools are off until the person has chosen a folder.

## A question with tools

`POST /v1/responses`, in the shape that OpenAI's Responses API has for tools that run on the server:

```json
{
  "model": "Qwen3.5-4B-Q4_K_M.gguf",
  "input": "What did we plan to spend on training?",
  "tools": [{"type": "mcp", "server_label": "nettrades"}]
}
```

Each call is an item of the answer: the tool, its arguments, and what it gave or why it didn't.

```json
{
  "status": "completed",
  "output": [
    {"type": "mcp_call", "server_label": "nettrades", "name": "search_files", "arguments": "{\"text\":\"training\"}",
     "status": "completed", "output": "reports/2026/budget.txt, line 3: Training: 1,350 euro\n", "error": null},
    {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "1,350 euro (reports/2026/budget.txt)."}]}
  ]
}
```

- `"stream": true` gives the events of all steps in one stream.
- `"allowed_tools": ["read_file"]` offers only some of the tools.
- The caller can have tools of its own beside them. When the model asks for one, the run ends, and goes on with the next request. That request has the earlier `output` in its `input`; `previous_response_id` isn't supported.
- One entry of `tools` for each program: `nettrades` is the NODE's own tools for files, `documents` is [the documents that the person added](#documents), `code` lets the model [calculate with code](#code), another `server_label` is [a program that the person added](#programs-with-tools-mcp). One that isn't there or is off is refused, as is `"require_approval": "always"`. When the person is asked is their choice, whatever the request says.

## The tools

| Tool | What it does | Its limit |
|---|---|---|
| `list_files` | what is in a folder | 200 names |
| `read_file` | a text file, in parts | 12,000 characters in one part, files up to 8 MB |
| `search_files` | names and lines that have a text | 40 places, 20,000 files, 10 seconds, files up to 2 MB |
| `write_file` | makes a text file, or replaces the text in one, after the person said yes | 200 kB before and after |

When there is more, the answer says so. Only text can be read. A Word file can be [added as a document](#documents).

## A change asks first

`write_file` is offered only when at least one chosen folder may be changed. That is off for every folder until the person turns it on in Settings, Privacy.

1. The NODE prepares the change from the call and the file: which file, where it is, what is in it and what would be in it. A call that isn't possible is refused without a question.
2. The question waits at the NODE, and the run waits with it. The time that the person takes doesn't count for the run's limit.
3. The Launcher shows it over every screen, with each line that goes or comes. Nothing in it is in the model's words.
4. After a yes, everything is checked again: the rules, the folder and the file. When one of them is different by now, nothing is written.

- **A yes counts for one change, once.** There is no "always allow".
- **Everything else is a no:** no answer within five minutes, no Launcher open on the computer, a caller that has gone, or a NODE that stops. After a no, the run can't ask for another change.
- **Only the Launcher's token can answer.** A program can't see or answer the questions, also not its own. The question shows the name of its key.
- **The file is safe:** the same open file that was compared is written. Its text of before stays beside it, under a name that begins with a dot, until the new one is on the disk. A new file never replaces one that has come in the meantime.
- Files that aren't UTF-8 can be read, but not changed. The ends of lines stay as they are in the file.
- The question warns when opening a file with such a name can run it as a program.

The Launcher's side of it (`main/question-loop.js`) asks for the questions with a request that waits up to 25 seconds. That is also how the NODE knows that somebody can answer.

## Programs with tools (MCP)

A person can add other programs with tools, such as one for a calendar or a database. They speak the [Model Context Protocol](https://modelcontextprotocol.io/specification/2026-07-28) over their standard input and output (`nettrades-node/internal/mcp`; versions 2024-11-05 to 2026-07-28). The NODE needs none of them: it comes with no such program, and installs none (ADR-025).

Two things are approved, one after the other:

1. **The program.** Adding it starts nothing. The Launcher shows the command, the file that it starts, and the arguments that name nothing on this computer (`elsewhere`). The NODE can't see what is behind such a name, for example a package on the internet; a name with an exact version is the safer one.
2. **Its tools**, each with its description and its parameters, exactly as the model gets them. Each is then `off`, `ask` or `always`.

An approval is a SHA-256 digest. For the program it covers the file, the arguments and the files that they name; for a tool its name, title, description, parameters and whether it says that it only reads. **When one of them changes, it isn't used until the person approves it again.**

- **`ask` is what a tool begins with.** The Launcher shows the program, the tool and the complete arguments, and the rules are those of [a change to a file](#a-change-asks-first): five minutes, only the Launcher, a yes for one call.
- **`always`** can be chosen only for a tool that says it only reads and stays on this computer. That is the program's own word, so the person decides whether to believe it.
- **A program runs as the person**, with what they can reach. It isn't in a sandbox. That is why nothing starts without an approval, and why a NODE that runs for the whole computer uses none.
- **In an organisation**, only the programs that its Coordinator lists in `agent_servers`, with exactly their command and arguments. Without a list there are none.
- **Settings** such as a token are encrypted with the [data key of the computer](node-architecture.md#what-the-node-saves-9). The program gets them in its environment, with the few names it needs to run and no others. The program's own folder is the last one of its `PATH`, so `npx`, given with its whole path, finds the `node` beside it. No route gives their values.
- It starts with the first question that needs it, and stops after ten minutes without one. A call takes two minutes at most. With the program, everything that it started ends.
- What a tool gives is information for the model, as a file is. It is cut after 12,000 characters.

A run can have 60 tools, and a NODE 20 programs.

## Documents

A person can add documents, and a model finds what is in them (#647). They stay on this computer and need no network. This is for people who work with a NODE alone; an organisation's [documents](documents.md) are on its Coordinator.

```json
{"model": "Qwen3.5-4B-Q4_K_M.gguf", "input": "How long is the notice?",
 "tools": [{"type": "mcp", "server_label": "documents"}]}
```

The model gets one tool, `search_documents`, and is told to write the number of a passage after what it says. The call has the passages that it got, each with its number:

```json
{"type": "mcp_call", "server_label": "documents", "name": "search_documents", "arguments": "{\"query\":\"notice\"}",
 "status": "completed", "output": "[1] lease.docx, Notice\nThe tenant can cancel three months before.",
 "nettrades": {"sources": [{"number": 1, "document": "5f0c…", "name": "lease.docx", "passage": 2, "heading": "Notice"}]}}
```

`GET /v1/documents/{document}/passages/{passage}` gives the text behind a source. A passage keeps its number in a conversation, as long as the next request brings the earlier `output` along.

- **What can be added:** PDF, Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), OpenDocument (`.odt`, `.ods`, `.odp`), Markdown, text, CSV, JSON and logs, up to 50 MB and the text of 2,000 pages each. What the person doesn't see in an office file isn't read, because they couldn't check an answer that comes from there: hidden text, sheets, rows and slides, and what was deleted with changes tracked. A document with nothing to read is refused, with the reason.
- **Office files** are read by the NODE's own code (`internal/documents/read.go` and `office.go`), by the [rules of the Coordinator](documents.md). A source has the number of the sheet or slide, and its name or title. No formula is computed and no address in a file is opened. A spreadsheet is read row by row, up to 2 million cells and 500 columns; one with 150,000 cells takes about a second.
- **PDF files** are read by PDFium, as on the Coordinator (`internal/pdf`). It is compiled to WebAssembly and part of the NODE program, so there is nothing to install on any system. It gets no file, no network and at most 1 GB of memory, and runs in a process of its own that ends after each file or after five minutes. A source has the page. The words that text recognition added to a scan are read; a scan without them is refused, and the answer says why. One of 814 pages takes 8 seconds.
- **What is kept:** the text in passages of up to 1,200 characters, and not the file. Names and passages are encrypted with the [data key of the computer](node-architecture.md#what-the-node-saves-9).
- **Removing is for good.** A passage is read from the database at the moment that it is found, so one that was removed is never found again.
- **How it finds them:** by their words (`internal/documents/words.go`), with BM25. Another form of a word counts too ("cancelled" and "cancel"), and scripts without spaces are searched by pairs of letters. The words are in the memory only, until ten minutes after the last question.
- **And by their meaning,** when the person gets the model for it: a passage in other words than the question, or in another language. See [below](#documents-by-meaning).
- **When they can be used:** by the rules for files below, except that no folder has to be chosen. The list and removing always work.

Measured with the questions of [XQuAD](https://github.com/google-deepmind/xquad) as [on the Coordinator](documents.md#how-good-it-is): 120 paragraphs as documents, 211 questions in each language.

| | First | First 5 |
|---|---|---|
| Average of Arabic, Chinese, English, German, Hindi and Turkish | 92.1 % | 98.4 % |
| The lowest (Arabic) | 83.9 % | 93.8 % |

```bash
NETTRADES_XQUAD=/folder/with/the/sets go test -run HowGood -v ./internal/documents
go test -run xxx -bench Search ./internal/documents
```

A NODE holds 1,000 documents and 40,000 passages, about 10,000 pages. With 37,500 passages on a desktop computer of 2019, a question takes 12 ms, and the first one after a pause 1.5 s.

### Documents by meaning

The model is [EmbeddingGemma 2](https://huggingface.co/google/embeddinggemma-2), as on the Coordinator: 310 MB, from Hugging Face or ModelScope. The NODE has its address and its SHA-256 (`internal/embedder`), and it is in a folder of its own, `document-search`. It isn't there until somebody asks for it, and everything works without it.

- **On the processor,** in a second engine with the same reduced rights as the first. It takes half of the threads, with a low priority, so the model that answers keeps the graphics card. It needs 1.5 GB of free memory to start, uses about half of that, and ends ten minutes after the last use.
- **In the background.** Passages are read for it eight at a time, the newest document first, and it goes on after a restart. Until then a passage is found by its words.
- **The vectors are encrypted,** as the text is, because they say what a text is about. Removing a document removes them, and removing the model removes them all.
- **Both lists together** give the answer, with the weights that were measured for the Coordinator. When the engine doesn't answer, the words alone do; `by_meaning` in the answer of a search says so.

The same questions as above, by words and meaning:

| Questions | Documents | First | First 5 |
|---|---|---|---|
| English | English | 95.3 % | 100 % |
| German | German | 96.7 % | 99.5 % |
| Arabic | Arabic | 89.6 % | 99.5 % |
| German | English | 84.8 % | 100 % |
| Arabic | English | 89.6 % | 99.1 % |

```bash
NETTRADES_XQUAD=/folder/with/the/sets NETTRADES_MEANING=/folder/with/the/model \
  NETTRADES_LLAMA_SERVER=/path/to/llama-server go test -run HowGood -v ./internal/documents
go test -run xxx -bench Meaning ./internal/documents
```

On the same computer it reads about five passages a second, so a contract of ten pages takes some seconds, and 1,000 pages about 15 minutes. Comparing a question with 37,300 passages takes 38 ms, and the first time after a pause 0.35 s more.

## Code

A model that calculates in its head is often wrong. With `{"type": "mcp", "server_label": "code"}` it gets one tool, `run_python`: it writes a program, the NODE runs it in a sandbox, and the model gets what it printed (#648).

```json
{"type": "mcp_call", "server_label": "code", "name": "run_python",
 "arguments": "{\"code\":\"print(48213 * 9917)\"}", "status": "completed", "output": "478128321\n", "error": null}
```

- **Nothing to install.** Python 3.15 is a file of 15.5 MB beside the NODE program (`python.zip`, with its SHA-256 in `launcher/node-runtime.lock.json`). It is Python compiled to WebAssembly, so the sandbox is the same on every system, and there is no way to run the code without it. The Python of the computer isn't used.
- **What the code has:** Python's standard library, the time, random numbers, and an empty folder of its own that is deleted afterwards. It has no network, no other file, nothing of the environment, and can't start a program. Packages such as pandas aren't there. The folder is closed by the sandbox itself (`internal/python/folder.go`), the same on every system: names stay inside it, and it has no links.
- **Files:** only copies of those that the model names in `files`, ten at most, under the same names, from the [chosen folders](#what-they-can-reach) and by their rules. The request has to have the tools for files too (`nettrades`). The code can't change the person's files.
- **A table** (`.csv`, `.tsv`): when the model can run code, `read_file` gives the first 15 lines and says how code gets all of it. Otherwise a model reads thousands of rows, which takes minutes, and adds them up itself. It still gets later lines when it asks for them.
- **A process of its own** for each run, one at a time, on every system. On Linux and macOS it has the [reduced rights](node-architecture.md#reduced-rights-190-246-linux-and-macos) of the engine as well, with fewer of them.
- **No question to the person** before a run, because the code reaches nothing. The Launcher shows the code of every run.

| Limit of one run | At most |
|---|---|
| Time | 30 seconds |
| Memory | 512 MB |
| Files that it gets | 50 MB together |
| Files that it writes | 64 MB, 1,000 files |
| What it prints | 12,000 bytes; the rest is left out, and the answer says so |

The answer says which limit ended a run. When a program fails, the model gets the error and the line, and can try again.

`GET /v1/agent` has `"code": {"available", "why"}`. Code follows the [rules for files](#what-they-can-reach), also in an organisation, except that no folder has to be chosen.

## Systems of the organisation

A model can also ask the business systems that are connected on the Coordinator (#829). The NODE has no part in this: they are tools of the caller, as [above](#a-question-with-tools), and the caller is the Launcher (`launcher/connected-tools.js`).

1. The Launcher asks the Coordinator which tools the person who is signed in may use, and offers them to the model as `function` tools.
2. When the model wants one, the run ends. The Launcher asks the Coordinator, with the person's sign-in, and goes on with the answer in the next request.
3. The [Coordinator has the rules](connector-architecture.md#from-a-persons-computer) and looks at them each time.

- **The sign-in stays in the Launcher.** The NODE, the model and the page don't get it.
- **Without a signed-in person there are none of these tools**, also with the Coordinator's own key.
- **When the Coordinator can't be reached,** the page and the model are told, and the tools of the computer go on working.
- One question can make 25 of these calls and take 10 minutes (30 on a slow computer), as a run can.
- **A change needs the person's yes.** For a tool that changes something, the Launcher shows the record and each field before and after, among the questions of the NODE ([Changes](connector-architecture.md#changes)). The time while the person reads doesn't count.
- A program that asks the NODE directly doesn't have them.

## What they can reach

This is about the NODE's own tools for files.

- **Only the chosen folders**, up to 20. A whole disk, the person's whole home folder and the NODE's own data can't be chosen.
- **No links**, also not to a place inside the folder.
- **No names that begin with a dot.** Programs keep settings and keys there.
- The model knows a folder by its name, not where it is on the computer. For a file that isn't there, is a link or is left out, it always gets the same answer.
- **Not for a NODE that runs for the whole computer** (as root, or as the Windows service), because that isn't the account of one person.
- **In an organisation**, only when its Coordinator says `agent_tools: true` in the policy for its NODEs. Changing files needs `agent_changes: true` too. Without that, or before it has answered, they are off.

What stands in a file is given to the model as information. A file can still influence what the model writes, so a change always needs the person, and no tool sends anything.

## Limits of one run

| Limit | At most | Smaller with | `incomplete_details.reason` |
|---|---|---|---|
| Calls of tools | 25 | `max_tool_calls` | `max_tool_calls` |
| Tokens that the model writes | 32,000 | `max_output_tokens` | `max_output_tokens` |
| Time | 10 minutes; 30 on a slow computer | | `max_time` |
| What the model can hold | its context | | `max_context` |

**A slow computer** is one where the model writes fewer than 10 tokens a second in this run, with what it reads counted as a twentieth of that. The time of the tools and of the person doesn't count. When 10 minutes are over, the run goes on for up to 20 more there (#934). The same model answers as well on a processor as on a graphics card, only later. While the engine reads a long question, the caller gets a comment line every 30 seconds, so it knows that the run goes on.

A run that reaches one has the status `incomplete`, and what it had found so far. It stops at once when the caller closes the connection. When the tools are turned off, the next call isn't made.

## Settings and record

These routes need the Launcher's token:

```
GET /v1/agent         {"available", "why", "changes": {"available", "why"},
                      "code": {"available", "why"}, "folders", "tools", "limits"}
PUT /v1/agent         {"folders": ["/home/me/reports"]}: these and no others; [] turns the tools off.
                      "changes": ["/home/me/reports"] names those where files may be changed;
                      left out, that stays as it is
GET /v1/agent/calls   the last 500 calls, the newest first
GET /v1/agent/questions?after=<version>&wait=25
                      {"version", "questions"}: at once, or when there is something new
POST /v1/agent/questions/{id}   {"allow": true} or {"allow": false}, once
GET /v1/documents               {"documents", "available", "why", "kinds", "limits", "meaning"}.
                                "meaning": {"state": "absent", "downloading" or "ready", "bytes",
                                "downloaded_bytes", "waiting_passages", "why"}, or null: this NODE can't
POST /v1/documents?name=lease.docx      the file is the body
POST /v1/documents/read?name=lease.docx {"parts": [{"page", "heading", "text"}]}: what is in a file that goes
                                with one question. Nothing is kept, and any file that is text is taken
DELETE /v1/documents/{id}
GET /v1/documents/{id}/passages/{number}
POST /v1/documents/search       {"query", "limit"}: {"passages", the best first, "by_meaning"}
POST /v1/documents/meaning      {"site": "huggingface" or "modelscope"}: gets the model
DELETE /v1/documents/meaning    removes it, or ends its download
GET /v1/agent/servers           {"servers"}: the programs with tools, and the state of each: off, forbidden,
                                program or tools (wait for an approval), ready, broken ("why", "said")
PUT /v1/agent/servers/{name}    {"command", "args", "settings"}: adds or replaces it, not approved.
                                A setting with the value null keeps the one it has
DELETE /v1/agent/servers/{name}
POST /v1/agent/servers/{name}/check     starts an approved program and reads its tools
POST /v1/agent/servers/{name}/approve   {"digest"}: the program or the tools, as they were shown
PUT /v1/agent/servers/{name}/use        {"on": true, "tools": {"search": "ask"}}
```

Every call is written down before it runs: when, which run, who asked, which tool, and whether it was allowed. For a change, it is what the person answered. Of the arguments there is a SHA-256 digest only. A call that can't be written down isn't made. The record is kept for 90 days, in the [NODE's database](node-architecture.md#what-the-node-saves-9).

## For programs

A program needs an [application key](node-architecture.md#api) with the scopes `inference` and `agents`, and the Responses format has to be on. A key with `inference` only gets 403: the tools would show it the person's files.

The model has to be made for tools; `tool_calling` in `GET /v1/models` says so. Another one is refused with 400.

## In the Launcher

"Look in my files" above the chat (`page/chat-files.js`) sends `files: true` with the question, and the main process then asks at `/v1/responses` instead of `/v1/chat/completions`. It is off at each start of the Launcher, and hidden for a model that isn't made for tools.

- The page never names a folder. A new one comes from the operating system's own window (`main/node-agent.js`).
- `page/questions.js` shows a change that waits. It leaves the keyboard where it is, and a yes works only after a second. `text-changes.js` makes the lines, and writes out letters that a screen doesn't show. Somebody who is looking at another program gets a message from the operating system.
- `agent-view.js` turns the events into a chat answer. The page gets which tool was used and on what, and not what a file said.
- Settings, Privacy has the folders and the record.
- Settings, Programs with tools (`page/programs.js`) adds and approves [other programs](#programs-with-tools-mcp). `tool-programs.js` reads a pasted command or `mcpServers` block. Before a program runs for the first time, and again after a change, a window of the operating system shows its file and arguments (`main/node-programs.js`), so the page can't start one by itself. A command that doesn't fit in that window can't be allowed there.
- "Use my programs" above the chat sends their names with the question. The page gets which tool was used, and neither what was sent nor what came back.
- "Use my documents" above the chat (`page/documents.js`) sends `documents: true`. Files come from the operating system's own window (`main/node-documents.js`). The page gets the sources of an answer; the text of a passage only when the person opens it. When the answer has none of the numbers, all passages that the model got are listed, and it says so.
- Settings, Documents has "Find by meaning too": it gets the model from the site that the person chose in Settings, Models, and follows the download.
- "Calculate with code" above the chat (`page/chat-code.js`) sends `code: true`. The page gets the code, and shows it as text under "Show the code". It doesn't get what the code printed.
- "Ask my organisation's systems" above the chat (`page/chat-organisation.js`) sends `organisation: true`. It is there when something is connected for the person. The page gets which system was asked, and not what it answered.
- What was looked at isn't saved with the chat; the answer and its sources are.

## Still to come

More from the programs with tools: #829.
