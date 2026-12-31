# Background jobs

The Coordinator does some work without a person waiting for it: it deletes old records, checks uploaded files, or prepares a training set. This is one mechanism, `src/core/jobs.py` on the tables of migration 0023. It replaces Odoo's `ir.cron` and `queue_job` (#273). There is no other service to install: the queue is in PostgreSQL.

## Adding a job

```python
import jobs

# A regular job.
@jobs.job("signins.prune", "Deletes old sign-in records", every=24 * 3600)
async def prune(work: jobs.Work) -> None:
    async with work.pool.connection() as conn:
        ...

# Work that a request starts.
@jobs.job("files.scan", "Checks an uploaded file")
async def scan(work: jobs.Work) -> None:
    file_id = work.payload["file_id"]
    ...

async with pool.connection() as conn:          # the request's transaction
    async with conn.cursor() as cur:
        ...                                    # its own change
        await jobs.enqueue(cur, "files.scan", {"file_id": file_id}, key=file_id)
```

Rules for a job:

- **It can be done twice with the same result.** After a crash another server starts the run again.
- **The payload holds IDs, not content.** It stays in the history for 30 days, or as long as [`retention.job_runs_days`](settings-and-retention.md) says.
- **`key` is the idempotency key.** The same job and key make one run, however often a request is repeated, as long as that run is in the history.
- **`wait_first=True`** for work that keeps the models busy: in a new installation the first run is after one interval, not at once.
- **`quiet=True`** for big work that nobody waits for: it starts outside the organisation's [working hours](settings-and-retention.md#working-hours), or after waiting a day.
- **Long work in small transactions.** `jobs.delete_in_portions()` does this for deleting.
- **`raise jobs.JobFailed("text")`** when administrators should read why. The text holds no secret. Of any other error, only the kind is kept.

## What it guarantees

| | |
|---|---|
| Work and change together | `enqueue()` writes in the caller's transaction: the work is done if and only if the change is saved |
| One server per run | Servers take runs with row locks that skip what another one has taken |
| A server stops | It gives its work back at once. If it crashes, another server takes over when its lease ends (60 seconds) |
| A regular job | Never overlaps itself. After a long stop it runs once, not once for each time that was missed |
| A failure | Up to three attempts by default, later each time. Then a notification to administrators, at most one an hour for a job |
| An upgrade | A server takes only jobs that its version knows, so old and new servers can run side by side |

## Scaling

Every replica of the Coordinator takes jobs, `NETTRADES_JOB_SLOTS` at a time (default 4). More replicas do more work. For heavy work, run some replicas with many slots and set `NETTRADES_JOB_SLOTS=0` on those that answer requests.

Measured on one computer with a million finished runs in the table: 997 runs a second with one replica and 3,714 with four, each done exactly once. Asking for work reads an index of only the runs that wait, so a long history doesn't slow it down.

Runs are not announced with `NOTIFY`: PostgreSQL then makes every commit in the database wait for one lock. A replica asks for work every second, and at once while there is more.

## For administrators

**Background jobs** in the administrator screen shows each job, its last run and when it is due. A regular job can be switched off, run now, or run more or less often. The same through the API: `GET /jobs`, `GET /jobs/{name}/runs`, `PUT /jobs/{name}`, `POST /jobs/{name}/run`. Every change is recorded with who made it.

Prometheus: `nettrades_job_runs_total` by job and result, and `nettrades_job_duration_seconds`.
