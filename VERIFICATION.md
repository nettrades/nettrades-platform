# Verification: how to know that the platform works

Start with the automated checks. The steps after them show by hand what a script can't: that a person gets an answer, that other computers can join, and that everything comes back after a restart.

Run the commands on the Coordinator, in the folder of the repository (`cd ~/nettrades-platform`).

**The address of the API.** It listens on `localhost`, unless `HUB_BIND_IP` in `deploy/docker/.env` names another address of this computer. Then use that address instead of `localhost` for port 8000. The automated checks still ask `localhost`, and report the API as unreachable in that case.

## 1. The automated checks

```bash
./scripts/status.sh
./scripts/verify-deployment.sh
```

- `status.sh` prints one line for each part: containers, API, PostgreSQL, OpenBao, disk and backup. On a new installation only `backup` may fail, until the first one (`./scripts/backup.sh`).
- `verify-deployment.sh` runs every check. Its last lines must show `WARN: 0` and `FAIL: 0`. The number after `PASS` grows as checks are added, so it isn't part of the target.
- `./scripts/doctor.sh` runs the same checks and prints a fix under each failure.

## 2. The services run

```bash
cd deploy/docker
docker compose ps -a
cd ../..
```

Every service is `Up`, and `(healthy)` if it has a health check. One is different on purpose: `infra-migrate` updates the databases at every start and ends with `Exited (0)`.

If one isn't running, its log says why: `docker compose logs --tail=50 <service>`.

## 3. The API is ready

```bash
curl -s http://localhost:8000/health
curl -s http://localhost:8000/ready
```

| Address | Expected answer | It means |
|---|---|---|
| `/health` | `{"status":"ok","service":"langgraph"}` | The program runs |
| `/ready` | `"status":"ok"`, and `"ok"` for each database | It can serve requests |

## 4. A person can sign in and ask

1. Open `https://your-address/admin` in a browser, or <https://localhost/admin> on the Coordinator. Sign in with your NETTRADES account; for the first time, `./scripts/nettrades first-sign-in` shows it. The admin console opens.
2. Open `https://your-address/chat` and ask a question. The answer appears word by word. The first one after a start can take a minute, while the model loads.

At an IP address or `localhost` the browser warns about the certificate, because the Coordinator made it itself.

If no answer comes, look at the logs of `langgraph-server` and of the engine (`llama-cpp`).

## 5. An application gets an answer

On the Coordinator itself, the service key is enough to try it. These commands read the key from the file, so it appears neither on the screen nor in the list of running programs:

```bash
api() {
    local key
    key="$(sed -n 's/^LANGGRAPH_API_KEY=//p' deploy/docker/.env | tr -d "\"'")"
    printf 'header = "X-API-Key: %s"\n' "$key" |
        curl -s --config - -H "Content-Type: application/json" "$@"
}

api http://localhost:8000/v1/models

api http://localhost:8000/v1/chat/completions \
    -d '{"messages": [{"role": "user", "content": "What is 17 times 3?"}]}'
```

The first command lists the models, the second answers with `"choices"`. Applications use a key of their own ([Application keys](docs/developer/application-keys.md)) and the address `https://<your domain>/api/v1` ([Inference API](docs/developer/inference-api.md)).

## 6. Another computer joins

Install a [GPU worker](docs/developer/gpu-worker.md) or let a [NODE](docs/developer/node-architecture.md#joining-a-coordinator-and-the-gpu-worker-role-181) join, then:

```bash
api http://localhost:8000/nodes
```

The computer is in the list with `"is_healthy": true` after about 10 seconds. Switch it off: within 40 seconds it says `false`, and the Coordinator sends it no more work.

## 7. Everything comes back after a restart

Restart the computer. Within a few minutes, step 1 passes again and the web chat answers. Nobody has to start anything by hand.

## 8. A backup can be restored

```bash
./scripts/backup.sh
```

[Backup and restore](docs/developer/backup-and-restore.md) explains how to restore it, also on another computer. Try that once before you need it.

## 9. The Launcher starts

```bash
cd launcher
npm install
npm start
```

The window opens and shows this computer. `npm test` runs its tests.

## 10. From nothing

The hardest test is a new computer with Ubuntu 24.04. Install a Coordinator there as described in [Getting started, Path B](docs/developer/getting-started.md#path-b-the-coordinator-enterprise-server). The installation must end without an error, and steps 1 to 5 must pass.

CI does the same for pull requests that change the installation: the check **Fresh install on a new runner**.

## Checked by tests, not by hand

| What | Tests in `src/core/tests/` |
|---|---|
| Nobody sees another workspace's data | `test_tenancy.py`, `test_identity_access.py` |
| Nothing leaves in 100% Sovereign AI | `test_operational_mode.py`, `test_ai_router.py` |
| A chat that searches the web holds nothing of the organisation, and no other chat searches | `test_web_search.py` |
| A revoked or expired key stops working | `test_application_keys.py` |
| A backup restores completely | `test_backup_restore.py` |
