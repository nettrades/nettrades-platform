# What leaves the organisation

Whatever the Coordinator sends to a place outside the organisation's own computers goes through one component, which knows the [operational mode](node-coordinator-split.md) and writes a record first (#623, ADR-045). The code is `src/core/egress.py`, on migration 0053.

## On the screen

**Operational mode** shows below the mode what has left: a sentence, then each target with what it was for, which data class, how often and how much. *Save every day as a file (CSV)* has every day and target. For administrators and auditors:

```
GET /egress?days=30          the targets of the last days, those outside first
GET /egress/export?days=30   each day, as a CSV file
```

Neither says who asked. The records (`nettrades_egress_audit`) do, and neither they nor the sums say what was in a request.

## The rule

1. **First the record, then the request.** The row is stored before anything is sent, and says afterwards how it went. If it can't be stored, nothing is sent. A row that stays `unfinished` belongs to a request during which the service stopped.
2. **The mode is asked again.** A request to the outside is refused unless the mode is 🟢 Cloud, also when the code that wants to send it hasn't asked.
3. **It has a reason.** A request that doesn't say what it is for is refused.
4. **No redirects.** A request goes where it was allowed to go, and nowhere else.

| Where to | Recorded | Allowed |
|---|---|---|
| This computer, private addresses, services of the installation, NODEs and registered engines | No: these are the organisation's own computing | In every mode |
| A business system or mail server that an administrator says is the organisation's | Yes, as `own` | In every mode |
| The service that [searches the web](../user/web-search.md) | Yes, as `outside`, wherever it runs | In every mode, when the setting `web.search` allows it |
| Everything else | Yes, as `outside` | Only in 🟢 Cloud |

**Searching the web** has a setting of its own, because what may leave there is of another kind: words that a person typed into a chat that holds nothing of the organisation (#283, `src/core/web_search.py`). No model writes these words, so neither a page nor a document can put something into them.

## In code

Every HTTP client of `src/core` is an `egress.Client`. It is an `httpx.AsyncClient`, so it is used in the same way:

```python
async with egress.Client(timeout=30) as client:
    with egress.because("inference", data_class="shareable", by=key_id):
        answer = await client.post(url, json=body)
```

What goes out through another program, such as a question to the connector gateway or a mail, stands inside `async with egress.leaving(pool, host, port, protocol, reason):`.

`test_egress.py` fails when code in `src/core` makes a client of its own.

## Containers

A container that needs nothing from the internet stands only on Compose networks with `internal: true`, which have no way out, whatever the program in it tries: PostgreSQL, Valkey, OpenBao, the exporters, the migrations, the document reader and the engine for vectors. OpenBao, the reader and the engine for vectors each have a network of their own, with only the services that need them. `test_compose_hardening.py` has the list of all others with the reason of each, and fails for a new service that isn't on it.

Docker publishes no port of a container that is on such networks only. So the engines and the monitoring, which have a port on `127.0.0.1` of the server, still have a way out.

## What isn't in the record yet

- Downloads of models, updates and backups. Programs on the server make them, not the Coordinator.
- What other containers send: the certificates of Traefik, the organisation's sign-in service that Keycloak asks, the signatures of the virus scanner, alerts that Alertmanager sends by itself.
- What a NODE sends when somebody uses it alone.

## How it stays fast

The job `egress.count` adds the records up every five minutes, by day, target, purpose and data class (`nettrades_egress_day`). The screen reads the sums and the records since then, in one statement. Records are kept for `retention.egress_days`, and the sums as well.

Measured on one computer: a record takes about 1 ms for each request to the outside, and none for the organisation's own computers. The job adds up a million requests in 0.7 seconds. With 438,000 sums (100 targets, 12 purposes, a year) the page takes 0.1 seconds for 30 days and 1 second for a year, and the export of the year 4 seconds.
