# How much the models are used

**📈 Usage** in the admin console, and in the Launcher under **Organisation**, shows requests, failures, tokens and the average time: for each day, model, workspace and engine. Administrators, operators and auditors see it.

It also lists the last requests that failed, and finds one by its ID. A program gets that ID in the header `X-Request-Id` of the answer.

**It never shows who asked, or what.** How much a person uses is information about how people work. The questions and answers aren't in these records at all.

## How it stays quick

Each request has a record in `nettrades_inference_request`, one partition for each month. Adding up millions of them for every look would take too long, so:

- The job `usage.count` adds them up every five minutes, into one row for each day, workspace, model, engine and outcome (`nettrades_usage_day`).
- `GET /usage` reads those rows and counts only the last minutes itself. So the numbers are always up to date.
- They also hold how long an engine wrote when it had nothing else to do. The router works out its [usual speed](ai-router.md#what-is-measured) from that.
- The sums and the moment up to which they go (`nettrades_usage_counted`) change in one transaction. No request is counted twice or left out, also with several replicas or after a crash.

The job does an hour of records in each transaction. After a long stop it catches up in steps.

Measured on one computer with a million requests in the last hour (280 a second) and 438,000 daily sums (100 workspaces, 12 models, a year): the job adds up the million requests in 0.6 seconds. The page takes 0.3 seconds for 30 days and 0.6 seconds for a year; the list of failed requests, and one request by its ID, 2 to 4 milliseconds. The index for the job is 24 kB a month at the start and stays small, because it holds a range for each block of the table, not an entry for each request.

## What to know

| | |
|---|---|
| A day | is a day in UTC, everywhere |
| Failed | An engine failed, or nothing could answer. A person who presses Stop isn't a failure |
| Average time | of the requests that were answered |
| No model | Nothing could answer. The name that was asked for isn't kept in the sums, as anybody can ask for any name |
| How long | The records: `retention.requests_days`. The sums: `retention.usage_days` (three years) |

The code: `src/core/usage.py`, `src/core/routes/usage.py`, `launcher/usage-view.js`, migration `0036`. For alerts and graphs there are the router's metrics for Prometheus (`src/core/router_metrics.py`).
