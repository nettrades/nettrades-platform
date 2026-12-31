# Connect your AI programs (MCP)

An AI program on your computer, such as a code editor with an assistant or an automation tool, can use the AI of your organisation through the Model Context Protocol (MCP). It then has these tools:

| Tool | What it does |
|---|---|
| Ask a model | Asks one of your organisation's own models a question |
| List the models | Says which models there are |
| Search the documents | Finds passages in the documents of your workspace, with the name and the page |
| Ask your business systems | One tool for each kind of question, such as customers or orders. Only when you sign in, and when your administrator allows it |

The tools only read. A program can't change or delete anything, and it finds only what you can find.

**Think before you connect a program.** What it reads here, it can pass on to the AI service that it uses. Connect only programs that your organisation allows.

## Before you start

An administrator turns this on in the admin console under **Settings**, **Other AI programs (MCP)**. Until then, programs get the answer that there is nothing here. Whether these programs may also ask the connected business systems is a setting of its own, below it.

## Connect a program

The address is the one where you open NETTRADES, with `/api/mcp` at the end, for example `https://ai.example.org/api/mcp`. There are two ways to say who you are.

**You sign in.** For programs that offer it:

1. Enter the address. If the program asks for a client ID, enter `nettrades-mcp`. There is no client secret.
2. Your browser opens. Sign in as usual, and agree that the program may use NETTRADES.

This works for programs on your own computer. The program can do nothing else with this sign-in: it doesn't open the administration or your chats.

**A key.** For programs without a browser, such as an automation tool on a server:

1. [Make an API key](api-keys.md) and tick **Connect an AI program (MCP)**.
2. Enter the key where the program asks for a token (bearer token), or as the header `Authorization: Bearer <your key>`.

A program that is set up with a file often takes this form:

```json
{
  "servers": {
    "nettrades": {
      "type": "http",
      "url": "https://ai.example.org/api/mcp",
      "headers": { "Authorization": "Bearer ntk_c_..." }
    }
  }
}
```

## Where your questions are

When your organisation keeps a record of chats, each question that a program asks a model with your sign-in is also a conversation in your web chat. You can read and delete it there like the others.

## Stop it

Revoke the key, or remove the connection in the program. An administrator can turn off MCP for everybody at any time.

## When it doesn't work

| What you see | What to do |
|---|---|
| Not found (404) | MCP is turned off. Ask an administrator |
| Not signed in (401) | Sign in again, or check that the key hasn't ended |
| Forbidden (403) | The key was made without **Connect an AI program (MCP)**. Make a new one |
| The program can't register itself | Enter the client ID `nettrades-mcp` in the program's settings |
| The tools for the business systems are missing | Your administrator hasn't allowed them, none is connected for your workspace, or the program uses a key instead of your sign-in |
| "You haven't connected your own access" | That system answers each person with their own rights. Enter your access on the page with your API keys |
| The search finds nothing | It searches the documents of one workspace: yours, or the one of the key |
