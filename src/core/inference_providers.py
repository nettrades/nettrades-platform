# =============================================================================
# FILE: src/core/inference_providers.py
# PURPOSE:
#   Data-centre inference engines registered on the Coordinator (issue #180,
#   ADR-045 decision 1): NVIDIA Dynamo, vLLM or SGLang in the organisation's
#   own data centre, reached only through a gateway that requires an API key.
#
#   A provider record holds its endpoint, kind, the models it serves (each with
#   its model identity), its data-class ceiling (ADR-037), its jurisdiction
#   (ADR-040) and a reference to its credential. The credential itself is kept
#   in OpenBao at secret/nettrades-providers/<name>, written with a token that
#   can manage only that path (scripts/init-openbao.sh). It is never stored in
#   the database, returned by the API, or logged.
#
#   Registration checks, before anything is stored:
#     1. /v1/models without a key must be refused (401 or 403);
#     2. /v1/models with a made-up key must be refused too;
#     3. /v1/models with the key must list every model being registered;
#     4. one short chat completion with the key must succeed.
#   Anything else, including an unreachable endpoint or a redirect, refuses
#   the registration. "Test" repeats checks 3 and 4 and records the result.
#
#   Routing (choose / resolve): a provider is used only for its own models, for
#   requests at or below its data-class ceiling, within the allowed
#   jurisdictions, while enabled and last tested OK. Registered data-centre
#   engines are the organisation's own computing (ADR-045 decision 8), so they
#   may serve in every mode, including 100% Sovereign AI; their hosts are
#   reported to operational_mode as the organisation's own. No match fails
#   loudly with NoProvider (ADR-007): there is no fallback here.
#
#   Every change writes a change record in the same transaction (migration
#   0006). Registration stores the credential first; if the database write
#   then fails, the credential it stored is deleted again.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# =============================================================================
from __future__ import annotations

import json
import logging
import re
import secrets
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

import httpx
from psycopg.rows import dict_row

import notifications
import operational_mode

_logger = logging.getLogger(__name__)

KINDS = ("dynamo", "vllm", "sglang", "openai-compatible")

# ADR-037's data classes, the most restricted first. A provider's ceiling is the
# most restricted class it may receive; it also takes every class after it.
DATA_CLASSES = (
    "network",
    "organisation",
    "confidential-provider",
    "trusted-provider",
    "shareable",
)
DEFAULT_DATA_CLASS = "network"

CREDENTIAL_PREFIX = "nettrades-providers"
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
COMPLETION_TIMEOUT = httpx.Timeout(60.0, connect=5.0)

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_JURISDICTION = re.compile(r"^[A-Z]{2}$")
_MAX_MODELS = 100
_MAX_TEXT = 200


# -----------------------------------------------------------------------------
# Errors
# -----------------------------------------------------------------------------
class ProviderError(Exception):
    """Base class; the message is safe to show (it never holds the key)."""


class Invalid(ProviderError):
    """The provider description is not valid."""


class Refused(ProviderError):
    """The endpoint failed a registration check."""


class Exists(ProviderError):
    """A provider with this name is already registered."""


class NotFound(ProviderError):
    """No provider with this name."""


class NoProvider(ProviderError):
    """No registered provider may serve this request (fail loud, ADR-007)."""


class CredentialStoreError(ProviderError):
    """OpenBao refused or could not be reached."""


# -----------------------------------------------------------------------------
# Credential store (OpenBao KV v2)
# -----------------------------------------------------------------------------
class OpenBaoCredentialStore:
    """Provider credentials in OpenBao KV v2 at <mount>/nettrades-providers/<name>.

    The token is read from its file on every call, so a rotated token
    (init-openbao.sh rotate-provider-token) is used without a restart.
    """

    def __init__(self, addr: str, token_file, *, mount: str = "secret", transport=None):
        self._addr = addr.rstrip("/")
        self._token_file = Path(token_file)
        self._mount = mount
        self._transport = transport

    @classmethod
    def from_env(cls, env) -> Optional["OpenBaoCredentialStore"]:
        """The store from OPENBAO_ADDR and OPENBAO_PROVIDER_TOKEN_FILE, or None
        when either is unset (the provider routes then answer 503)."""
        addr = env.get("OPENBAO_ADDR", "")
        token_file = env.get("OPENBAO_PROVIDER_TOKEN_FILE", "")
        if not addr or not token_file:
            return None
        return cls(addr, token_file, mount=env.get("OPENBAO_KV_MOUNT", "secret"))

    def _token(self) -> str:
        try:
            token = self._token_file.read_text().strip()
        except OSError as e:
            raise CredentialStoreError(
                f"the provider token file can't be read: {e.strerror}"
            ) from None
        if not token:
            raise CredentialStoreError("the provider token file is empty")
        return token

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._addr,
            transport=self._transport,
            timeout=TIMEOUT,
            follow_redirects=False,
            headers={"X-Vault-Token": self._token()},
        )

    def _data(self, name: str) -> str:
        return f"/v1/{self._mount}/data/{CREDENTIAL_PREFIX}/{name}"

    async def _call(self, method: str, path: str, **kw) -> httpx.Response:
        try:
            async with self._client() as c:
                return await c.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise CredentialStoreError(
                f"OpenBao can't be reached: {type(e).__name__}"
            ) from None

    async def put_new(self, name: str, api_key: str) -> None:
        """Store a credential that must not exist yet (check-and-set 0)."""
        r = await self._call(
            "POST",
            self._data(name),
            json={"data": {"api_key": api_key}, "options": {"cas": 0}},
        )
        if r.status_code == 400 and "check-and-set" in r.text:
            raise Exists(f"a credential for provider {name!r} is already stored")
        if r.status_code not in (200, 204):
            raise CredentialStoreError(
                f"OpenBao refused the write (HTTP {r.status_code})"
            )

    async def get(self, name: str) -> str:
        r = await self._call("GET", self._data(name))
        if r.status_code == 404:
            raise CredentialStoreError(f"no credential is stored for provider {name!r}")
        if r.status_code != 200:
            raise CredentialStoreError(
                f"OpenBao refused the read (HTTP {r.status_code})"
            )
        try:
            key = r.json()["data"]["data"]["api_key"]
        except (ValueError, KeyError, TypeError):
            raise CredentialStoreError("the stored credential is malformed") from None
        if not isinstance(key, str) or not key:
            raise CredentialStoreError("the stored credential is malformed")
        return key

    async def delete(self, name: str) -> None:
        """Delete every version of the credential (gone means gone)."""
        r = await self._call(
            "DELETE", f"/v1/{self._mount}/metadata/{CREDENTIAL_PREFIX}/{name}"
        )
        if r.status_code not in (200, 204, 404):
            raise CredentialStoreError(
                f"OpenBao refused the delete (HTTP {r.status_code})"
            )


# -----------------------------------------------------------------------------
# Module state used by the app routes
# -----------------------------------------------------------------------------
_store: Optional[OpenBaoCredentialStore] = None
_transport = None  # httpx transport for provider calls; None = the network


def configure(store, *, transport=None) -> None:
    """Set the credential store (None = unavailable) and, in tests, the
    transport the provider checks use."""
    global _store, _transport
    _store = store
    _transport = transport


def store():
    return _store


def transport():
    return _transport


# -----------------------------------------------------------------------------
# Validation
# -----------------------------------------------------------------------------
def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > _MAX_TEXT:
        raise Invalid(f"{what} must be text of 1 to {_MAX_TEXT} characters")
    return value.strip()


def normalise_endpoint(endpoint: Any) -> str:
    """The gateway's base URL: https only, no user, query or fragment, and
    without a trailing / or /v1 (the checks add /v1/...)."""
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        raise Invalid("endpoint must be an https URL")
    try:
        u = urlsplit(endpoint.strip())
    except ValueError:
        raise Invalid("endpoint must be an https URL") from None
    if u.scheme != "https" or not u.hostname:
        raise Invalid("endpoint must be an https URL")
    if u.username or u.password or u.query or u.fragment:
        raise Invalid("endpoint must not hold a user name, password, query or fragment")
    path = u.path.rstrip("/")
    if path.endswith("/v1"):
        path = path[:-3]
    return f"https://{u.netloc}{path}"


def validate(spec: Any) -> dict:
    """The provider description, checked and normalised. Raises Invalid."""
    if not isinstance(spec, dict):
        raise Invalid("the provider must be an object")
    want = {"name", "kind", "endpoint", "models", "data_class_ceiling", "jurisdiction"}
    if set(spec) != want:
        raise Invalid(f"the provider needs exactly: {', '.join(sorted(want))}")
    name = spec["name"]
    if not isinstance(name, str) or not _NAME.match(name):
        raise Invalid("name: lower-case letters, digits and '-', up to 63 characters")
    if spec["kind"] not in KINDS:
        raise Invalid(f"kind must be one of {', '.join(KINDS)}")
    models = spec["models"]
    if not isinstance(models, list) or not 1 <= len(models) <= _MAX_MODELS:
        raise Invalid(f"models: 1 to {_MAX_MODELS} entries")
    clean, seen = [], set()
    for m in models:
        if not isinstance(m, dict) or set(m) != {"name", "identity"}:
            raise Invalid("each model needs exactly name and identity")
        n = _text(m["name"], "model name")
        if n in seen:
            raise Invalid(f"model {n!r} is listed twice")
        seen.add(n)
        clean.append({"name": n, "identity": _text(m["identity"], "model identity")})
    if spec["data_class_ceiling"] not in DATA_CLASSES:
        raise Invalid(f"data_class_ceiling must be one of {', '.join(DATA_CLASSES)}")
    j = spec["jurisdiction"]
    if not isinstance(j, str) or not _JURISDICTION.match(j):
        raise Invalid("jurisdiction must be a two-letter country code, such as GB")
    return {
        "name": name,
        "kind": spec["kind"],
        "endpoint": normalise_endpoint(spec["endpoint"]),
        "models": clean,
        "data_class_ceiling": spec["data_class_ceiling"],
        "jurisdiction": j,
    }


def _valid_key(api_key: Any) -> str:
    if (
        not isinstance(api_key, str)
        or not 8 <= len(api_key) <= 4096
        or api_key != api_key.strip()
    ):
        raise Invalid(
            "api_key must be 8 to 4096 characters, without surrounding spaces"
        )
    return api_key


# -----------------------------------------------------------------------------
# Endpoint checks
# -----------------------------------------------------------------------------
def _client(endpoint: str, transport) -> httpx.AsyncClient:
    # No redirects: a key is only ever sent to the endpoint registered.
    return httpx.AsyncClient(
        base_url=endpoint, transport=transport, timeout=TIMEOUT, follow_redirects=False
    )


async def _status(c: httpx.AsyncClient, path: str, headers: dict) -> int:
    try:
        r = await c.get(path, headers=headers)
    except httpx.HTTPError as e:
        raise Refused(f"the endpoint can't be reached: {type(e).__name__}") from None
    return r.status_code


async def check_requires_key(endpoint: str, *, transport=None) -> None:
    """Refused unless /v1/models refuses both no key and a made-up key."""
    async with _client(endpoint, transport) as c:
        s = await _status(c, "/v1/models", {})
        if 200 <= s < 300:
            raise Refused(
                "the endpoint answers /v1/models without credentials; put it behind "
                "a gateway that requires an API key"
            )
        if s not in (401, 403):
            raise Refused(
                f"could not confirm that the endpoint requires credentials (HTTP {s})"
            )
        bogus = "ntk_check_" + secrets.token_urlsafe(24)
        s = await _status(c, "/v1/models", {"Authorization": f"Bearer {bogus}"})
        if s not in (401, 403):
            raise Refused(
                "the endpoint accepts a made-up API key; its gateway must check keys"
                if 200 <= s < 300
                else f"could not confirm that the endpoint checks keys (HTTP {s})"
            )


async def check_with_key(
    endpoint: str, api_key: str, models: Iterable[str], *, transport=None
) -> dict:
    """The authenticated checks: auth, model list, one short completion.

    Returns {"ok", "checks": {"auth", "models", "completion"}, "error"}. The
    error never holds the key or the upstream body.
    """
    checks = {"auth": False, "models": False, "completion": False}
    names = list(models)
    auth = {"Authorization": f"Bearer {api_key}"}

    def result(error: str) -> dict:
        return {"ok": not error, "checks": checks, "error": error}

    async with _client(endpoint, transport) as c:
        try:
            r = await c.get("/v1/models", headers=auth)
        except httpx.HTTPError as e:
            return result(f"the endpoint can't be reached: {type(e).__name__}")
        if r.status_code in (401, 403):
            return result("the endpoint refused the API key")
        if r.status_code != 200:
            return result(f"/v1/models answered HTTP {r.status_code}")
        checks["auth"] = True
        try:
            served = {
                m["id"] for m in r.json()["data"] if isinstance(m, dict) and "id" in m
            }
        except (ValueError, KeyError, TypeError):
            return result("/v1/models did not answer an OpenAI model list")
        missing = [n for n in names if n not in served]
        if missing:
            return result(f"the endpoint does not serve: {', '.join(missing)}")
        checks["models"] = True
        try:
            r = await c.post(
                "/v1/chat/completions",
                headers=auth,
                timeout=COMPLETION_TIMEOUT,
                json={
                    "model": names[0],
                    "messages": [{"role": "user", "content": "Reply with OK."}],
                    "max_tokens": 4,
                    "stream": False,
                },
            )
        except httpx.HTTPError as e:
            return result(f"the completion check failed: {type(e).__name__}")
        if r.status_code != 200:
            return result(f"the completion check answered HTTP {r.status_code}")
        try:
            if not r.json()["choices"]:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return result("the completion check did not answer a chat completion")
        checks["completion"] = True
    return result("")


# -----------------------------------------------------------------------------
# Database
# -----------------------------------------------------------------------------
_COLUMNS = (
    "name, kind, endpoint, models, data_class_ceiling, jurisdiction, credential_ref,"
    " enabled, status, last_test_at, last_test_error, created_by, created_at,"
    " changed_by, changed_at"
)


def _public(row: dict) -> dict:
    """A provider for the API and routing. Never holds the key."""
    out = dict(row)
    for k in ("created_at", "changed_at", "last_test_at"):
        if out.get(k) is not None and hasattr(out[k], "isoformat"):
            out[k] = out[k].isoformat()
    return out


async def _record(
    cur, provider: str, action: str, detail: dict, changed_by: str
) -> None:
    await cur.execute(
        "INSERT INTO nettrades_inference_provider_change (provider, action, detail, changed_by)"
        " VALUES (%s, %s, %s, %s)",
        (provider, action, json.dumps(detail), changed_by),
    )


async def list_providers(pool) -> list[dict]:
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"SELECT {_COLUMNS} FROM nettrades_inference_provider ORDER BY name"
            )
            rows = await cur.fetchall()
    providers = [_public(r) for r in rows]
    _publish_hosts(providers)
    return providers


async def get(pool, name: str) -> dict:
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                f"SELECT {_COLUMNS} FROM nettrades_inference_provider WHERE name = %s",
                (name,),
            )
            row = await cur.fetchone()
    if row is None:
        raise NotFound(f"no provider named {name!r}")
    return _public(row)


def _publish_hosts(providers: Iterable[dict]) -> None:
    """Tell operational_mode which hosts are the organisation's own engines."""
    hosts = set()
    for p in providers:
        h = urlsplit(p["endpoint"]).hostname
        if h:
            hosts.add(h.lower())
    operational_mode.set_registered_hosts(hosts)


async def refresh_hosts(pool) -> None:
    """Load the registered hosts at start-up; on failure none are known."""
    try:
        await list_providers(pool)
    except Exception as e:
        operational_mode.set_registered_hosts(set())
        _logger.error("inference providers unreadable: %s", type(e).__name__)


async def register(
    pool, store, spec: Any, api_key: Any, *, changed_by: str, transport=None
) -> dict:
    """Check the endpoint, store the key in OpenBao and the provider in the
    database. Raises Invalid, Refused, Exists or CredentialStoreError, or
    psycopg.Error if the database write fails (the key is then deleted)."""
    p = validate(spec)
    key = _valid_key(api_key)
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT 1 FROM nettrades_inference_provider WHERE name = %s",
                (p["name"],),
            )
            if await cur.fetchone():
                raise Exists(f"a provider named {p['name']!r} is already registered")

    await check_requires_key(p["endpoint"], transport=transport)
    result = await check_with_key(
        p["endpoint"], key, [m["name"] for m in p["models"]], transport=transport
    )
    if not result["ok"]:
        raise Refused(result["error"])

    await store.put_new(p["name"], key)
    ref = f"{CREDENTIAL_PREFIX}/{p['name']}"
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                async with conn.cursor(row_factory=dict_row) as cur:
                    await cur.execute(
                        "INSERT INTO nettrades_inference_provider (name, kind, endpoint,"
                        " models, data_class_ceiling, jurisdiction, credential_ref, status,"
                        " last_test_at, created_by, changed_by)"
                        " VALUES (%s, %s, %s, %s, %s, %s, %s, 'ok', now(), %s, %s)"
                        f" RETURNING {_COLUMNS}",
                        (
                            p["name"],
                            p["kind"],
                            p["endpoint"],
                            json.dumps(p["models"]),
                            p["data_class_ceiling"],
                            p["jurisdiction"],
                            ref,
                            changed_by,
                            changed_by,
                        ),
                    )
                    row = await cur.fetchone()
                    await _record(
                        cur,
                        p["name"],
                        "register",
                        {
                            "kind": p["kind"],
                            "endpoint": p["endpoint"],
                            "models": p["models"],
                            "data_class_ceiling": p["data_class_ceiling"],
                            "jurisdiction": p["jurisdiction"],
                        },
                        changed_by,
                    )
    except Exception:
        try:
            await store.delete(p["name"])
        except ProviderError as e:
            _logger.error(
                "provider %s not saved, and its stored credential could not be deleted: %s",
                p["name"],
                e,
            )
        raise
    _logger.warning(
        "inference provider %s registered by %s (%s, %s)",
        p["name"],
        changed_by,
        p["kind"],
        p["endpoint"],
    )
    await refresh_hosts(pool)
    return _public(row)


async def test(pool, store, name: str, *, changed_by: str, transport=None) -> dict:
    """Re-run the authenticated checks and record the result."""
    p = await get(pool, name)
    try:
        key = await store.get(name)
    except CredentialStoreError as e:
        result = {
            "ok": False,
            "checks": {"auth": False, "models": False, "completion": False},
            "error": str(e),
        }
    else:
        result = await check_with_key(
            p["endpoint"], key, [m["name"] for m in p["models"]], transport=transport
        )
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE nettrades_inference_provider SET status = %s, last_test_at = now(),"
                    " last_test_error = %s WHERE name = %s",
                    ("ok" if result["ok"] else "failed", result["error"], name),
                )
                await _record(cur, name, "test", result, changed_by)
                if not result["ok"]:
                    # Admins and operators learn of it (#266). The error
                    # text stays in the provider's record: it can hold what
                    # the provider answered.
                    await notifications.notify(
                        cur,
                        kind="provider_failed",
                        severity="warning",
                        title=f"Inference provider {name} failed its test",
                        body=f"Tested by {changed_by}. See the provider for the reason.",
                        link="/inference-providers",
                        roles=notifications.OPERATORS,
                    )
    if not result["ok"]:
        _logger.error(
            "inference provider %s failed its test: %s", name, result["error"]
        )
    return result


async def set_enabled(pool, name: str, enabled: bool, *, changed_by: str) -> dict:
    if not isinstance(enabled, bool):
        raise Invalid("enabled is true or false")
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    "UPDATE nettrades_inference_provider SET enabled = %s, changed_by = %s,"
                    f" changed_at = now() WHERE name = %s RETURNING {_COLUMNS}",
                    (enabled, changed_by, name),
                )
                row = await cur.fetchone()
                if row is None:
                    raise NotFound(f"no provider named {name!r}")
                await _record(
                    cur, name, "enable" if enabled else "disable", {}, changed_by
                )
    _logger.warning(
        "inference provider %s %s by %s",
        name,
        "enabled" if enabled else "disabled",
        changed_by,
    )
    return _public(row)


async def remove(pool, store, name: str, *, changed_by: str) -> dict:
    """Remove the provider (with its change record), then its credential.

    The database goes first, so no provider is ever left without its key. If
    OpenBao then refuses, the answer says so and the key stays until it is
    deleted by hand; it is no longer used for anything.
    """
    async with pool.connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM nettrades_inference_provider WHERE name = %s RETURNING name",
                    (name,),
                )
                if await cur.fetchone() is None:
                    raise NotFound(f"no provider named {name!r}")
                await _record(cur, name, "remove", {}, changed_by)
    credential_removed = True
    try:
        await store.delete(name)
    except ProviderError as e:
        credential_removed = False
        _logger.error(
            "inference provider %s removed, but its credential was not: %s", name, e
        )
    _logger.warning("inference provider %s removed by %s", name, changed_by)
    await refresh_hosts(pool)
    return {"removed": True, "credential_removed": credential_removed}


# -----------------------------------------------------------------------------
# Routing
# -----------------------------------------------------------------------------
def choose(
    providers: Iterable[dict],
    *,
    model: str,
    data_class: str,
    mode: str,
    jurisdictions: Optional[set] = None,
    prefer: Optional[str] = None,
) -> dict:
    """The provider for a request, or NoProvider saying why none may serve it.

    Deterministic: of the providers that may serve, the one named ``prefer``
    if it is among them (per-turn affinity, ADR-045: the previous turn's
    engine still holds the conversation's cache), otherwise the first by name.
    ``prefer`` never widens the choice; a preferred provider that no longer
    qualifies is simply not chosen.
    """
    if data_class not in DATA_CLASSES:
        raise NoProvider(f"unknown data class {data_class!r}")
    if mode not in operational_mode.MODES:
        raise NoProvider(f"unknown operational mode {mode!r}")
    # Registered engines are the organisation's own computing (LOCAL).
    if not operational_mode.allows(mode, operational_mode.LOCAL):
        raise NoProvider(
            f"the {operational_mode.DISPLAY[mode]} mode allows no local provider"
        )
    rank = DATA_CLASSES.index(data_class)
    serving = [p for p in providers if any(m["name"] == model for m in p["models"])]
    if not serving:
        raise NoProvider(f"no registered provider serves model {model!r}")
    usable = [p for p in serving if p["enabled"] and p["status"] == "ok"]
    if not usable:
        raise NoProvider(
            f"every provider of model {model!r} is disabled or failed its test"
        )
    usable = [p for p in usable if DATA_CLASSES.index(p["data_class_ceiling"]) <= rank]
    if not usable:
        raise NoProvider(
            f"no provider of model {model!r} may receive data class {data_class!r}"
        )
    if jurisdictions is not None:
        usable = [p for p in usable if p["jurisdiction"] in jurisdictions]
        if not usable:
            raise NoProvider(
                f"no provider of model {model!r} is in the allowed jurisdictions"
            )
    for p in usable:
        if prefer is not None and p["name"] == prefer:
            return p
    return sorted(usable, key=lambda p: p["name"])[0]


async def resolve(
    pool,
    store,
    *,
    model: str,
    data_class: str = DEFAULT_DATA_CLASS,
    mode: Optional[str] = None,
    jurisdictions: Optional[set] = None,
    prefer: Optional[str] = None,
) -> dict:
    """The chosen provider's endpoint and key, for the caller to send the
    request to. ``mode`` defaults to the Coordinator's current mode;
    ``prefer`` is passed to choose()."""
    if mode is None:
        mode = operational_mode.cached_mode()
    p = choose(
        await list_providers(pool),
        model=model,
        data_class=data_class,
        mode=mode,
        jurisdictions=jurisdictions,
        prefer=prefer,
    )
    return {
        "provider": p["name"],
        "endpoint": p["endpoint"],
        "model": model,
        "api_key": await store.get(p["name"]),
    }
