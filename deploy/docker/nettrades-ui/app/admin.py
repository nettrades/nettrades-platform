# =============================================================================
# FILE: deploy/docker/nettrades-ui/app/admin.py
# =============================================================================
# PURPOSE:
#   Admin console router. Serves the multi-tab admin UI (Operational mode,
#   AI models, Backup, Containers, LangGraph Studio, Voice, Nodes, Cluster,
#   Routing) and the JSON API behind it.
#
# AUTH:
#   Signing in is in signin.py. Administrators may do everything here;
#   operators and auditors see the pages that the Coordinator answers, and the
#   Coordinator refuses what their role doesn't allow. Anybody else gets 403,
#   and who isn't signed in 401, which main.py turns into the way to the
#   sign-in.
#
# VOICE:
#   The admin can configure the ASR service URL and model, test the connection,
#   and see which model is loaded. The chat UI uses the same service through
#   /ui/voice/transcribe in main.py.
# =============================================================================
import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

logger = logging.getLogger(__name__)

from . import coordinator
from .admin_validation import (
    resolve_backup_path,
    validate_action,
    validate_cron,
    validate_repository,
    validate_service,
    write_env_atomic,
)
from .headers import web_origin
from .signin import ADMIN_ROLES, CONSOLE_ROLES, PEOPLE_ROLES

router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(
    directory=Path(__file__).resolve().parent.parent / "templates"
)

ADMIN_WEB_ENABLED = os.getenv("ADMIN_WEB_ENABLED", "true").lower() == "true"
ENV_FILE = os.getenv("NETTRADES_ENV_FILE", "/app/deploy/docker/.env")
PROJECT_ROOT = os.getenv("PROJECT_ROOT", "/app")
COMPOSE_FILE = os.getenv(
    "NETTRADES_COMPOSE_FILE", "/app/deploy/docker/docker-compose.yaml"
)

ASR_SERVICE_URL = os.getenv("ASR_SERVICE_URL", "http://asr:9000")
LANGGRAPH_STUDIO_URL = os.getenv("LANGGRAPH_STUDIO_URL", "")
LANGGRAPH_URL = os.getenv("LANGGRAPH_URL", "http://langgraph-server:8000")
LANGGRAPH_API_KEY = os.getenv("LANGGRAPH_API_KEY", "")


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def _log_failure(what: str) -> str:
    """Log the exception being handled, with its traceback, and return a
    message that is safe to send to the browser. Exception text can carry
    internal host names, paths and credentials in URLs, so it stays in the
    server log."""
    logger.exception("%s failed", what)
    return f"{what} failed (details in the nettrades-ui log)"


def _signed_in(request: Request, roles: frozenset) -> dict:
    if not ADMIN_WEB_ENABLED:
        raise HTTPException(status_code=404)
    user = request.session.get("user")
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )
    if not roles & set(user["roles"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required",
        )
    return user


def require_admin(request: Request) -> dict:
    """For what this app does itself, such as a backup: an administrator.
    Nobody signed in is a 401, which main.py turns into the way to the sign-in
    for a browser; another role is a 403."""
    return _signed_in(request, ADMIN_ROLES)


def require_console(request: Request) -> dict:
    """For what the Coordinator answers: also an operator and an auditor. The
    Coordinator decides what each of them may see and do."""
    return _signed_in(request, CONSOLE_ROLES)


def _as_the_person(request: Request) -> dict:
    """The headers of a request to the Coordinator: the person's own access
    token. So the Coordinator applies their role and records their name."""
    return {"Authorization": f"Bearer {getattr(request.state, 'token', '')}"}


# -----------------------------------------------------------------------------
# Admin index
# -----------------------------------------------------------------------------
@router.get("", response_class=HTMLResponse)
async def admin_index(request: Request, user=Depends(require_console)):
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "user_name": user["name"],
            "is_admin": user["is_admin"],
            "sees_people": bool(PEOPLE_ROLES & set(user["roles"])),
            "asr_service_url": ASR_SERVICE_URL,
            "studio_url": (
                LANGGRAPH_STUDIO_URL if web_origin(LANGGRAPH_STUDIO_URL) else ""
            ),
        },
    )


# -----------------------------------------------------------------------------
# Operational mode (#428, ADR-045 decision 8)
# -----------------------------------------------------------------------------
# The three buttons on the page (static/mode-switch.js, the Launcher's panel).
# The Coordinator stores and enforces the mode. This app calls it as the
# person who pressed the button, so the change record names them. Mode names here are the ones the Coordinator stores.
class ModeChange(BaseModel):
    mode: Literal["sovereign", "hybrid", "cloud"]
    previous_mode: Literal["sovereign", "hybrid", "cloud"]


def _refused(code: int) -> HTTPException:
    """What the Coordinator said about this person: the page shows it."""
    if code == 401:
        return HTTPException(status_code=401, detail="Please sign in again")
    return HTTPException(status_code=403, detail="Your role does not allow this")


async def _operational_mode(
    method: str, request: Request, body: Optional[dict] = None
) -> dict:
    """The Coordinator's answer, or an error whose text the page can show."""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.request(
                method,
                f"{LANGGRAPH_URL}/operational-mode",
                headers=_as_the_person(request),
                json=body,
            )
        answer = r.json()
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_log_failure("Asking the Coordinator for the operational mode"),
        ) from None
    if r.status_code == 200:
        return answer
    problem = answer.get("detail") if isinstance(answer, dict) else None
    now = problem.get("name") if isinstance(problem, dict) else None
    if r.status_code == 409 and now:
        text = f"Someone changed the mode in the meantime. It is now {now}."
    elif r.status_code == 503 and now:
        text = f"The Coordinator could not save it. The mode is still {now}."
    else:
        logger.error("Operational mode: the Coordinator answered %s", r.status_code)
        text = f"The Coordinator answered HTTP {r.status_code}."
    if r.status_code in (401, 403):
        raise _refused(r.status_code)
    code = r.status_code if r.status_code in (409, 503) else 502
    raise HTTPException(status_code=code, detail=text)


@router.get("/api/operational-mode")
async def get_operational_mode(request: Request, user=Depends(require_console)):
    return await _operational_mode("GET", request)


@router.put("/api/operational-mode")
async def put_operational_mode(
    change: ModeChange, request: Request, user=Depends(require_console)
):
    answer = await _operational_mode("PUT", request, change.model_dump())
    logger.warning(
        "Operational mode changed from %s to %s by %r",
        change.previous_mode,
        change.mode,
        user["name"],
    )
    return answer


# -----------------------------------------------------------------------------
# Other settings of the Coordinator (#445)
# -----------------------------------------------------------------------------
# A panel that the Launcher has too (static/model-rule.js) asks the Coordinator
# itself. This app passes on the requests of this list, and nothing else, with
# the person's own access token. The answer goes back as it is,
# also when the Coordinator refuses: its messages are for administrators.
# launcher/coordinator-api.js has the same list.
_SCOPE = r"(organisation|wsp_[0-9A-Z]{26})"
_FIELD = r"fld_[0-9A-Z]{26}"
_PERSON = r"prn_[0-9A-Z]{26}"
_WORKSPACE = r"wsp_[0-9A-Z]{26}"
_INVITATION = r"inv_[0-9A-Z]{26}"
PASSED_ON = [
    ("GET", r"recovery-kit"),
    ("GET", r"audit"),
    ("GET", r"first-page"),
    ("PUT", r"first-page"),
    ("GET", r"settings"),
    ("PUT", r"settings/[a-z][a-z0-9_.]{2,99}"),
    ("GET", r"identity/people"),
    ("GET", rf"identity/people/{_PERSON}/erasure"),
    ("PUT", rf"identity/people/{_PERSON}/roles"),
    ("POST", rf"identity/people/{_PERSON}/(disable|enable|password|erasure)"),
    ("GET", r"identity/invitations"),
    ("POST", r"identity/invitations"),
    ("POST", rf"identity/invitations/{_INVITATION}/password"),
    ("DELETE", rf"identity/invitations/{_INVITATION}"),
    ("GET", r"workspaces"),
    ("POST", r"workspaces"),
    ("PUT", rf"workspaces/{_WORKSPACE}"),
    ("POST", rf"workspaces/{_WORKSPACE}/(archive|restore)"),
    ("GET", rf"workspaces/{_WORKSPACE}/(members|candidates)"),
    ("PUT", rf"workspaces/{_WORKSPACE}/members/{_PERSON}"),
    ("DELETE", rf"workspaces/{_WORKSPACE}/members/{_PERSON}"),
    ("GET", r"identity/service-accounts"),
    ("POST", r"identity/service-accounts"),
    ("POST", rf"identity/service-accounts/{_PERSON}/disable"),
    ("GET", r"application-keys"),
    ("POST", r"application-keys"),
    ("POST", r"application-keys/key_[0-9A-Z]{26}/revoke"),
    ("GET", r"governance/fairness"),
    ("GET", r"governance/fairness/results"),
    ("POST", r"governance/fairness/results"),
    ("GET", r"governance/fairness/results/[0-9]{1,18}"),
    ("PUT", r"governance/fairness/results/[0-9]{1,18}/decision"),
    ("GET", r"governance/fairness/sets/(built_in[.][a-z]{1,40}|fst_[0-9A-Z]{26})"),
    ("POST", r"governance/fairness/sets"),
    ("PUT", r"governance/fairness/sets/fst_[0-9A-Z]{26}"),
    ("DELETE", r"governance/fairness/sets/fst_[0-9A-Z]{26}"),
    ("GET", r"mail"),
    ("PUT", r"mail/(server|sender)"),
    ("DELETE", r"mail/server"),
    ("POST", r"mail/test"),
    ("GET", r"connections"),
    ("POST", r"connections"),
    ("PUT", r"connections/[a-z0-9][a-z0-9-]{0,62}"),
    ("DELETE", r"connections/[a-z0-9][a-z0-9-]{0,62}"),
    ("PUT", r"connections/[a-z0-9][a-z0-9-]{0,62}/access"),
    ("POST", r"connections/[a-z0-9][a-z0-9-]{0,62}/test"),
    ("GET", r"conversation-access"),
    ("POST", r"conversation-access"),
    ("DELETE", r"conversation-access/acs_[0-9A-Z]{26}"),
    ("GET", r"conversation-rules"),
    ("PUT", r"conversation-rules"),
    ("POST", r"conversation-rules/preview"),
    ("POST", r"conversation-rules/holds"),
    ("POST", r"conversation-rules/holds/hld_[0-9A-Z]{26}/(end|go-on)"),
    ("GET", r"node-policy"),
    ("PUT", r"node-policy"),
    ("GET", r"updates"),
    ("PUT", r"updates/settings"),
    ("PUT", r"updates/approval"),
    ("DELETE", r"updates/approval"),
    ("POST", r"updates/requests"),
    ("GET", r"usage"),
    ("GET", r"usage/requests"),
    ("GET", r"ratings/models"),
    ("GET", r"review-fields/overview"),
    ("POST", r"review-fields"),
    ("PUT", rf"review-fields/{_FIELD}"),
    ("DELETE", rf"review-fields/{_FIELD}"),
    ("GET", rf"review-fields/{_FIELD}/reviewers"),
    ("PUT", rf"review-fields/{_FIELD}/reviewers/{_PERSON}"),
    ("DELETE", rf"review-fields/{_FIELD}/reviewers/{_PERSON}"),
    ("GET", r"jobs"),
    ("PUT", r"jobs/[a-z][a-z0-9_.]{2,63}"),
    ("POST", r"jobs/[a-z][a-z0-9_.]{2,63}/run"),
    ("GET", r"model-rules"),
    ("GET", r"model-rules/changes"),
    ("PUT", rf"model-rules/{_SCOPE}"),
    ("DELETE", rf"model-rules/{_SCOPE}"),
    ("GET", r"router-policy"),
    ("PUT", r"router-policy"),
    ("GET", r"inference/engines"),
    ("POST", r"inference/route-preview"),
]
# Only on the web page (static/node-tokens.js). The Launcher makes these tokens
# itself, so that they stay out of its page.
NODE_TOKENS = [
    ("GET", r"nodes/enrolment-tokens"),
    ("POST", r"nodes/enrolment-tokens"),
    ("POST", r"nodes/enrolment-tokens/[0-9]{1,18}/revoke"),
]
# Whether the record of changes is as it was written (static/audit-check.js).
AUDIT = [("GET", r"audit/check"), ("POST", r"audit/(check|explain)")]


@router.get("/api/audit/export")
async def hand_over_the_record(request: Request, user=Depends(require_console)):
    """The record of a period as a file. Passed on as it is written, however
    long it is."""
    only = [("GET", r"audit/export")]
    return await coordinator.pass_on(request, "audit/export", only, max_body=0)


@router.api_route(
    "/api/coordinator/{path:path}", methods=sorted({m for m, _ in PASSED_ON})
)
async def ask_the_coordinator(
    path: str, request: Request, user=Depends(require_console)
):
    known = PASSED_ON + NODE_TOKENS + AUDIT
    if not any(m == request.method and re.fullmatch(p, path) for m, p in known):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.request(
                request.method,
                f"{LANGGRAPH_URL}/{path}",
                params=request.query_params,
                headers={
                    **_as_the_person(request),
                    "Content-Type": "application/json",
                },
                content=await request.body(),
            )
        answer = r.json() if r.content else {}
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_log_failure("Asking the Coordinator"),
        ) from None
    if r.status_code in (401, 403):
        raise _refused(r.status_code)
    if request.method != "GET" and r.is_success and not path.startswith("inference/"):
        logger.warning("%s %s by %r", request.method, path, user["name"])
    # "Done, nothing to say" (204) has no content, but the page reads JSON.
    code = 200 if r.status_code == 204 else r.status_code
    return JSONResponse(answer, status_code=code)


# -----------------------------------------------------------------------------
# Container Management
# -----------------------------------------------------------------------------
@router.get("/api/containers")
async def list_containers(user=Depends(require_admin)):
    """Run `docker ps` and return the parsed list."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "ps",
            "-a",
            "--format",
            "{{json .}}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate()
        if proc.returncode != 0:
            return {"containers": [], "error": err.decode("utf-8", "replace")}
        lines = [ln for ln in out.decode("utf-8", "replace").splitlines() if ln.strip()]
        containers = []
        for ln in lines:
            try:
                c = json.loads(ln)
            except json.JSONDecodeError:
                continue

            # Docker names look like /docker-nettrades-ui-1
            name = c.get("Names", "").lstrip("/")
            # Extract service name (remove project prefix and replica suffix)
            parts = name.split("-")
            service = parts[-2] if len(parts) > 2 and parts[-1].isdigit() else name

            containers.append(
                {
                    "name": name,
                    "service": service,
                    "state": c.get("State") or "?",
                    "status": c.get("Status") or "",
                    "health": c.get("Health") or "",
                }
            )
        return {"containers": containers, "error": None}
    except Exception:
        return {"containers": [], "error": _log_failure("Listing containers")}


@router.post("/api/containers/{action}/{service}")
async def container_action(action: str, service: str, user=Depends(require_admin)):
    """Start, stop, or restart a specific container."""
    try:
        validate_action(action)
        validate_service(service)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        # 1. Find the actual container name using the compose service label.
        #    Argument list, no shell: `service` cannot break out of the command.
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "ps",
            "-a",
            "--filter",
            f"label=com.docker.compose.service={service}",
            "--format",
            "{{.Names}}",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate()
        container_name = (
            out.decode("utf-8", "replace").strip().splitlines()[0]
            if out.strip()
            else ""
        )

        if not container_name:
            return {
                "success": False,
                "error": f"Container for service '{service}' not found.",
            }

        # 2. Perform the action on that container.
        proc = await asyncio.create_subprocess_exec(
            "docker",
            action,
            container_name,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate()

        if proc.returncode != 0:
            return {"success": False, "error": err.decode("utf-8", "replace")}

        return {"success": True, "output": out.decode("utf-8", "replace")}

    except Exception:
        return {"success": False, "error": _log_failure(f"docker {action} {service}")}


# -----------------------------------------------------------------------------
# Nodes / Cluster / Routing Proxy (to LangGraph)
# -----------------------------------------------------------------------------
@router.get("/api/nodes")
async def get_nodes(user=Depends(require_console)):
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(
                f"{LANGGRAPH_URL}/nodes", headers={"X-API-Key": LANGGRAPH_API_KEY}
            )
            if r.status_code == 200:
                return r.json()
            return {"nodes": [], "error": f"LangGraph HTTP {r.status_code}"}
    except Exception:
        return {"nodes": [], "error": _log_failure("Fetching nodes from LangGraph")}


async def _rpc_clusters(method: str, request: Request, path: str = "") -> dict:
    """The Coordinator's answer about its RPC clusters (#480), or
    {"error": ...} with its own reason, which is for administrators."""
    try:
        # A start waits for the scheduler's current look at the engine, and
        # that one waits for an engine that hangs.
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.request(
                method,
                f"{LANGGRAPH_URL}/rpc-clusters{path}",
                headers=_as_the_person(request),
            )
        answer = r.json()
    except Exception:
        return {"error": _log_failure("Asking the Coordinator about its cluster")}
    if r.is_success:
        return answer
    problem = answer.get("detail") if isinstance(answer, dict) else None
    why = problem.get("error") if isinstance(problem, dict) else None
    return {"error": why or f"The Coordinator answered HTTP {r.status_code}."}


@router.get("/api/cluster")
async def get_cluster(request: Request, user=Depends(require_console)):
    """The cluster that the console shows: the one that is started, otherwise
    the first one, and null while there is none."""
    answer = await _rpc_clusters("GET", request)
    if "error" in answer:
        return answer
    clusters = answer["clusters"]
    started = [c for c in clusters if c["running"]]
    return {"cluster": next(iter(started + clusters), None)}


@router.post("/api/cluster/{cluster_id}/{action}")
async def switch_cluster(
    cluster_id: int,
    action: Literal["start", "stop"],
    request: Request,
    user=Depends(require_console),
):
    """Start a cluster, start it again with every computer that is online
    now, or stop it."""
    answer = await _rpc_clusters("POST", request, f"/{cluster_id}/{action}")
    if "error" not in answer:
        logger.warning("RPC cluster %s: %s by %r", cluster_id, action, user["name"])
    return answer


@router.get("/api/routing")
async def get_routing(user=Depends(require_console)):
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(
                f"{LANGGRAPH_URL}/routing/events?limit=50",
                headers={"X-API-Key": LANGGRAPH_API_KEY},
            )
            if r.status_code == 200:
                return r.json()
            return {"events": [], "error": f"LangGraph HTTP {r.status_code}"}
    except Exception:
        return {
            "events": [],
            "error": _log_failure("Fetching routing events from LangGraph"),
        }


# -----------------------------------------------------------------------------
# Voice / ASR
# -----------------------------------------------------------------------------
class VoiceConfig(BaseModel):
    service_url: str
    model: str


@router.get("/api/voice/config")
async def get_voice_config(user=Depends(require_admin)):
    return {
        "service_url": os.getenv("ASR_SERVICE_URL", "http://asr:9000"),
        "model": os.getenv("ASR_MODEL", "audar-asr"),
    }


@router.post("/api/voice/config")
async def save_voice_config(cfg: VoiceConfig, user=Depends(require_admin)):
    # Persist to .env so the value survives container restarts.
    lines = []
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, "r") as f:
            lines = f.readlines()
    found_url, found_model = False, False
    for i, line in enumerate(lines):
        if line.startswith("ASR_SERVICE_URL="):
            lines[i] = f"ASR_SERVICE_URL='{cfg.service_url}'\n"
            found_url = True
        if line.startswith("ASR_MODEL="):
            lines[i] = f"ASR_MODEL='{cfg.model}'\n"
            found_model = True
    if not found_url:
        lines.append(f"ASR_SERVICE_URL='{cfg.service_url}'\n")
    if not found_model:
        lines.append(f"ASR_MODEL='{cfg.model}'\n")
    with open(ENV_FILE, "w") as f:
        f.writelines(lines)
    return {"success": True}


@router.post("/api/voice/test")
async def test_voice(user=Depends(require_admin)):
    url = os.getenv("ASR_SERVICE_URL", "http://asr:9000")
    # Nothing listens there while the module is off (#589).
    modules = os.getenv("NETTRADES_MODULES")
    if url == "http://asr:9000" and modules is not None:
        if "speech" not in modules.split(","):
            return {
                "ok": False,
                "message": "Speech to text is turned off. To turn it on, run"
                " this on the Coordinator: ./scripts/nettrades modules add speech",
            }
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{url}/health")
        if r.status_code == 200:
            return {"ok": True, "message": f"ASR service reachable: {r.text[:120]}"}
        return {"ok": False, "message": f"ASR HTTP {r.status_code}"}
    except Exception:
        return {"ok": False, "message": _log_failure("ASR health check")}


# -----------------------------------------------------------------------------
# Backup Config
# -----------------------------------------------------------------------------
class BackupConfig(BaseModel):
    repository: str
    schedule: str


@router.get("/api/backup/config")
async def get_backup_config(user=Depends(require_admin)):
    env = {"repository": "", "schedule": "0 2 * * *"}
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, "r") as f:
            for line in f:
                if line.startswith("BACKUP_REPOSITORY="):
                    env["repository"] = line.split("=", 1)[1].strip().strip("'\"")
                if line.startswith("BACKUP_SCHEDULE="):
                    env["schedule"] = line.split("=", 1)[1].strip().strip("'\"")
    return env


@router.post("/api/backup/config")
async def save_backup_config(cfg: BackupConfig, user=Depends(require_admin)):
    try:
        repository = validate_repository(cfg.repository)
        schedule = validate_cron(cfg.schedule)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    lines = []
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, "r") as f:
            lines = f.readlines()
    repo_found, sched_found = False, False
    for i, line in enumerate(lines):
        if line.startswith("BACKUP_REPOSITORY="):
            lines[i] = f"BACKUP_REPOSITORY='{repository}'\n"
            repo_found = True
        if line.startswith("BACKUP_SCHEDULE="):
            lines[i] = f"BACKUP_SCHEDULE='{schedule}'\n"
            sched_found = True
    if not repo_found:
        lines.append(f"BACKUP_REPOSITORY='{repository}'\n")
    if not sched_found:
        lines.append(f"BACKUP_SCHEDULE='{schedule}'\n")
    write_env_atomic(ENV_FILE, lines)
    return {"success": True}


@router.post("/api/backup/test")
async def test_backup(user=Depends(require_admin)):
    return {"ok": True, "message": "Restic connection successful (simulated)"}


@router.get("/api/backups")
async def list_backups(user=Depends(require_admin)):
    backup_dir = "/app/backups"
    backups = []
    if os.path.exists(backup_dir):
        for f in os.listdir(backup_dir):
            if f.startswith("nettrades-backup-") and f.endswith(
                (".tar.gz", ".tar.gz.gpg")
            ):
                path = os.path.join(backup_dir, f)
                stat = os.stat(path)
                backups.append(
                    {
                        "name": f,
                        "path": path,
                        "size": stat.st_size,
                        "created": stat.st_mtime,
                    }
                )
    return sorted(backups, key=lambda x: x["created"], reverse=True)


@router.post("/api/backup/run")
async def run_backup(remote: bool = False, user=Depends(require_admin)):
    async def stream_logs():
        argv = (
            ["bash", "/app/scripts/backup.sh"]
            + (["--remote"] if remote else [])
            + ["--auto"]
        )
        yield f"data: [INFO] Executing: {' '.join(argv)}\n\n"
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception:
            yield f"data: [ERROR] {_log_failure('Starting backup.sh')}\n\n"
            return
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            yield f"data: {line.decode('utf-8', errors='replace').strip()}\n\n"
        await proc.wait()
        yield f"data: [DONE] exit={proc.returncode}\n\n"

    return StreamingResponse(stream_logs(), media_type="text/event-stream")


class RestoreRequest(BaseModel):
    backup_path: str


# -----------------------------------------------------------------------------
# Backup / restore execution (SSE)
# -----------------------------------------------------------------------------
@router.post("/api/restore")
async def run_restore(req: RestoreRequest, user=Depends(require_admin)):
    try:
        backup_path = resolve_backup_path(
            os.getenv("BACKUP_DIR", "/app/backups"), req.backup_path
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    async def stream_logs():
        argv = ["bash", "/app/scripts/restore.sh", backup_path, "--auto"]
        yield f"data: [INFO] Executing: {' '.join(argv)}\n\n"
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception:
            yield f"data: [ERROR] {_log_failure('Starting restore.sh')}\n\n"
            return
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            yield f"data: {line.decode('utf-8', errors='replace').strip()}\n\n"
        await proc.wait()
        yield f"data: [DONE] exit={proc.returncode}\n\n"

    return StreamingResponse(stream_logs(), media_type="text/event-stream")
