# The assistant's tools on a NODE

A model on a NODE can look things up on the computer and answer from what it found (#645, [ADR-050](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md#adr-050)). The loop runs in the NODE's daemon (`nettrades-node/internal/agent`), so the same rules hold for the Launcher and for every program. Nothing leaves the computer.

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
- A request for another `server_label` is refused, as is `"require_approval": "always"`.

## The tools

| Tool | What it does | Its limit |
|---|---|---|
| `list_files` | what is in a folder | 200 names |
| `read_file` | a text file, in parts | 12,000 characters in one part, files up to 8 MB |
| `search_files` | names and lines that have a text | 40 places, 20,000 files, 10 seconds, files up to 2 MB |

When there is more, the answer says so. Only text can be read, not PDF or Word files.

They only read. A tool that changes something needs the person's answer for each call (ADR-050, decision 3), and comes with that.

## What they can reach

- **Only the chosen folders**, up to 20. A whole disk, the person's whole home folder and the NODE's own data can't be chosen.
- **No links**, also not to a place inside the folder.
- **No names that begin with a dot.** Programs keep settings and keys there.
- The model knows a folder by its name, not where it is on the computer. For a file that isn't there, is a link or is left out, it always gets the same answer.
- **Not for a NODE that runs for the whole computer** (as root, or as the Windows service), because that isn't the account of one person.
- **In an organisation**, only when its Coordinator says `agent_tools: true` in the policy for its NODEs. Without that, or before it has answered, the tools are off.

What stands in a file is given to the model as information. A file can still influence what the model writes, so the tools can't change or send anything.

## Limits of one run

| Limit | At most | Smaller with | `incomplete_details.reason` |
|---|---|---|---|
| Calls of tools | 25 | `max_tool_calls` | `max_tool_calls` |
| Tokens that the model writes | 32,000 | `max_output_tokens` | `max_output_tokens` |
| Time | 10 minutes | | `max_time` |
| What the model can hold | its context | | `max_context` |

A run that reaches one has the status `incomplete`, and what it had found so far. It stops at once when the caller closes the connection. When the tools are turned off, the next call isn't made.

## Settings and record

These routes need the Launcher's token:

```
GET /v1/agent         {"available", "why", "folders", "tools", "limits"}
PUT /v1/agent         {"folders": ["/home/me/reports"]}: these and no others; [] turns the tools off
GET /v1/agent/calls   the last 500 calls, the newest first
```

Every call is written down before it runs: when, which run, who asked, which tool, and whether it was allowed. Of the arguments there is a SHA-256 digest only. A call that can't be written down isn't made. The record is kept for 90 days, in the [NODE's database](node-architecture.md#what-the-node-saves-9).

## For programs

A program needs an [application key](node-architecture.md#api) with the scopes `inference` and `agents`, and the Responses format has to be on. A key with `inference` only gets 403: the tools would show it the person's files.

The model has to be made for tools; `tool_calling` in `GET /v1/models` says so. Another one is refused with 400.

## In the Launcher

"Look in my files" above the chat (`page/chat-files.js`) sends `files: true` with the question, and the main process then asks at `/v1/responses` instead of `/v1/chat/completions`. It is off at each start of the Launcher, and hidden for a model that isn't made for tools.

- The page never names a folder. A new one comes from the operating system's own window (`main/node-agent.js`).
- `agent-view.js` turns the events into a chat answer. The page gets which tool was used and on what, and not what a file said.
- Settings, Privacy has the folders and the record.
- What was looked at isn't saved with the chat; the answer itself is.

## Still to come

The switch on the Coordinator, approvals and tools that change something (#645), MCP servers on the computer (#646), a knowledge base that reads PDF and Word files (#647), and code in a sandbox (#648).
