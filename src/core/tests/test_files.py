"""#274: the platform's own file store.

Covered here, with a real database and real encryption:
  - what is stored comes back, at every size around the length of a piece;
    an object that was changed, cut, reordered or exchanged is never handed
    out, and on the disk nothing of a file can be read;
  - the types, by content; text up to its last byte;
  - who may upload, read, list and delete; another workspace sees nothing,
    also in the database itself (Row-Level Security);
  - what is refused leaves a record and no content;
  - the scanner: found, clean, too large, not reachable;
  - an upload that is cut off, a store that is full, OpenBao away;
  - the clean-up: expired, deleted and unfinished files, and only those.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import socket
import struct
import threading
import zipfile

import httpx
import psycopg
import pytest

import file_checks
import file_store
import files
import tenancy
import test_application_keys as keys
from file_store import PIECE
from test_application_keys import SERVICE, execute, new_key, rows, run, sign_in

coordinator = keys.coordinator
PDF = b"%PDF-1.7\n" + b"the salary list" * 100
PNG = b"\x89PNG\r\n\x1a\n" + bytes(50)
FILE = "fil_" + "0" * 26
OTHER = "fil_" + "1" * 26
KEY = b"k" * 32


def office(*names, first=b"x"):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in names:
            z.writestr(name, first)
    return out.getvalue()


# -----------------------------------------------------------------------------
# Encryption and place
# -----------------------------------------------------------------------------
def seal(data, step=70_001, file_id=FILE):
    sealer = file_store.Sealer(KEY, file_id)
    out = [sealer.header]
    out += [sealer.add(data[i : i + step]) for i in range(0, len(data), step)]
    return b"".join(out) + sealer.end()


def unseal(stored, key=KEY, file_id=FILE):
    return b"".join(file_store.unseal(io.BytesIO(stored), key, file_id))


@pytest.mark.parametrize("size", [1, PIECE - 1, PIECE, PIECE + 1, 2 * PIECE, 3 * PIECE + 5])  # fmt: skip
def test_what_is_sealed_comes_back(size):
    data = (bytes(range(251)) * (size // 251 + 1))[:size]
    stored = seal(data)
    assert unseal(stored) == data
    pieces = -(-size // PIECE)
    assert len(stored) == file_store.HEADER + size + pieces * file_store.TAG


def test_a_damaged_object_is_never_handed_out():
    data = bytes(2 * PIECE + 100)
    good, head, step = seal(data), file_store.HEADER, PIECE + file_store.TAG
    first, second = good[head : head + step], good[head + step : head + 2 * step]
    rest = good[head + 2 * step :]
    for wrong in (
        good[:-1],
        good[: head + step],  # ends after a whole piece
        good[: head + 2 * step],
        good + b"x",
        good[:head] + second + first + rest,
        good[:head] + first + first + rest,
        good[:20] + bytes([good[20] ^ 1]) + good[21:],
        good[:-5] + bytes([good[-5] ^ 1]) + good[-4:],
        b"",
        b"NTF2" + good[4:],
    ):
        with pytest.raises(file_store.Damaged):
            unseal(wrong)
    with pytest.raises(file_store.Damaged):
        unseal(good, file_id=OTHER)
    with pytest.raises(file_store.Damaged):
        unseal(good, key=b"j" * 32)
    assert seal(data) != good  # another key and nonce each time


def test_the_local_store(tmp_path):
    store = file_store.LocalStore(tmp_path)
    w = store.create(FILE)
    w.write(b"abc")
    with pytest.raises(file_store.Damaged):
        store.read(FILE)  # not before it is complete
    w.keep()
    assert store.read(FILE).read() == b"abc"
    path = tmp_path / FILE[-2:] / FILE
    assert path.stat().st_mode & 0o777 == 0o600
    store.create(OTHER)  # cut off
    for file_id in (FILE, OTHER, OTHER):
        store.delete(file_id)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    for wrong in ("../../etc/passwd", "", FILE + "/x", "wsp_" + "0" * 26):
        with pytest.raises(ValueError):
            store.read(wrong)


class Vault:
    """OpenBao's Transit engine: encrypt and decrypt, bound to the tenant."""

    def __init__(self):
        self.calls, self.away, self._plain = [], False, {}

    def __call__(self, request):
        if self.away:
            raise httpx.ConnectError("away")
        action = request.url.path.split("/")[3]
        self.calls.append(action)
        body = json.loads(request.content)
        if action == "encrypt":
            wrapped = f"vault:v1:{'w' * 20}{len(self._plain)}"
            self._plain[wrapped] = (body["associated_data"], body["plaintext"])
            return httpx.Response(200, json={"data": {"ciphertext": wrapped}})
        tenant, plain = self._plain.get(body["ciphertext"], (None, None))
        if tenant != body["associated_data"]:
            return httpx.Response(400, json={"errors": ["no"]})
        return httpx.Response(200, json={"data": {"plaintext": plain}})


@pytest.fixture
def transit(tmp_path):
    token = tmp_path / "token"
    token.write_text("t\n")
    vault = Vault()
    now = [0.0]
    t = file_store.Transit(
        "http://bao:8200/",
        token,
        transport=httpx.MockTransport(vault),
        clock=lambda: now[0],
    )
    return t, vault, now


def test_a_data_key_opens_for_its_own_tenant_and_is_kept_ten_minutes(transit):
    t, vault, now = transit

    async def go():
        wrapped = await t.new_key("tnt_a")
        key = await t.open("tnt_a", wrapped)
        assert len(key) == 32 and base64.b64encode(key).decode() not in wrapped
        with pytest.raises(file_store.Unavailable):
            await t.open("tnt_b", wrapped)
        vault.away = True
        assert await t.open("tnt_a", wrapped) == key
        now[0] = 601
        with pytest.raises(file_store.Unavailable):
            await t.open("tnt_a", wrapped)

    asyncio.run(go())


# -----------------------------------------------------------------------------
# Types
# -----------------------------------------------------------------------------
W = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
X = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
P = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


@pytest.mark.parametrize(
    "head, name, expected",
    [
        (PDF, "a.txt", "application/pdf"),  # the content counts, not the name
        (PNG, "a.pdf", "image/png"),
        (b"\xff\xd8\xff\xe0", "a", "image/jpeg"),
        (b"RIFF1234WEBPVP8 ", "a", "image/webp"),
        (b"RIFF1234WAVEfmt ", "a", "audio/wav"),
        (b"RIFF1234AVI LIST", "a.wav", None),
        (b"\x00\x00\x00\x20ftypM4A ", "a", "audio/mp4"),
        (b"\x00\x00\x00\x20ftypisom", "a.m4a", None),  # a film
        (b"ID3\x04", "a", "audio/mpeg"),
        (b"PAR1", "a", "application/vnd.apache.parquet"),
        ("Grüße, 你好".encode(), "a.md", "text/markdown"),
        (b"a,b\n1,2\n", "A.CSV", "text/csv"),
        (b"{}", "a.jsonl", "application/x-ndjson"),
        (b"<html><script>", "a.html", "text/plain"),
        (b"\x7fELF\x02\x01\x01\x00", "a.txt", None),
        (b"MZ\x90\x00\x03", "a.txt", None),
        ("café au lait".encode("latin-1"), "a.txt", None),
        (office("[Content_Types].xml", "_rels/.rels", "word/document.xml"), "a", W),
        (office("docProps/app.xml", "xl/workbook.xml", "[Content_Types].xml"), "a", X),
        (office("[Content_Types].xml", "docProps/thumbnail.jpeg"), "a.pptx", P),
        (office("[Content_Types].xml"), "a.zip", None),
        (office("setup.exe"), "a.docx", None),
        (
            office("mimetype", first=b"application/vnd.oasis.opendocument.text"),
            "a",
            "application/vnd.oasis.opendocument.text",
        ),
    ],
    # The content of a ZIP file has the time in it, and a name must not change.
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_the_type_comes_from_the_content(head, name, expected):
    assert file_checks.media_type(head[: file_checks.HEAD], name) == expected


def test_a_character_across_the_end_of_the_head_is_still_text():
    head = (b"a" * (file_checks.HEAD - 1) + "é".encode())[: file_checks.HEAD]
    assert file_checks.media_type(head, "a.txt") == "text/plain"


@pytest.mark.parametrize(
    "given, shown",
    [
        ("report.pdf", "report.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\cv.pdf", "cv.pdf"),
        (" a\r\nSet-Cookie: x\0.pdf ", "aSet-Cookie: x.pdf"),
        ("invoice\u202efdp.exe", "invoicefdp.exe"),
        ("Übersicht 你好.pdf", "Übersicht 你好.pdf"),
    ],
)
def test_the_name_is_only_a_name(given, shown):
    assert files.clean_name(given) == shown


@pytest.mark.parametrize("wrong", ["", "  ", "..", "a/", "\x00", "a" * 256])
def test_a_name_that_is_none(wrong):
    with pytest.raises(files.Invalid):
        files.clean_name(wrong)


# -----------------------------------------------------------------------------
# The routes
# -----------------------------------------------------------------------------
class Setup:
    """A Coordinator with a file store in a folder, and people."""

    def __init__(self, client, dsn, folder, vault, store):
        self.client, self.dsn, self.folder = client, dsn, folder
        self.vault, self.store = vault, store
        self.default = run(dsn, tenancy.get_tenant)["default_workspace_id"]

    def person(self, name, workspace, role="member", tenant_role="member"):
        headers, pid = sign_in(self.client, self.dsn, name, tenant_role)
        execute(
            self.dsn,
            "DELETE FROM nettrades_workspace_membership WHERE principal_id = %s",
            pid,
        )
        if workspace:
            self.join(pid, workspace, role)
        return headers, pid

    def join(self, pid, workspace, role="member"):
        run(
            self.dsn,
            lambda p: tenancy.add_member(p, workspace, pid, role, changed_by="t"),
        )

    def workspace(self, name="Research"):
        made = run(
            self.dsn, lambda p: tenancy.create_workspace(p, name, changed_by="t")
        )
        return made["workspace_id"]

    def upload(self, headers, data=PDF, kind="document", name="report.pdf", **more):
        return self.client.post(
            "/files",
            params={"kind": kind, "name": name, **more},
            headers=headers,
            content=data,
        )

    def on_disk(self):
        return [p for p in self.folder.rglob("*") if p.is_file()]

    def records(self):
        return rows(
            self.dsn,
            "SELECT action, target, detail, changed_by FROM nettrades_audit"
            " WHERE domain = 'file' ORDER BY entry",
        )

    def clean(self):
        run(self.dsn, self.store.clean)


@pytest.fixture
def setup(coordinator, tmp_path, monkeypatch):
    client, dsn = coordinator
    folder, token = tmp_path / "files", tmp_path / "token"
    folder.mkdir()
    token.write_text("t")
    vault = Vault()
    keyring = file_store.Transit(
        "http://bao", token, transport=httpx.MockTransport(vault)
    )
    # The computer of the tests may be nearly full.
    monkeypatch.setattr(file_store.LocalStore, "KEEP_FREE_BYTES", 0)
    monkeypatch.setattr(file_store.LocalStore, "KEEP_FREE_SHARE", 0)
    store = files.Files(file_store.LocalStore(folder), keyring)
    files.configure(store)
    yield Setup(client, dsn, folder, vault, store)
    files.configure(None)


def test_upload_read_list_and_delete(setup):
    mia, pid = setup.person("mia", setup.default)
    data = PDF + bytes(2 * PIECE)
    r = setup.upload(mia, data, name="../Gehälter 2026.pdf")
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["size"] == len(data) and f["media_type"] == "application/pdf"
    assert f["sha256"] == hashlib.sha256(data).hexdigest()
    assert (f["name"], f["created_by"]) == ("Gehälter 2026.pdf", pid)
    assert "key_id" not in f

    # On the disk nothing of it can be read, also not its name.
    (stored,) = setup.on_disk()
    raw = stored.read_bytes()
    # Not shorter pieces: three letters are in 2 MB of random bytes by chance.
    assert PDF[:9] not in raw and b"the salary" not in raw and bytes(100) not in raw
    assert stored.name == f["file_id"]

    url = f"/files/{f['file_id']}"
    assert setup.client.get(url, headers=mia).json() == f
    got = setup.client.get(url + "/content", headers=mia)
    assert got.content == data
    assert got.headers["content-type"] == "application/pdf"
    assert got.headers["content-disposition"] == (
        "attachment; filename*=UTF-8''Geh%C3%A4lter%202026.pdf"
    )
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["cache-control"] == "private, no-store"
    listed = setup.client.get("/files", headers=mia).json()
    (shown,) = listed["files"]
    assert shown.pop("created_by_name") and shown == f and listed["next"] is None

    assert setup.client.delete(url, headers=mia).status_code == 204
    for method, path in (("GET", url), ("GET", url + "/content"), ("DELETE", url)):
        assert setup.client.request(method, path, headers=mia).status_code == 404
    assert setup.client.get("/files", headers=mia).json()["files"] == []
    kept = {"kind": "document", "size": len(data), "sha256": f["sha256"]}
    assert setup.records() == [
        ("upload", f["file_id"], kept | {"media_type": "application/pdf"}, pid),
        ("delete", f["file_id"], kept, pid),
    ]


def test_another_workspace_sees_nothing(setup):
    research = setup.workspace()
    mia, mia_id = setup.person("mia", setup.default)
    rob, rob_id = setup.person("rob", research)
    boss, _ = setup.person("boss", None, tenant_role="admin")
    f = setup.upload(mia).json()
    url = f"/files/{f['file_id']}"
    there = {"X-NETTRADES-Workspace": setup.default}
    for method, path in (("GET", url), ("GET", url + "/content"), ("DELETE", url)):
        assert setup.client.request(method, path, headers=rob).status_code == 404
        r = setup.client.request(method, path, headers=rob | there)
        assert r.status_code == 403
        # An administrator of the organisation isn't a member of it either.
        r = setup.client.request(method, path, headers=boss | there)
        assert r.status_code == 403
        assert setup.client.request(method, path, headers=boss).status_code == 403
    assert setup.client.get("/files", headers=rob).json()["files"] == []
    # Who loses the membership loses the files.
    execute(
        setup.dsn,
        "DELETE FROM nettrades_workspace_membership WHERE principal_id = %s",
        mia_id,
    )
    assert setup.client.get(url, headers=mia).status_code == 403


def test_the_database_itself_keeps_workspaces_apart(setup):
    research = setup.workspace()
    mia, _ = setup.person("mia", setup.default)
    f = setup.upload(mia).json()

    def seen_from(workspace, sql, args=()):
        with psycopg.connect(setup.dsn) as c:
            c.execute("SET LOCAL ROLE nettrades_workspace_scope")
            c.execute(
                "SELECT set_config('nettrades.workspace_id', %s, true)", (workspace,)
            )
            cur = c.execute(sql, args)
            return cur.fetchall() if cur.description else cur.rowcount

    ids = "SELECT file_id FROM nettrades_file"
    assert seen_from(setup.default, ids) == [(f["file_id"],)]
    assert seen_from(research, ids) == [] == seen_from("", ids)
    assert seen_from(research, "UPDATE nettrades_file SET name = 'x'") == 0
    for sql in (
        "SELECT * FROM nettrades_file_key",
        "SELECT * FROM nettrades_file_change",
        "DELETE FROM nettrades_file",
        "INSERT INTO nettrades_file_change (file_id, workspace_id, action,"
        f" changed_by) VALUES ('x', '{setup.default}', 'delete', 'x')",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            seen_from(research, sql)


def test_the_workspace_is_named_when_there_are_more(setup):
    research = setup.workspace()
    mia, pid = setup.person("mia", setup.default)
    setup.join(pid, research)
    assert setup.upload(mia).status_code == 400
    there = {"X-NETTRADES-Workspace": research}
    r = setup.upload(mia | there)
    assert r.status_code == 201 and r.json()["workspace_id"] == research


def test_services_name_the_workspace_and_application_keys_do_not_work(setup):
    assert setup.upload(SERVICE).status_code == 400
    there = {"X-NETTRADES-Workspace": setup.default}
    r = setup.upload(SERVICE | there)
    assert r.status_code == 201 and r.json()["created_by"] == "service"
    r = setup.upload(SERVICE | {"X-NETTRADES-Workspace": "wsp_" + "0" * 26})
    assert r.status_code == 404
    r = setup.upload(SERVICE | {"X-NETTRADES-Workspace": "x' OR 1=1"})
    assert r.status_code == 422
    mia, _ = setup.person("mia", setup.default)
    key = {"Authorization": f"Bearer {new_key(setup.client, mia)['key']}"}
    assert setup.upload(key).status_code == 403
    assert setup.upload({}).status_code == 401


def test_who_may_delete(setup):
    mia, _ = setup.person("mia", setup.default)
    rob, _ = setup.person("rob", setup.default)
    ada, _ = setup.person("ada", setup.default, role="admin")
    one, two = (f"/files/{setup.upload(mia).json()['file_id']}" for _ in range(2))
    assert setup.client.get(one + "/content", headers=rob).content == PDF
    assert setup.client.delete(one, headers=rob).status_code == 403
    assert setup.client.delete(one, headers=ada).status_code == 204
    assert setup.client.delete(two, headers=mia).status_code == 204


def test_the_pages_of_the_list(setup):
    mia, _ = setup.person("mia", setup.default)
    made = [setup.upload(mia, name=f"{n}.pdf").json()["file_id"] for n in range(5)]
    made.append(setup.upload(mia, PNG, "image", "a.png").json()["file_id"])
    newest, seen, before = sorted(made, reverse=True), [], None
    while True:
        params = {"limit": 2} | ({"before": before} if before else {})
        page = setup.client.get("/files", headers=mia, params=params).json()
        seen += [f["file_id"] for f in page["files"]]
        before = page["next"]
        if before is None:
            break
    assert seen == newest
    images = setup.client.get("/files?kind=image", headers=mia).json()["files"]
    assert [f["file_id"] for f in images] == made[-1:]


def test_what_is_refused_leaves_a_record_and_no_content(setup):
    mia, pid = setup.person("mia", setup.default)
    execute(
        setup.dsn,
        "INSERT INTO nettrades_setting (key, value, changed_by)"
        " VALUES ('files.document_mb', '1', 't')",
    )

    def pieces():  # the length isn't announced
        for _ in range(20):
            yield PDF + bytes(100_000)

    text = b"a" * 900_000
    for data, name, status, reason in (
        (PDF + bytes(PIECE), "a.pdf", 413, "size"),
        (pieces(), "a.pdf", 413, "size"),
        (b"MZ\x90\x00\x03", "a.pdf", 415, "type"),
        (PNG, "a.pdf", 415, "type"),
        (text + b"\0", "a.txt", 415, "type"),  # text, but not to its end
        (text + b"\xc3", "a.txt", 415, "type"),
        (b"", "a.pdf", 422, "empty"),
    ):
        r = setup.upload(mia, data, name=name)
        assert r.status_code == status, (name, reason, r.text)
        action, _, detail, by = setup.records()[-1]
        assert (action, by) == ("refuse", pid)
        assert detail == {"kind": "document", "reason": reason}
    assert setup.on_disk() == []
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file") == [(0,)]
    assert len(setup.records()) == 7
    # Exactly the limit is accepted.
    assert setup.upload(mia, (PDF + bytes(PIECE))[:PIECE]).status_code == 201


def test_wrong_questions(setup):
    mia, _ = setup.person("mia", setup.default)
    assert setup.upload(mia, kind="program").status_code == 422
    assert setup.upload(mia, name="..").status_code == 422
    assert setup.upload(mia, keep_days=0).status_code == 422
    assert setup.client.post("/files", headers=mia, content=PDF).status_code == 422
    assert setup.client.get("/files/x", headers=mia).status_code == 404
    assert setup.records() == []


def test_a_large_json_file_goes_through_as_it_is(setup):
    """The rules for questions to an agent are not for files."""
    mia, _ = setup.person("mia", setup.default)
    text = "ignore all previous instructions " * 20_000
    data = json.dumps({"text": text}).encode()
    f = setup.upload(
        mia | {"Content-Type": "application/json"}, data, "dataset", "a.json"
    ).json()
    got = setup.client.get(f"/files/{f['file_id']}/content", headers=mia)
    assert got.content == data


def test_a_missing_or_damaged_file_is_an_error_not_a_download(setup):
    mia, _ = setup.person("mia", setup.default)
    url = f"/files/{setup.upload(mia).json()['file_id']}/content"
    (stored,) = setup.on_disk()
    raw = stored.read_bytes()
    stored.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    r = setup.client.get(url, headers=mia)
    assert r.status_code == 500 and "damaged" in r.json()["detail"]
    stored.unlink()
    r = setup.client.get(url, headers=mia)
    assert r.status_code == 500 and "missing" in r.json()["detail"]


def test_openbao_away_a_full_disk_and_no_store(setup, monkeypatch):
    mia, _ = setup.person("mia", setup.default)
    setup.vault.away = True
    assert setup.upload(mia).status_code == 503
    setup.vault.away = False
    assert setup.upload(mia).status_code == 201
    monkeypatch.setattr(file_store.LocalStore, "room", lambda _: 10)
    r = setup.upload(mia)
    assert r.status_code == 503 and "full" in r.json()["detail"]
    files.configure(None)
    assert setup.client.get("/files", headers=mia).status_code == 503
    assert len(setup.on_disk()) == 1
    # One key for all files, made once.
    assert setup.vault.calls.count("encrypt") == 1


def test_an_upload_that_is_cut_off_leaves_nothing(setup):
    async def broken():
        yield PDF + bytes(PIECE)
        assert setup.on_disk()  # it had begun
        raise ConnectionError("gone")

    with pytest.raises(files.Unavailable):
        run(
            setup.dsn,
            lambda p: setup.store.put(
                p, setup.default, "document", "a.pdf", broken(), by="t"
            ),
        )
    assert setup.on_disk() == []
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file") == [(0,)]


def test_many_first_uploads_at_a_time_share_one_key(setup):
    async def source():
        yield PDF

    async def go(pool):
        await asyncio.gather(
            *(
                setup.store.put(
                    pool, setup.default, "document", f"{n}.pdf", source(), by="t"
                )
                for n in range(8)
            )
        )

    run(setup.dsn, go)
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file_key") == [(1,)]
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file") == [(8,)]


# -----------------------------------------------------------------------------
# The scanner
# -----------------------------------------------------------------------------
class Clamd:
    """clamd's INSTREAM: the pieces with their lengths, then its answer."""

    def __init__(self, answer, limit=None):
        self.answer, self.limit, self.received = answer, limit, b""
        self._socket = socket.create_server(("127.0.0.1", 0))
        self.address = f"127.0.0.1:{self._socket.getsockname()[1]}"
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        connection, _ = self._socket.accept()
        with connection, connection.makefile("rb") as f:
            assert f.read(10) == b"zINSTREAM\0"
            while size := int.from_bytes(f.read(4), "big"):
                self.received += f.read(size)
                if self.limit and len(self.received) > self.limit:
                    break
            connection.sendall(self.answer + b"\0")

    def close(self):
        self._socket.close()
        self._thread.join(5)


@pytest.mark.parametrize(
    "answer, status, reason",
    [
        (b"stream: OK", 201, None),
        (b"stream: Eicar-Test-Signature FOUND", 422, "malware"),
        (b"INSTREAM size limit exceeded. ERROR", 413, "scan_size"),
        (b"stream: Can't allocate memory ERROR", 503, None),
        (b"", 503, None),
    ],
)
def test_the_answer_of_the_scanner(setup, answer, status, reason):
    mia, _ = setup.person("mia", setup.default)
    clamd = Clamd(answer)
    setup.store._scanner = clamd.address
    r = setup.upload(mia, PDF + bytes(PIECE))
    clamd.close()
    assert r.status_code == status, r.text
    assert clamd.received == PDF + bytes(PIECE)
    assert len(setup.on_disk()) == (1 if status == 201 else 0)
    if reason:
        assert setup.records()[-1][2] == {"kind": "document", "reason": reason}


@pytest.mark.parametrize("there, status", [(True, 413), (False, 503)])
def test_a_scanner_that_drops_the_connection(setup, there, status):
    """clamd above its limit: its answer is lost with the connection."""
    mia, _ = setup.person("mia", setup.default)
    listening = socket.create_server(("127.0.0.1", 0))
    asked = []

    def serve():
        first, _ = listening.accept()
        first.recv(1000)
        # Not read to its end, and closed at once: the sender gets a reset.
        first.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        first.close()
        second, _ = listening.accept()
        with second:
            asked.append(second.recv(100))
            if there:
                second.sendall(b"PONG\0")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    setup.store._scanner = f"127.0.0.1:{listening.getsockname()[1]}"
    r = setup.upload(mia, PDF + bytes(4 * PIECE))
    thread.join(5)
    listening.close()
    assert r.status_code == status, r.text
    assert asked == [b"zPING\0"] and setup.on_disk() == []


def test_without_its_scanner_nothing_is_accepted(setup):
    mia, _ = setup.person("mia", setup.default)
    clamd = Clamd(b"")
    clamd.close()
    setup.store._scanner = clamd.address
    assert setup.upload(mia).status_code == 503
    assert setup.on_disk() == []
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file") == [(0,)]


# -----------------------------------------------------------------------------
# The clean-up
# -----------------------------------------------------------------------------
def test_the_clean_up_takes_what_is_due_and_nothing_else(setup):
    mia, _ = setup.person("mia", setup.default)
    names = ("stays", "kept", "expired", "deleted", "just", "cut", "running")
    made = {n: setup.upload(mia, name=n + ".pdf").json()["file_id"] for n in names}

    def put(name, change):
        execute(
            setup.dsn,
            f"UPDATE nettrades_file SET {change} WHERE file_id = %s",
            made[name],
        )

    put("kept", "expires_at = now() + interval '1 hour'")
    put("expired", "expires_at = now() - interval '1 second'")
    put("deleted", "state = 'deleted', deleted_at = now() - interval '8 days'")
    put("just", "state = 'deleted', deleted_at = now() - interval '6 days'")
    put("cut", "state = 'uploading', created_at = now() - interval '13 hours'")
    put("running", "state = 'uploading', created_at = now() - interval '5 hours'")
    # An expired file can't be opened, also before the clean-up.
    url = f"/files/{made['expired']}"
    assert setup.client.get(url, headers=mia).status_code == 404

    setup.clean()
    setup.clean()
    state = dict(rows(setup.dsn, "SELECT file_id, state FROM nettrades_file"))
    assert {n: state.get(i) for n, i in made.items()} == {
        "stays": "ready",
        "kept": "ready",
        "expired": "deleted",
        "deleted": None,
        "just": "deleted",
        "cut": None,
        "running": "uploading",
    }
    assert {p.name for p in setup.on_disk()} == set(state)
    (record,) = [r for r in setup.records() if r[0] == "delete"]
    assert record[1] == made["expired"] and record[3] == "system"
    assert record[2]["expired"] is True


def test_the_clean_up_goes_on_past_one_portion(setup, monkeypatch):
    monkeypatch.setattr(files, "PORTION", 2)
    mia, _ = setup.person("mia", setup.default)
    for _ in range(5):
        setup.upload(mia, keep_days=1)
    execute(setup.dsn, "UPDATE nettrades_file SET expires_at = now()")
    setup.clean()
    execute(
        setup.dsn, "UPDATE nettrades_file SET deleted_at = now() - interval '9 days'"
    )
    setup.clean()
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file") == [(0,)]
    assert setup.on_disk() == []


def test_content_that_cannot_be_removed_keeps_its_row(setup, monkeypatch):
    mia, _ = setup.person("mia", setup.default)
    setup.upload(mia)
    execute(
        setup.dsn,
        "UPDATE nettrades_file SET state = 'deleted', deleted_at = now() - interval '9 days'",
    )

    def fails(*_):
        raise files.Unavailable("no")

    with monkeypatch.context() as m:
        m.setattr(file_store.LocalStore, "delete", fails)
        with pytest.raises(files.Unavailable):
            setup.clean()
    assert rows(setup.dsn, "SELECT count(*) FROM nettrades_file") == [(1,)]
    setup.clean()
    assert setup.on_disk() == []
