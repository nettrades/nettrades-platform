"""#288: an assistant as a signed file, which another Coordinator can add.

The files are made and opened for real. OpenBao is a fake that signs with a real
key; test_openbao_init.py asks the real one for the rights.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import warnings
import zipfile

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import agent_packages as packages
import audit_chain
import test_assistants
from test_application_keys import rows

coordinator = test_assistants.coordinator
setup = test_assistants.setup
do, build, names = test_assistants.do, test_assistants.build, test_assistants.names

LETTERS = {
    "name": "Briefe für Kunden",
    "about": 'Writes "friendly" letters: #1',
    "instructions": "Be friendly.\n---\n\nAsk for the order number. 你好",
    "starters": ["Write a reminder"],
    "model": "small",
}


@pytest.fixture
def mia(setup):
    return setup.person("mia", setup.default)[0]


@pytest.fixture
def max_(setup):
    return setup.person("max", setup.default)[0]


class Bao:
    """OpenBao's Transit engine with one Ed25519 key. The seed makes the
    signatures, and so the files, the same in every run."""

    def __init__(self, folder, seed=1):
        self.key = Ed25519PrivateKey.from_private_bytes(bytes([seed]) * 32)
        self.away = False
        token = folder / f"token{seed}"
        token.write_text("t")
        self.vault = audit_chain.Vault(
            "http://bao", token, transport=httpx.MockTransport(self.answer)
        )

    def answer(self, request):
        if self.away:
            raise httpx.ConnectError("away")
        path = request.url.path.removeprefix("/v1/")
        if path == "transit/sign/nettrades-packages":
            text = base64.b64decode(json.loads(request.content)["input"])
            value = base64.b64encode(self.key.sign(text)).decode()
            return httpx.Response(200, json={"data": {"signature": f"vault:v1:{value}"}})  # fmt: skip
        assert path == "transit/keys/nettrades-packages"
        keys = {"1": {"public_key": self.public}}
        return httpx.Response(200, json={"data": {"keys": keys}})

    @property
    def public(self) -> str:
        return base64.b64encode(self.key.public_key().public_bytes_raw()).decode()


@pytest.fixture
def bao(setup, tmp_path):
    bao = Bao(tmp_path)
    packages.configure(bao.vault)
    yield bao
    packages.configure(None)


def saved(setup, who, assistant, query="", status=200):
    r = setup.client.get(f"/studio/assistants/{assistant}/file{query}", headers=who)
    assert r.status_code == status, r.text
    return r


def send(setup, who, data, what="", status=None):
    url = f"/studio/assistants/from-file{what}"
    r = setup.client.post(url, headers=who, content=data)
    assert r.status_code == (status or (200 if "look" in what else 201)), r.text
    return r.json()


def files_of(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def signed(bao, files):
    """The files with checksums and a signature that fit them: what somebody can
    make who has a key of their own."""
    files = {p: d for p, d in files.items() if p not in (packages.SUMS, packages.SIGNATURE)}  # fmt: skip
    sums = {p: hashlib.sha256(d).hexdigest() for p, d in files.items()}
    files[packages.SUMS] = json.dumps({"sha256": sums}).encode()
    signature = bao.key.sign(packages._SIGNED + files[packages.SUMS])
    signature = base64.b64encode(signature).decode()
    files[packages.SIGNATURE] = json.dumps(
        {"key": bao.public, "signature": signature}
    ).encode()
    return packages.write(files)


# -----------------------------------------------------------------------------
# From one to the other
# -----------------------------------------------------------------------------
def test_an_assistant_goes_as_a_file_to_another_coordinator(
    setup, bao, mia, max_, tmp_path
):
    one = build(setup, mia, **LETTERS, documents={}, shared="workspace")
    r = saved(setup, max_, one)  # whoever sees it can save it
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == (
        'attachment; filename="briefe-fur-kunden.nettrades.zip"'
    )
    key = r.headers["x-nettrades-key"]
    assert re.fullmatch("([0-9A-F]{4}-){7}[0-9A-F]{4}", key)
    look = send(setup, max_, r.content, "/look")
    assert look == {
        "assistant": LETTERS,
        "documents": "all",
        "key": key,
        "from_here": True,
    }
    assert names(setup, max_) == [LETTERS["name"]]  # looking adds nothing

    # The other Coordinator has another key, and may not reach OpenBao.
    other = Bao(tmp_path, seed=2)
    packages.configure(other.vault)
    assert send(setup, max_, r.content, "/look")["from_here"] is False
    other.away = True
    assert send(setup, max_, r.content, "/look")["from_here"] is None
    added = send(setup, max_, r.content)
    assert added["version"] == 1
    now = do(setup, max_, "GET", f"/{added['assistant_id']}")
    assert {k: now[k] for k in LETTERS} == LETTERS
    assert now["documents"] is None and now["shared"] == "private" and now["mine"]
    without = send(setup, max_, r.content, "?keep_model=false")["assistant_id"]
    assert do(setup, max_, "GET", f"/{without}")["model"] is None

    changes = rows(
        setup.dsn,
        "SELECT action, target, detail FROM nettrades_assistant_change ORDER BY id",
    )
    sha256 = hashlib.sha256(r.content).hexdigest()
    assert [c[:2] for c in changes] == [
        ("create", one),
        ("save_as_file", one),
        ("add_from_file", added["assistant_id"]),
        ("add_from_file", without),
    ]
    assert changes[1][2]["version"] == 1
    assert changes[2][2]["file"] == {"sha256": sha256, "key": key}


def test_the_file_holds_no_documents_people_or_places(setup, bao, mia):
    upload = setup.upload(mia, b"The secret plan", name="plan.txt").json()["file_id"]
    one = build(setup, mia, documents={"file_ids": [upload]})
    data = saved(setup, mia, one).content
    text = b"\n".join(files_of(data).values()).decode()
    person = do(setup, mia, "GET", f"/{one}")["owner"]
    for word in (upload, "plan", person, "mia", one, setup.default, "@"):
        assert word not in text
    assert send(setup, mia, data, "/look")["documents"] == "chosen"


def test_an_earlier_version(setup, bao, mia):
    one = build(setup, mia)
    changed = {**test_assistants.TUTOR, "instructions": "Be brief.", "version": 1}
    do(setup, mia, "PUT", f"/{one}", changed)
    for query, said in (
        ("?version=1", "Explain it to a beginner."),
        ("", "Be brief."),
    ):
        look = send(setup, mia, saved(setup, mia, one, query).content, "/look")
        assert look["assistant"]["instructions"] == said
    saved(setup, mia, one, "?version=3", status=404)


# -----------------------------------------------------------------------------
# The format
# -----------------------------------------------------------------------------
def test_other_products_can_read_it(setup, bao, mia):
    files = files_of(saved(setup, mia, build(setup, mia, **LETTERS)).content)
    # agent-plugins.org/specification, version 1.1.0
    plugin = json.loads(files["plugin.json"])
    assert plugin == {
        "$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json",
        "name": "briefe-fur-kunden",
        "displayName": LETTERS["name"],
        "version": "1.0.0",
        "description": LETTERS["about"],
    }
    # agentskills.io/specification: the folder has the name of the skill.
    import yaml

    _, head, text = files["skills/briefe-fur-kunden/SKILL.md"].decode().split("---\n", 2)  # fmt: skip
    assert yaml.safe_load(head) == {
        "name": "briefe-fur-kunden",
        "description": LETTERS["about"],
    }
    assert text == f"\n{LETTERS['instructions']}\n"


@pytest.mark.parametrize(
    "name, slug",
    [
        ("A--b", "a-b"),
        ("你好", "assistant"),
        ("- x -", "x"),
        ("ab" * 40, "ab" * 32),
        ("a" * 63 + " b", "a" * 63),
    ],
)
def test_a_name_that_plugins_and_skills_allow(name, slug):
    assert packages._slug(name) == slug


def test_a_file_that_somebody_kept_opens_in_every_release(setup, bao, mia):
    """The same content gives these bytes for ever. If this fails, files that
    people have can't be opened any more: change FORMAT and read both."""
    data = saved(setup, mia, build(setup, mia, **LETTERS)).content
    assert hashlib.sha256(data).hexdigest() == (
        "54f8585e213eaea507d3a66cb726fc7275f6ca5481d7336f6078f989eedff185"
    )


# -----------------------------------------------------------------------------
# What is refused
# -----------------------------------------------------------------------------
def test_one_changed_byte_is_refused_wherever_it_is(setup, bao, mia):
    data = saved(setup, mia, build(setup, mia, **LETTERS)).content
    packages.open_(data)
    for i in range(len(data)):
        with pytest.raises(packages.Invalid):
            packages.open_(data[:i] + bytes([data[i] ^ 1]) + data[i + 1 :])
    for other in (data[:-1], data + b"\0", b"\0" + data, b"", b"PK", data * 2):
        with pytest.raises(packages.Invalid):
            packages.open_(other)
    said = send(setup, mia, data[:-1], status=422)["detail"]
    assert "damaged" in said or "changed" in said
    assert len(names(setup, mia)) == 1


def _with(path, value):
    return lambda files: files | {path: value}


def _json_with(path, **more):
    return lambda files: files | {
        path: json.dumps(json.loads(files[path]) | more).encode()
    }


@pytest.mark.parametrize(
    "change, said",
    [
        (_with("hooks.json", b"{}"), "not an assistant"),
        (_with("mcp.json", b"{}"), "not an assistant"),
        (_with("skills/tutor/scripts/run.py", b"1"), "not an assistant"),
        (_with("skills/two/SKILL.md", b"---\na\n---\n\nb\n"), "not an assistant"),
        (_with("../plugin.json", b"{}"), "not an assistant"),
        (_with(packages.DEFINITION, b"["), "can't be read"),
        (_with(packages.DEFINITION, b"[" * 50_000), "can't be read"),
        (_with("skills/tutor/SKILL.md", b"\xff"), "can't be read"),
        (_with("skills/tutor/SKILL.md", b"no head\n"), "can't be read"),
        (_json_with(packages.DEFINITION, format=2), "newer NETTRADES"),
        (_json_with(packages.DEFINITION, budget=1), "newer NETTRADES"),
        (_json_with(packages.DEFINITION, name=7), "name must be a text"),
        (_json_with(packages.DEFINITION, name="x" * 81), "name has 1 to 80"),
        (_json_with(packages.PERMISSIONS, tools=["send mail"]), "asks for more"),
        (_json_with(packages.PERMISSIONS, network=["*"]), "asks for more"),
        (_json_with(packages.PERMISSIONS, documents="yours"), "asks for more"),
        (_json_with(packages.PERMISSIONS, new=1), "asks for more"),
    ],
)
def test_a_well_signed_file_with_something_else_in_it(setup, bao, mia, change, said):
    files = files_of(saved(setup, mia, build(setup, mia)).content)
    send(setup, mia, signed(bao, files), "/look")
    data = signed(bao, change(files))
    for what in ("/look", ""):
        assert said in send(setup, mia, data, what, status=422)["detail"]


def test_a_signature_of_something_else(setup, bao, mia, tmp_path):
    files = files_of(saved(setup, mia, build(setup, mia)).content)
    other = files_of(signed(Bao(tmp_path, seed=2), files))
    for path, value in (
        (packages.SIGNATURE, other[packages.SIGNATURE]),
        (packages.SIGNATURE, b"{}"),
        (packages.SIGNATURE, b'{"key": 1, "signature": 2}'),
        (packages.SIGNATURE, b'{"key": "AAAA", "signature": "AAAA"}'),
    ):
        with pytest.raises(packages.Invalid, match="signature"):
            packages.open_(packages.write(files | {path: value}))


def test_a_file_that_was_packed_another_way(setup, bao, mia):
    files = files_of(saved(setup, mia, build(setup, mia)).content)

    def packed(how, more=()):
        out = io.BytesIO()
        with warnings.catch_warnings(), zipfile.ZipFile(out, "w", how) as z:
            warnings.simplefilter("ignore")  # a name that is there twice
            for path, data in [*sorted(files.items()), *more]:
                z.writestr(path, data)
        return out.getvalue()

    for data in (
        packed(zipfile.ZIP_DEFLATED),
        packed(zipfile.ZIP_STORED),
        packed(zipfile.ZIP_STORED, [("plugin.json", b"{}")]),
    ):
        with pytest.raises(packages.Invalid):
            packages.open_(data)
    big = bytes(packages.MAX_BYTES + 1)
    assert send(setup, mia, big, status=413)["detail"] == "the file is too large"
    with pytest.raises(packages.Invalid, match="larger"):
        packages.open_(big)


def test_the_longest_assistant_fits(setup, bao, mia):
    longest = {
        "name": "名" * 80,
        "about": "名" * 300,
        "instructions": "𝄞" * 20_000,
        "starters": ["名" * 200] * 6,
        "model": "m" * 200,
    }
    data = saved(setup, mia, build(setup, mia, **longest)).content
    assert send(setup, mia, data, "/look")["assistant"] == longest


# -----------------------------------------------------------------------------
# Who may
# -----------------------------------------------------------------------------
def test_only_for_people_and_only_what_they_see(setup, bao, mia, max_):
    private = build(setup, mia)
    saved(setup, max_, private, status=404)
    data = saved(setup, mia, private).content
    for headers in ({}, test_assistants.SERVICE):
        for what in ("/look", ""):
            r = setup.client.post(
                f"/studio/assistants/from-file{what}", headers=headers, content=data
            )
            assert r.status_code in (401, 403)


def test_the_administrator_turns_the_files_off(setup, bao, mia):
    one = build(setup, mia)
    data = saved(setup, mia, one).content
    admin = {**test_assistants.SERVICE}
    r = setup.client.put("/settings/assistants.files", headers=admin, json={"value": 0})
    assert r.status_code == 200, r.text
    assert "turned these files off" in saved(setup, mia, one, status=403).json()["detail"]  # fmt: skip
    for what in ("/look", ""):
        send(setup, mia, data, what, status=403)


def test_without_the_key_nothing_is_saved_and_files_still_open(setup, bao, mia):
    one = build(setup, mia)
    data = saved(setup, mia, one).content
    bao.away = True
    assert "can't be reached" in saved(setup, mia, one, status=503).json()["detail"]
    packages.configure(None)
    assert "no key" in saved(setup, mia, one, status=503).json()["detail"]
    assert send(setup, mia, data)["version"] == 1
    actions = rows(setup.dsn, "SELECT action FROM nettrades_assistant_change ORDER BY id")  # fmt: skip
    assert [a for (a,) in actions] == ["create", "save_as_file", "add_from_file"]
