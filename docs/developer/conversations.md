# Conversations

The Coordinator keeps people's conversations with models and agents (#643). A person goes on with one on any computer. The code is `src/core/conversations.py`, on migration 0040; the web chat is `chat.js`, `chat-list.js` and `conversations.js` in `deploy/docker/nettrades-ui/static/`. The Launcher has the same conversations for somebody who is signed in: `launcher/organisation-chats.js` asks, `launcher/page/organisation-chats.js` shows them (#620). Files that go with a question there: `launcher/question-files.js` and `launcher/page/chat-attachments.js`.

How long they are kept, and who may delete them, the administrator decides: [the rules](conversation-rules.md).

## A question in a conversation

```bash
curl "$COORDINATOR/api/v1/chat/completions" \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"messages": [{"role": "user", "content": "And in Spain?"}],
          "nettrades": {"conversation": {"id": "cnv_...", "parent": 4}}}'
```

- `messages` holds only what is new: the question, and before it a system message if there is one. The Coordinator puts the stored messages in front.
- `parent` is the message that the question follows; 0 or nothing begins at the beginning. With an empty `messages`, `parent` is a question that gets another answer.
- `files` are the names of what the last parts of the question hold.
- `POST /runs` takes the same, for the agents.

The answer has `"nettrades": {"conversation": {"id": ..., "question": 5, "answer": 6, "kept": true}}`. When it is streamed, the numbers come in the first event and `kept` comes before the end. `"kept": false` means that the answer could not be stored.

A request without `nettrades.conversation` isn't stored.

## A chat that searches the web

`POST /conversations` with `{"web": true}` begins one, where `GET /conversations/web` says that it is allowed. A question in it brings `"web": {}` beside `conversation`, and the answer has `searched`, the words that were sent, and `sources` with their addresses. It stays what it is: documents, files, projects, assistants, memory and agents are refused in it, and `"web"` is refused in every other chat ([Search the web](../user/web-search.md)).

## What is stored, and when

1. The question is stored, with a place for its answer. If that fails, no model is asked and the answer is 503.
2. The model gets exactly what is stored.
3. The answer is stored when it ends, also when the person stops it or the engine breaks: `complete`, `stopped` or `failed`.

Nothing is replaced. Each message names the one before it, so another answer, or a question in other words, is one more message with the same parent. The conversation remembers which one the person sees.

What the agents remember while they work (LangGraph's checkpoints) is removed when they are done, because the conversation has it.

## The API

```
GET    /conversations                       the last one first; limit=, before= for the next page
POST   /conversations                       {"title": "..."}
GET    /conversations/search?text=rent      the newest 20,000 messages are searched
GET    /conversations/download              all, a line of JSON for each
POST   /conversations/upload                one that was kept elsewhere; its messages say "uploaded"
DELETE /conversations?all=true              those that the person may delete
GET    /conversations/rules                 how long they are kept
GET    /conversations/{id}                  its last 100 messages; before= a message
PATCH  /conversations/{id}                  {"title": "..."} or {"show": 7}
DELETE /conversations/{id}
GET    /conversations/{id}/download
GET    /conversations/{id}/messages/{number}         with what is in its files
PUT    /conversations/{id}/messages/{number}/marks   {"rating": true}
```

## Who can do what

A conversation can be in a [project](projects.md). It then uses the project's instructions and documents, and stays the person's own: the other members don't see it.

- Only the person, signed in. An administrator's role, a service and an application key have no way in. For an audit, one person can be given [an access of its own](conversation-rules.md#reading-other-peoples-conversations), and each look is recorded.
- A conversation belongs to a workspace. Whoever leaves the workspace doesn't see its conversations any more.
- The database keeps people apart too: every query of a person runs with Row-Level Security for that person.

## Encryption

Titles and texts are encrypted with AES-256-GCM. Every conversation has a key of its own, which comes from the key of the [files](files.md#encryption) that only OpenBao opens. A text opens only in the place where it was stored. The words that messages are found by are keyed hashes, different for every person.

When OpenBao or the database can't be reached, the web chat says so and keeps new conversations in the browser.

## Deleting

A deleted conversation can't be opened from that moment. The job `conversations.clean` removes it, usually within a minute, unless a [rule or a hold](conversation-rules.md) keeps it longer. A record says who deleted how many, never what was in them. A backup that was made before still has them until it is deleted itself.

## Size

Both tables are in 32 partitions by person, so what a person does reads one of them. Measured with 5 million messages of 25,000 people, in a database in memory, without the time for decrypting:

| | Median | 99 % |
|---|---|---|
| The list | 2 ms | 4 ms |
| Open a conversation with 100 messages | 5 ms | 6 ms |
| Search in 200 messages of one person | 7 ms | 10 ms |
| Search in the newest 20,000 messages of one person | 174 ms | 181 ms |
| Store a question and its answer | 9 ms | 18 ms |
| Remove 40,000 deleted messages | 1.2 s | |
