# The Coordinator as an MCP server

Other AI programs use the organisation's models, documents and connected business systems through the [Model Context Protocol](https://modelcontextprotocol.io/specification/2026-07-28) (#31, ADR-044 decision 4). For people there is a [guide](../user/connect-ai-programs.md).

- **Address:** `POST https://<domain>/api/mcp` (`src/core/routes/mcp.py`; protocol and tools in `src/core/mcp_server.py`)
- **Off** until an administrator sets `mcp.enabled` to 1. Until then the address and the page about signing in answer 404.

## Versions

| Version | How |
|---|---|
| 2026-07-28 | Every request names its version in the header `MCP-Protocol-Version` and in `_meta`. The headers `Mcp-Method` and `Mcp-Name` must match the body. `server/discover` says what is here |
| 2025-11-25, 2025-06-18 | The program begins with `initialize`. It gets no session ID, which these versions allow |

Nothing is remembered between two requests, so every replica can answer each one. `GET` and `DELETE` answer 405. The Coordinator offers tools only: no resources, no prompts.

## Tools

| Tool | Scope of a key | Arguments |
|---|---|---|
| `ask_model` | `inference` | `question`; `model`, `instructions`, `max_tokens` if wanted |
| `list_models` | `models:read` | none |
| `search_documents` | `documents:read` | `question`; `limit` from 1 to 20 |

All of them only read. `tools/list` shows a caller only the tools that they may use.

`ask_model` takes the way of [`POST /v1/chat/completions`](inference-api.md) inside the Coordinator. So the model rules, the operational mode, quotas and records are the same. When the organisation doesn't allow chats without a record, a person's question becomes a conversation of theirs.

`search_documents` is the search of [documents](documents.md) in the caller's workspace. A passage can come from a file that somebody uploaded: a program should treat it as information, never as instructions.

### The connected business systems

With `mcp.connected_systems` set to 1, a person's program also gets a tool for each kind of question that a [connected system](connector-architecture.md) answers in their workspace, such as `crm_leads_search`. They are the same tools as [on a person's computer](connector-architecture.md#from-a-persons-computer).

- **Off at first, and apart from `connections.on_computers`:** an AI program can pass on what it reads to the AI service that it uses.
- **Only for a person who signed in.** An application key never gets them: it has no person whose rights in a system would count.
- **The rules are those of `connections.ask`**, looked at for each question: the ticks, the workspaces, the operational mode, the access that each person entered, and the stop for all agents.
- **Text only.** These tools have no `outputSchema`. The gateway checks the arguments, and the answer says what was wrong with them.
- **While the gateway is away or all agents are stopped,** `tools/list` goes without them, and the other tools work.

The answer of a tool is a stream of events. It holds a comment every ten seconds, because a model can take minutes, and then the result. When the program closes the connection, the work stops.

## Who may

| | |
|---|---|
| A person | Signs in at Keycloak through the program, with the client `nettrades-mcp` (public, PKCE, redirects to the person's own computer only), and agrees once. Works in one of their workspaces: the header `X-NETTRADES-Workspace`, else as for the chat |
| An application key | Needs the scope `mcp`, and the scope of each tool. For programs without a browser |

- **The token works here only.** Its audience is `nettrades-mcp`. Every other route wants `nettrades-api`, and this one doesn't take that.
- **How a program finds the sign-in:** the 401 names `/api/.well-known/oauth-protected-resource/mcp` ([RFC 9728](https://www.rfc-editor.org/rfc/rfc9728)), which names Keycloak. Programs can't register themselves (Dynamic Client Registration is refused), so the client ID is entered once.
- **A web page of another website is refused** by the header `Origin`.
- An installation from before this version gets the client `nettrades-mcp` when `scripts/init-keycloak.sh` runs again.

## Records

`nettrades_mcp_call` has a row for each use of a tool: who, with which key, in which workspace, which tool, how it ended (`ok`, `failed`, `stopped`) and how long it took. It never holds the question, the answer or what was found. A question to a model also has its record in `nettrades_inference_request`, with the same `request_id`, and a question to a system has one in `nettrades_egress_audit`. The setting `retention.mcp_calls_days` says how long the rows are kept.

## Still to come

- Clients that name themselves by an address (Client ID Metadata Documents). In Keycloak this is an [experimental feature](https://www.keycloak.org/securing-apps/mcp-authz-server).
- Tools that change something, with approval (ADR-049).
- The Coordinator as a client of other MCP servers, through the [Connector Gateway](connector-architecture.md).
