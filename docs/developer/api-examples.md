# API Examples

Requests to a Coordinator that you can copy. The [API reference](api-reference.md) has every route.

Two things first:

```bash
COORDINATOR=https://your-domain        # or http://localhost:8000 on the server itself, without /api
NETTRADES_KEY=ntk_...                  # an application key
```

An administrator makes the key under **API keys** ([Application keys](application-keys.md)). Give it only the scope it needs: `inference` for the models, `agents` for the agents.

## Ask a model

The format is OpenAI's, so its libraries work too ([Inference API](inference-api.md)):

```bash
curl "$COORDINATOR/api/v1/models" -H "Authorization: Bearer $NETTRADES_KEY"

curl "$COORDINATOR/api/v1/chat/completions" \
  -H "Authorization: Bearer $NETTRADES_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model": "auto", "messages": [{"role": "user", "content": "Hello"}]}'
```

With Python:

```python
from openai import OpenAI

client = OpenAI(base_url="https://your-domain/api/v1", api_key="ntk_...")
answer = client.chat.completions.create(
    model="auto", messages=[{"role": "user", "content": "Hello"}]
)
print(answer.choices[0].message.content)
```

## Ask the agents

`POST /invoke` sorts the message by topic and hands it to the [agent](building-agents.md) of that topic:

```bash
curl "$COORDINATOR/api/invoke" \
  -H "Authorization: Bearer $NETTRADES_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "input": {
      "messages": [{"role": "user", "content": "Which leads should I call first?"}]
    },
    "config": {"configurable": {"thread_id": "report-2026-12-26"}}
  }'
```

- The answer is the last entry of `messages`. `intent` is the topic.
- The same `thread_id` continues the conversation. Without one, each request is a new one.
- With `"image_base64": "data:image/png;base64,..."` in `input`, the agent for pictures answers.

## When it doesn't work

| Status | What it means |
|---|---|
| 401 | The key is missing, wrong, expired or revoked |
| 403 | The key lacks the scope, or the address is only for administrators |
| 422 | Something is missing or not allowed. `detail` says what |
| 429 | The key's quota is used up. `Retry-After` says when to try again |
| 503 | Nothing can answer right now. `Retry-After` says when to try again |
