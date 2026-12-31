"""The Connector Gateway in the tests: its code from nettrades-connectors/, an
OpenBao in memory with the rights that scripts/init-openbao.sh gives, and Odoos
that answer what real ones have answered (data/odoo_answers.json: Odoo 18, 19
and 20 with their demonstration data, recorded with these very requests)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "nettrades-connectors"))

RECORDED = json.loads((Path(__file__).parent / "data/odoo_answers.json").read_text())
KEY = "k" * 64


class OpenBao:
    """KV v2 for two tokens: WRITER is the Coordinator's, READER the
    gateway's."""

    WRITER, READER = "writer-token", "reader-token"

    def __init__(self):
        self.kv: dict[str, list[dict]] = {}
        self.down = False

    def __call__(self, r: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        kind, path = re.fullmatch(
            r"/v1/secret/(data|metadata)/(.+)", r.url.path
        ).groups()
        may = {
            (self.WRITER, "POST", "data"),
            (self.WRITER, "DELETE", "metadata"),
            (self.READER, "GET", "data"),
        }
        if (r.headers.get("x-vault-token"), r.method, kind) not in may or (
            not path.startswith("nettrades-connections/")
        ):
            return httpx.Response(403, json={"errors": ["permission denied"]})
        if r.method == "DELETE":
            self.kv.pop(path, None)
            return httpx.Response(204)
        if r.method == "GET":
            if path not in self.kv:
                return httpx.Response(404, json={"errors": []})
            versions = self.kv[path]
            return httpx.Response(
                200,
                json={
                    "data": {
                        "data": versions[-1],
                        "metadata": {"version": len(versions)},
                    }
                },
            )
        body = json.loads(r.content)
        if body.get("options", {}).get("cas") == 0 and path in self.kv:
            return httpx.Response(
                400, json={"errors": ["check-and-set parameter did not match"]}
            )
        self.kv.setdefault(path, []).append(body["data"])
        return httpx.Response(200, json={"data": {"version": len(self.kv[path])}})


class Odoo:
    """A recorded Odoo. A request that wasn't recorded is an error, so the
    adapter can't quietly begin to ask something else."""

    def __init__(self, version: str):
        self.answers = RECORDED[version]["http"]
        self.asked: list[dict] = []
        self.instead = None  # a function that answers in its place

    def __call__(self, r: httpx.Request) -> httpx.Response:
        body = json.loads(r.content)
        key = r.headers.get("authorization", "").removeprefix("bearer ")
        self.asked.append({"path": r.url.path, "body": body, "key": key})
        if self.instead is not None:
            return self.instead(r)
        for a in self.answers:
            if (a["path"], a["body"], a["key"], a["database"]) == (
                r.url.path,
                body,
                key,
                r.headers.get("x-odoo-database", ""),
            ):
                if a["answer"] is None:
                    return httpx.Response(a["status"], text="<html>")
                return httpx.Response(a["status"], json=a["answer"])
        for a in self.answers:  # a missing right, whatever is asked of the table
            if (a["path"], a["key"], a["status"]) == (r.url.path, key, 403):
                return httpx.Response(403, json=a["answer"])
        if key == "WRONG":  # refused in the same way, whatever is asked
            wrong = next(a for a in self.answers if a["key"] == key)
            return httpx.Response(wrong["status"], json=wrong["answer"])
        raise AssertionError(f"not recorded: {r.url.path} {body} {key}")
