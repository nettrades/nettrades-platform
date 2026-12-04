# =============================================================================
# FILE: src/core/secrets.py
# PURPOSE: SecretProvider interface. Node uses the OS keychain; Coordinator
#          uses OpenBao. Never writes plaintext to .env. (ADR-022)
# =============================================================================
from __future__ import annotations
from abc import ABC, abstractmethod
import json
import os

class SecretProvider(ABC):
    @abstractmethod
    def get(self, name: str, tenant_id: str | None = None) -> str: ...

    @abstractmethod
    def set(self, name: str, value: str, tenant_id: str | None = None) -> None: ...

class KeychainSecretProvider(SecretProvider):
    """Node-tier provider. Uses the OS keychain via `keyring`."""
    def __init__(self, service: str = "nettrades"):
        import keyring
        self._kr = keyring
        self._service = service

    def _key(self, name: str, tenant_id: str | None) -> str:
        return f"{tenant_id}:{name}" if tenant_id else name

    def get(self, name: str, tenant_id: str | None = None) -> str:
        value = self._kr.get_password(self._service, self._key(name, tenant_id))
        if value is None:
            raise KeyError(f"Secret not found: {name}")
        return value

    def set(self, name: str, value: str, tenant_id: str | None = None) -> None:
        self._kr.set_password(self._service, self._key(name, tenant_id), value)

class OpenBaoSecretProvider(SecretProvider):
    """Coordinator-tier provider. OpenBao (MPL-2.0), Vault-compatible API."""
    def __init__(self, addr: str | None = None, token: str | None = None):
        import hvac
        url = addr or os.environ["OPENBAO_ADDR"]
        self._client = hvac.Client(url=url, token=self._resolve_token(token))

    @staticmethod
    def _resolve_token(explicit: str | None) -> str:
        if explicit:
            return explicit
        path = os.environ.get("OPENBAO_TOKEN_FILE")
        if path and os.path.exists(path):
            with open(path) as f:
                return f.read().strip()
        return os.environ["OPENBAO_TOKEN"]

    def get(self, name: str, tenant_id: str | None = None) -> str:
        path = f"secret/data/nettrades/{tenant_id or 'global'}"
        data = self._client.secrets.kv.v2.read_secret_version(path=path)
        return data["data"]["data"][name]

    def set(self, name: str, value: str, tenant_id: str | None = None) -> None:
        path = f"secret/data/nettrades/{tenant_id or 'global'}"
        self._client.secrets.kv.v2.create_or_update_secret(
            path=path, secret={name: value}
        )

def default_provider() -> SecretProvider:
    if os.environ.get("NETTRADES_TIER") == "coordinator":
        return OpenBaoSecretProvider()
    return KeychainSecretProvider()