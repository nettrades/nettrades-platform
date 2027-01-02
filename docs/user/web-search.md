# Search the web

NETTRADES can answer from the web and show the pages that it found. This happens only in a chat that you begin for it, and only after an administrator has allowed it.

## Ask

1. In the web chat, press **🌐 Web** beside the text box. An empty chat becomes a web chat. Beside a chat with messages, a new one begins.
2. Ask your question.
3. The answer says which words were searched for. Press a number such as **[1]** to see what was found, and the address to open the page.

**Your question leaves the organisation.** It goes to the search service that your administrator connected. Leave out names of customers, figures and anything else that is confidential. A question with an e-mail address, a key, a password, a date of birth, or a telephone, card, account or other long number isn't sent, and the chat tells you what it found. It can't recognise everything that is confidential.

**Check what matters.** Pages can be wrong or out of date, and a model can misread them.

## What isn't in a web chat

Documents, files, projects, assistants, memory and agents. So nothing of them can get out through a search, whatever a page says. Ask about those in another chat. A chat stays what it was when it began.

NETTRADES doesn't open the pages. It reads the lines that the search service wrote about them. Of a long question it searches for the last sentence that asks something.

## For administrators

1. Under **Settings**, **The web**, allow chats that search the web. It is off at first.
2. Under **Connections**, connect a search service, test it, and choose the workspaces that may use it.

| Service | What it is |
|---|---|
| SearXNG | A search service that you run yourselves. It asks the public search engines, so they see your server and not the person. Allow the format `json` in its settings (`search.formats`), and read the terms of the engines that you switch on in it |
| Brave Search API | A provider, with a key and a contract. Read in the contract how long it keeps the questions |

- It works in every [operational mode](getting-started.md#switching-the-operational-mode), also in 100% Sovereign AI, because these chats hold nothing of your organisation. What people type does leave. If nothing at all may leave, keep it off.
- Results for adults are filtered out at the strictest level, because children may use NETTRADES too. The search service does the filtering. **With SearXNG, a search engine that has no such filter ignores it**, so switch on only engines that have one. No filter finds everything: where children use NETTRADES, stay with them or keep the web search off for their workspace.
- To end it at once, set it back to No. To end it for one workspace, change the connection.
- **Operational mode** lists how often the service was asked. The record says who asked and when, and never the words. The chats themselves are kept as [your rules for conversations](../developer/conversation-rules.md) say.
- If several services are connected for a workspace, only one is asked: the first by name that answered its last test.
