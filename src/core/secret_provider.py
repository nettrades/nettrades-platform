# =============================================================================
# FILE: src/core/secret_provider.py
# PURPOSE: SecretProvider interface. Node uses the OS keychain; Coordinator
#          uses OpenBao. Never writes plaintext to .env. (ADR-022)
#
# Fixes applied to the first version (verified against the real hvac client):
#   * Path doubling: hvac's kv.v2 API already prepends "<mount>/data/", but the
#     code also passed "secret/data/...", so requests went to
#     /v1/secret/data/secret/data/nettrades/<tenant>.  That is not the path an
#     OpenBao policy for secret/data/nettrades/* grants, and every other
#     reader/writer of the documented path would miss the data.
#   * set() replaced the whole secret document, so saving ONE secret deleted
#     every other secret for that tenant.  It now merges (KV v2 PATCH) and only
#     creates the document on first write.
#   * tenant_id and secret names are validated.  tenant_id="../global" used to
#     collapse to another tenant's path (cross-tenant read).
# =============================================================================
from __future__ import annotations

import os
import re
from abc import ABC, abstractmethod

_TENANT_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _check_tenant(tenant_id: str | None) -> str:
    tenant = tenant_id or "global"
    if not _TENANT_RE.match(tenant) or ".." in tenant:
        raise ValueError(f"invalid tenant id: {tenant_id!r}")
    return tenant


def _check_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(f"invalid secret name: {name!r}")
    return name


class SecretProvider(ABC):
    @abstractmethod
    def get(self, name: str, tenant_id: str | None = None) -> str: ...

    @abstractmethod
    def set(self, name: str, value: str, tenant_id: str | None = None) -> None: ...


class KeychainSecretProvider(SecretProvider):
    """Node-tier provider. Uses the OS keychain via `keyring`.

    Note: on a headless Linux server there is usually no keyring backend; use
    the coordinator tier (OpenBao) there instead of a plaintext fallback.
    """

    def __init__(self, service: str = "nettrades"):
        import keyring

        self._kr = keyring
        self._service = service

    def _key(self, name: str, tenant_id: str | None) -> str:
        name = _check_name(name)
        return f"{_check_tenant(tenant_id)}:{name}" if tenant_id else name

    def get(self, name: str, tenant_id: str | None = None) -> str:
        value = self._kr.get_password(self._service, self._key(name, tenant_id))
        if value is None:
            raise KeyError(f"Secret not found: {name}")
        return value

    def set(self, name: str, value: str, tenant_id: str | None = None) -> None:
        self._kr.set_password(self._service, self._key(name, tenant_id), value)


class OpenBaoSecretProvider(SecretProvider):
    """Coordinator-tier provider. OpenBao (MPL-2.0), Vault-compatible API.

    Layout: KV v2 mount ``OPENBAO_KV_MOUNT`` (default ``secret``), one document
    per tenant at ``nettrades/<tenant>`` holding ``{secret_name: value}``.
    """

    def __init__(
        self,
        addr: str | None = None,
        token: str | None = None,
        mount_point: str | None = None,
    ):
        import hvac

        self._hvac = hvac
        self._explicit_token = token
        self._token_file = os.environ.get("OPENBAO_TOKEN_FILE")
        self._client = hvac.Client(
            url=addr or os.environ["OPENBAO_ADDR"],
            token=self._resolve_token(token),
        )
        self._mount = mount_point or os.environ.get("OPENBAO_KV_MOUNT", "secret")

    @staticmethod
    def _resolve_token(explicit: str | None) -> str:
        """Explicit token, else OPENBAO_TOKEN_FILE (a mounted secret), else OPENBAO_TOKEN."""
        if explicit:
            return explicit
        path = os.environ.get("OPENBAO_TOKEN_FILE")
        if path and os.path.exists(path):
            with open(path) as f:
                return f.read().strip()
        return os.environ["OPENBAO_TOKEN"]

    def _with_token_reload(self, op):
        """Run ``op``; if the token is rejected, re-read the token file once and retry.

        The token was only read at construction, so rotating the mounted token
        file required restarting every service that used it.
        """
        try:
            return op()
        except self._hvac.exceptions.Forbidden:
            if (
                self._explicit_token
                or not self._token_file
                or not os.path.exists(self._token_file)
            ):
                raise
            with open(self._token_file) as f:
                fresh = f.read().strip()
            if not fresh or fresh == self._client.token:
                raise
            self._client.token = fresh
            return op()

    @staticmethod
    def _path(tenant_id: str | None) -> str:
        return f"nettrades/{_check_tenant(tenant_id)}"

    def get(self, name: str, tenant_id: str | None = None) -> str:
        _check_name(name)
        try:
            data = self._with_token_reload(
                lambda: self._client.secrets.kv.v2.read_secret_version(
                    path=self._path(tenant_id), mount_point=self._mount
                )
            )
        except self._hvac.exceptions.InvalidPath as e:
            raise KeyError(f"Secret not found: {name}") from e
        try:
            return data["data"]["data"][name]
        except KeyError as e:
            raise KeyError(f"Secret not found: {name}") from e

    def set(self, name: str, value: str, tenant_id: str | None = None) -> None:
        _check_name(name)
        path = self._path(tenant_id)
        kv = self._client.secrets.kv.v2
        try:
            # Merge: leaves the tenant's other secrets untouched.
            self._with_token_reload(
                lambda: kv.patch(
                    path=path, secret={name: value}, mount_point=self._mount
                )
            )
        except self._hvac.exceptions.InvalidPath:
            # First write for this tenant: the document does not exist yet.
            self._with_token_reload(
                lambda: kv.create_or_update_secret(
                    path=path, secret={name: value}, mount_point=self._mount
                )
            )


def default_provider() -> SecretProvider:
    if os.environ.get("NETTRADES_TIER") == "coordinator":
        return OpenBaoSecretProvider()
    return KeychainSecretProvider()
