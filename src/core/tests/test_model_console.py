"""#617: the server's side of the page with the models, scripts/model-console.py.

It runs on a folder of its own with a real database, and a site on this computer
stands in for Hugging Face and ModelScope. Its way to the Coordinator is a call
instead of a container, except in the last test. Tested here:
  - a model gets its name only when it is whole and its checksum is right;
  - a download goes on where it was: after a pause, a lost connection, a restart;
  - the second site is asked when the first one fails;
  - a file that somebody put there is found, checked, and never written over;
  - a search finds models outside the catalogue, and one of them is downloaded
    at its commit, with the checksum that the site says.
"""

from __future__ import annotations

import fcntl
import hashlib
import importlib.util
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

import model_store
from conftest import REPO
from test_application_keys import infra, run

__all__ = ["infra"]  # the fixture
CORE = Path(model_store.__file__).parent
WEIGHTS = bytes(range(256)) * 4096 * 5  # five times what is read at once
SHA = hashlib.sha256(WEIGHTS).hexdigest()
FILE = "Small-Q4_K_M.gguf"
MODEL = {
    "id": "small",
    "name": "Small",
    "quant": "Q4_K_M",
    "maker": "Example",
    "licence": "Apache-2.0",
    "about": "",
    "recommended": True,
    "repo": "example/Small-GGUF",
    "filename": FILE,
    "commits": {"huggingface": "a" * 40, "modelscope": "b" * 40},
    "sha256": SHA,
    "approx_size_bytes": len(WEIGHTS),
}


SOUND = bytes(range(255, -1, -1)) * 4096  # the projector of a speech model


def speech_model(name, **commits):
    def file(kind, content):
        digest = hashlib.sha256(content).hexdigest()
        return {"filename": f"{kind}.gguf", "bytes": len(content), "sha256": digest}

    return {
        "id": name,
        "name": name.title(),
        "maker": "Example",
        "licence": "Apache-2.0",
        "languages": "English",
        "about": "",
        "repo": f"example/{name}",
        "commits": commits,
        "model": file("model", WEIGHTS),
        "projector": file("projector", SOUND),
    }


SPEECH = [
    speech_model("old", huggingface="c" * 40),
    speech_model("new", huggingface="d" * 40, modelscope="e" * 40),
]


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        at = self.server.at
        if self.path.startswith("/api/"):
            return self.says(at)
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        at.asked.append((self.path.split("/")[1], start))
        if self.path.split("/")[1] in at.down:
            return self.send_error(503)
        whole = SOUND if self.path.endswith("projector.gguf") else WEIGHTS
        whole = at.sends if at.sends is not None else whole
        start = start if at.ranges else 0
        self.send_response(206 if start else 200)
        if start:
            size = len(whole)
            self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
        self.send_header("Content-Length", str(len(whole) - start))
        self.end_headers()
        body = whole[start:]
        if at.breaks:  # the line is lost in the middle
            body = body[: at.breaks.pop(0)]
        half = len(body) // 2
        try:
            self.wfile.write(body[:half])
            while at.holds and not at.goes_on.wait(0.01) and half < len(body):
                self.wfile.write(body[half : half + 1])  # a very slow line
                half += 1
            self.wfile.write(body[half:])
        except OSError:
            pass  # nobody listens any more
        self.close_connection = True

    def says(self, at):
        """The part of Hugging Face that answers questions."""
        at.questions.append(self.path)
        status, answer = at.answers.get(self.path.split("?")[0], (404, {}))
        body = json.dumps(answer).encode()
        self.send_response(status)
        if status == 307:
            self.send_header("Location", f"http://127.0.0.1:{at.port}/api/models")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@pytest.fixture
def site():
    web = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    web.at = SimpleNamespace(
        asked=[],
        questions=[],
        answers={},
        down=set(),
        sends=None,
        ranges=True,
        breaks=[],
        holds=False,
        goes_on=threading.Event(),
        port=web.server_port,
    )
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield web.at
    web.at.goes_on.set()
    web.shutdown()


class Server:
    def __init__(self, folder: Path, dsn: str, site):
        self.dsn, self.site = dsn, site
        self.root, self.home = folder / "nettrades", folder / "home"
        self.models = self.root / "deploy/docker/dynamo-data/models"
        for made in ("scripts", "launcher"):
            (self.root / made).mkdir(parents=True)
        self.models.mkdir(parents=True)
        self.catalogue = self.root / "launcher" / "model-catalog.json"
        self.catalogue.write_text(json.dumps([MODEL]))
        docker = self.root / "deploy/docker"
        (docker / "speech-models.json").write_text(json.dumps(SPEECH))
        real = REPO / "deploy/docker/catalogue.json"
        (docker / "catalogue.json").write_text(real.read_text())
        self.env = docker / ".env"
        self.env.write_text("COMPOSE_PROFILES=models,speech\n")
        self.installer = self.root / "scripts/nettrades-setup.sh"
        self.installer.write_text("")
        # What Docker is asked for, with the speech model that .env has then.
        self.docker, self.broken = folder / "docker.log", folder / "broken"
        (self.root / "scripts/compose.sh").write_text(
            f"""model=$(sed -n 's/^ASR_MODEL_FILE=//p' "{self.env}")
echo "$model: $*" >> "{self.docker}"
[ ! -f "{self.broken}" ] || [ "$model" != new/model.gguf ]
"""
        )
        self.away = False
        self.restart()

    def restart(self):
        """The program as the timer starts it: it knows only what is on disk."""
        path = REPO / "scripts" / "model-console.py"
        spec = importlib.util.spec_from_file_location("model_console_script", path)
        m = self.program = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(path.parent))
        try:
            spec.loader.exec_module(m)
        finally:
            sys.path.remove(str(path.parent))
            del sys.modules["modules"]  # the next one gets one of its own
        m.ROOT = m.modules.ROOT = self.root
        m.modules.FILES = self.root / "deploy/docker"
        m.MODELS, m.CATALOGUE = self.models, self.catalogue
        m.BUSY_SECONDS = 0.05
        m.STATE = self.home / ".nettrades" / "model-console"
        base = f"http://127.0.0.1:{self.site.port}"
        end = "/{repo}/{commit}/{filename}"
        m.SITES = tuple((s, f"{base}/{s}{end}") for s, _ in m.SITES)
        m.VISIT_SECONDS, m.TRIES, m.KEEP_FREE = 0.05, 1, 0
        m.API, m.STAY_SECONDS, m.STAY_VISIT_SECONDS = f"{base}/api/models", 0, 0.05
        m.ask = self.ask

    def ask(self, said):
        if self.away:
            raise RuntimeError("it is away")
        raw = model_store.read_report(json.dumps(said).encode())
        return run(self.dsn, lambda p: model_store.exchange(p, raw))

    def come(self, returns=0):
        before = sys.argv
        sys.argv = ["model-console.py"]
        try:
            assert self.program.main() == returns
        finally:
            sys.argv = before
        return self.look()

    def order(self, what, model=None, words=None):
        more = {"model": model, "words": words, "changed_by": "ada"}
        run(self.dsn, lambda p: model_store.ask(p, what, **more))

    def look(self):
        return run(self.dsn, model_store.overview)

    @property
    def there(self):
        return {m["file"]: m for m in self.look()["report"]["models"]}


@pytest.fixture
def server(tmp_path, infra, site):
    made = Server(tmp_path, infra, site)
    made.come()
    return made


def test_a_model_is_downloaded_and_checked(server, site):
    assert server.look()["report"]["catalogue"][0]["file"] == FILE
    server.order("get", "small")
    seen = server.come()
    assert seen["result"]["ok"] and seen["asked"] is None
    assert seen["report"]["download"] is None
    assert (server.models / FILE).read_bytes() == WEIGHTS
    assert server.there[FILE]["sha256"] == SHA
    assert site.asked == [("huggingface", 0)]
    assert [f.name for f in server.models.iterdir()] == [FILE]


def test_it_goes_on_after_a_lost_line_and_with_the_other_site(server, site):
    server.program.TRIES = 5
    site.breaks = [2_000_000, 1_500_000]
    server.order("get", "small")
    server.come()
    assert (server.models / FILE).read_bytes() == WEIGHTS
    assert site.asked[0] == ("huggingface", 0)
    assert all(start > 0 for _, start in site.asked[1:])
    (server.models / FILE).unlink()
    server.come()
    site.asked.clear()
    site.down = {"huggingface"}
    server.order("get", "small")
    server.come()
    assert [s for s, _ in site.asked] == ["huggingface", "modelscope"]
    assert server.there[FILE]["sha256"] == SHA


def visits(server, *steps):
    """What happens at the visits of one run, one step for each."""
    ask, left = server.ask, list(steps)

    def asks(said):
        answer, going = ask(said), said["download"]
        if left and going and going["bytes"] > 0:
            left.pop(0)(going)
        return answer

    server.program.ask = asks


def test_a_pause_keeps_what_is_there(server, site):
    site.holds = True

    def pause(going):
        assert going["state"] == "runs" and going["size"] == len(WEIGHTS)
        server.order("pause")

    visits(server, pause)
    server.order("get", "small")
    now = server.come()["report"]["download"]
    assert now["state"] == "paused" and 0 < now["bytes"] < len(WEIGHTS)
    assert server.there == {}
    site.holds = False
    # It stays so, also over a restart, until somebody says go on.
    site.asked.clear()
    server.restart()
    server.come()
    assert site.asked == []
    server.order("go_on")
    assert server.come()["report"]["download"] is None
    assert [start for _, start in site.asked] == [now["bytes"]]
    assert (server.models / FILE).read_bytes() == WEIGHTS


@pytest.mark.parametrize("what", ["pause", "cancel"])
def test_an_order_that_comes_too_late(server, what):
    """The model became complete between the order and the visit."""
    m = server.program
    m._keep("download.json", {"model": "small"})
    work = m.Download(*m.files_of("small"))
    work.start()
    work.join()
    assert m.do({"id": "1", "what": what}, work)["code"] == "complete"
    m.ended(work)
    assert m.report()["download"] is None
    assert (server.models / FILE).read_bytes() == WEIGHTS


def test_it_goes_on_by_itself_after_the_server_was_off(server, site):
    """The power fails: a part is there, and nobody said anything."""
    m = server.program
    m._keep("download.json", {"model": "small"})
    part = server.models / m.COMING / f"{SHA}.part"
    part.parent.mkdir()
    part.write_bytes(WEIGHTS[:3_000_000])
    server.restart()
    server.come()
    assert site.asked == [("huggingface", 3_000_000)]
    assert (server.models / FILE).read_bytes() == WEIGHTS


def test_a_site_that_begins_again_and_a_part_that_is_wrong(server, site):
    m = server.program
    part = server.models / m.COMING / f"{SHA}.part"
    for ranges, code in ((False, None), (True, "not_the_same")):
        m._keep("download.json", {"model": "small"})
        part.parent.mkdir()
        part.write_bytes(b"x" * 3_000_000)
        site.ranges = ranges
        going = server.come()["report"]["download"]
        assert (going and going["code"]) == code
        assert (server.models / FILE).exists() == (code is None)
        assert not part.exists()
        (server.models / FILE).unlink(missing_ok=True)
        if code:
            continue
    # The next try begins from nothing and works.
    server.order("go_on")
    assert server.come()["report"]["download"] is None
    assert (server.models / FILE).read_bytes() == WEIGHTS


@pytest.mark.parametrize("sends", [WEIGHTS[:-1] + b"!", WEIGHTS + b"more"])
def test_another_file_is_not_kept(server, site, sends):
    site.sends = sends
    server.order("get", "small")
    going = server.come()["report"]["download"]
    assert going["state"] == "failed" and going["code"] in ("not_the_same", "away")
    assert server.there == {}


def test_a_failure_is_said_and_not_tried_for_ever(server, site):
    site.down = {"huggingface", "modelscope"}
    server.order("get", "small")
    going = server.come()["report"]["download"]
    assert (going["state"], going["code"]) == ("failed", "away")
    assert "modelscope" in going["detail"]
    tries = len(site.asked)
    server.come()
    assert len(site.asked) == tries
    site.down = set()
    server.order("cancel")
    assert server.come()["report"]["download"] is None
    assert list(server.models.iterdir()) == []


def test_the_databases_keep_their_space(server, site):
    server.program.KEEP_FREE = 1 << 60
    server.order("get", "small")
    assert server.come()["report"]["download"]["code"] == "full"
    assert site.asked == []


def test_it_goes_on_while_the_coordinator_is_away(server, site):
    server.order("get", "small")
    ask = server.ask

    def once(said):
        server.away = bool(site.asked) and not (server.models / FILE).exists()
        return ask(said)

    server.program.ask = once
    assert server.come()["report"]["download"] is None
    assert FILE in server.there
    server.program.ask = ask
    server.away = True
    before = sys.argv
    sys.argv = ["model-console.py"]
    try:
        assert server.program.main() == 1
    finally:
        sys.argv = before


def test_a_file_by_hand_is_found_checked_and_not_written_over(server, site):
    mine = server.models / "team"
    mine.mkdir()
    (mine / "own.gguf").write_bytes(b"GGUF mine")
    for n in (1, 2):
        (mine / f"big-0000{n}-of-00002.gguf").write_bytes(b"x" * n)
    (server.models / "readme.txt").write_text("no model")
    server.come()
    there = server.there
    assert list(there) == ["team/big-00001-of-00002.gguf", "team/own.gguf"]
    assert there["team/own.gguf"]["sha256"] == hashlib.sha256(b"GGUF mine").hexdigest()
    big = there["team/big-00001-of-00002.gguf"]
    assert (big["bytes"], big["files"]) == (3, 2)
    # It changes: its checksum is worked out again.
    (mine / "own.gguf").write_bytes(b"GGUF another")
    server.come()
    another = hashlib.sha256(b"GGUF another").hexdigest()
    assert server.there["team/own.gguf"]["sha256"] == another
    # A file with the model's name comes after the order was given.
    server.order("get", "small")
    (server.models / FILE).write_bytes(b"mine")
    assert server.come()["result"]["code"] == "name_taken"
    assert (server.models / FILE).read_bytes() == b"mine" and site.asked == []


def test_a_model_is_deleted_with_all_its_files(server):
    for n in (1, 2):
        (server.models / f"big-0000{n}-of-00002.gguf").write_bytes(b"x")
    (server.models / "other.gguf").write_bytes(b"x")
    server.env.write_text("MODEL_FILE='other.gguf'\n")
    server.come()
    assert server.there["other.gguf"]["used_by"] == ["engine"]
    server.order("delete", "big-00001-of-00002.gguf")
    assert server.come()["result"]["ok"]
    assert [f.name for f in server.models.iterdir()] == ["other.gguf"]


@pytest.mark.parametrize(
    "order",
    [
        {"what": "delete", "model": "../../.env"},
        {"what": "delete", "model": "/etc/passwd"},
        {"what": "delete", "model": "other.gguf"},  # the engine's
        {"what": "get", "model": "https://elsewhere.example/x.gguf"},
        {"what": "run", "model": None},
        {"what": "files", "model": "../../etc"},
        {"what": "get", "model": "../x/y.gguf"},
        {"what": "search", "words": ""},
        {"what": "search"},
    ],
)
def test_the_server_looks_at_the_order_too(server, order):
    env = server.env
    env.write_text("MODEL_FILE=other.gguf\n")
    (server.models / "other.gguf").write_bytes(b"x")
    result = server.program.do({"id": "1", **order}, None)
    assert result["ok"] is False
    assert env.exists() and (server.models / "other.gguf").exists()


REPO_NAME = "example/Other-GGUF"
OTHER = f"{REPO_NAME}/Other-Q4_K_M.gguf"
OPEN = {"gated": False, "private": False, "tags": ["gguf", "license:mit"]}


def held(name, size=len(WEIGHTS), sha=SHA):
    return {"type": "file", "path": name, "lfs": {"oid": sha, "size": size}}


@pytest.fixture
def hub(site):
    """What Hugging Face says about one repository."""
    about = f"/api/models/{REPO_NAME}"
    site.answers = {
        "/api/models": (200, [{"id": REPO_NAME, "downloads": 12, **OPEN}]),
        about: (200, {"sha": "c" * 40, **OPEN}),
        f"{about}/tree/{'c' * 40}": (200, [held("Other-Q4_K_M.gguf")]),
    }
    return site


def test_a_model_is_found_and_downloaded(server, hub):
    listed = hub.answers["/api/models"][1]
    listed += [
        {"id": "example/Asks", **OPEN, "gated": "manual"},
        {"id": "example/Silent", "tags": []},
        {"id": "example/Own", **OPEN, "private": True},
        {"id": "../../etc", **OPEN},
    ]
    server.order("search", words="  other   model & more ")
    seen = server.come()["result"]
    assert seen["ok"] and seen["words"] == "other model & more"
    assert seen["found"] == [{"repo": REPO_NAME, "downloads": 12, "licence": "mit"}]
    assert "search=other+model+%26+more&filter=gguf" in hub.questions[0]
    hub.answers[f"/api/models/{REPO_NAME}/tree/{'c' * 40}"][1].extend(
        [
            held("Other-Q2_K.gguf", 5, "d" * 64),
            held("Other-Q8_0-00001-of-00002.gguf"),
            held("mmproj-Other-F16.gguf"),
            held("sub/Other-Q3_K.gguf"),
            held("bad.gguf", sha="x"),
            {"type": "file", "path": "README.md"},
        ]
    )
    server.order("files", REPO_NAME)
    seen = server.come()["result"]
    assert [f["file"] for f in seen["files"]] == [
        "Other-Q2_K.gguf",
        "Other-Q4_K_M.gguf",
    ]
    assert (seen["commit"], seen["licence"]) == ("c" * 40, "mit")
    assert hub.asked == []  # looking downloads nothing
    server.order("get", OTHER)
    seen = server.come()
    assert seen["result"]["ok"] and seen["report"]["download"] is None
    assert (server.models / "Other-Q4_K_M.gguf").read_bytes() == WEIGHTS
    assert server.there["Other-Q4_K_M.gguf"]["sha256"] == SHA
    assert hub.asked == [("huggingface", 0)]


def test_a_found_model_goes_on_as_the_file_that_was_chosen(server, hub):
    """The repository changes in the meantime: it stays the same file."""
    hub.holds = True
    visits(server, lambda going: server.order("pause"))
    server.order("get", OTHER)
    now = server.come()["report"]["download"]
    assert (now["state"], now["name"]) == ("paused", "Other-Q4_K_M")
    assert 0 < now["bytes"] < now["size"] == len(WEIGHTS)
    hub.holds, hub.answers = False, {}
    server.restart()
    hub.down = {"huggingface"}
    server.order("go_on")
    assert server.come()["report"]["download"]["code"] == "away"
    # The other site has no commit of it, so it isn't asked.
    assert {s for s, _ in hub.asked} == {"huggingface"}
    hub.down = set()
    server.order("go_on")
    assert server.come()["report"]["download"] is None
    assert hub.asked[-1] == ("huggingface", now["bytes"])
    assert (server.models / "Other-Q4_K_M.gguf").read_bytes() == WEIGHTS


@pytest.mark.parametrize("answer", ["another", "gone", "account", "sent on", "off"])
def test_a_found_model_that_cannot_be_had(server, hub, answer):
    about, code = f"/api/models/{REPO_NAME}", "no_search"
    if answer == "another":  # what comes isn't what the site said
        hub.sends, code = WEIGHTS[:-1] + b"!", "not_the_same"
    elif answer == "gone":
        hub.answers[f"{about}/tree/{'c' * 40}"], code = (200, []), "unknown_model"
    elif answer == "account":
        hub.answers[about] = (200, {"sha": "c" * 40, **OPEN, "gated": "auto"})
        code = "needs_account"
    elif answer == "sent on":
        hub.answers[about] = (307, {})
    else:
        hub.answers = {}
    server.order("get", OTHER)
    seen = server.come()
    said = seen["report"]["download"] or seen["result"]
    assert said["code"] == code
    assert server.there == {}
    assert hub.asked == ([("huggingface", 0)] if answer == "another" else [])


def test_an_answer_of_the_search_has_a_limit(server, hub):
    server.program.MAX_ANSWER = 10
    server.order("search", words="other")
    seen = server.come()["result"]
    assert (seen["ok"], seen["code"]) == (False, "no_search")


def test_after_a_search_the_next_order_is_done_at_once(server, hub):
    """Somebody reads the answer and goes on: the program is still there."""
    m = server.program
    m.STAY_SECONDS = 30
    ask, seen = server.ask, []

    def asks(said):
        result = said["result"]
        if result:
            seen.append(result["what"])
        if result and result["what"] == "files":
            m.STAY_SECONDS, m.VISIT_SECONDS = 0, 0.05
            m.time = SimpleNamespace(monotonic=lambda: 1e12, sleep=lambda _: None)
        answer = ask(said)
        if result and result["what"] == "search":
            server.order("files", REPO_NAME)
        return answer

    m.ask = asks
    server.order("search", words="other")
    server.come()
    assert seen == ["search", "files"]


# ── The model of the speech service (#779) ─────────────────────────────────
def chosen(server):
    text = server.env.read_text()
    return [x.split("=")[1] for x in text.splitlines() if x.startswith("ASR_")]


def test_another_speech_model(server, site):
    said = server.look()["report"]["speech"]
    assert (said["on"], said["model"]) == (True, "old")
    assert [m["here"] for m in said["models"]] == [False, False]
    site.down.add("huggingface")
    server.order("speech", "new")
    seen = server.come()
    assert seen["result"]["ok"] and seen["report"]["download"] is None
    assert (server.models / "new/model.gguf").read_bytes() == WEIGHTS
    assert (server.models / "new/projector.gguf").read_bytes() == SOUND
    assert chosen(server) == ["new/model.gguf", "new/projector.gguf"]
    assert server.env.read_text().startswith("COMPOSE_PROFILES=models,speech\n")
    # Once, when both files were here, and nothing but the speech service.
    (asked,) = server.docker.read_text().splitlines()
    assert asked.startswith("new/model.gguf: up --detach --wait ")
    assert asked.endswith(" --no-deps --no-build --pull never llama-asr")
    said = seen["report"]["speech"]
    assert said["model"] == "new" and said["models"][1]["here"]
    assert server.there["new/model.gguf"]["used_by"] == ["speech"]
    assert server.there["new/projector.gguf"]["used_by"] == ["speech"]
    # What is here isn't downloaded again.
    server.env.write_text("COMPOSE_PROFILES=models,speech\n")
    server.come()
    site.asked.clear()
    server.order("speech", "new")
    server.come()
    assert site.asked == [] and chosen(server)[0] == "new/model.gguf"


def test_the_present_speech_model_stays_until_the_new_one_works(server, site):
    site.down |= {"huggingface", "modelscope"}
    server.order("speech", "new")
    assert server.come()["report"]["download"]["code"] == "away"
    assert chosen(server) == [] and not server.docker.exists()
    # It comes, and the speech service doesn't work with it.
    site.down.clear()
    server.broken.touch()
    server.order("go_on")
    going = server.come()["report"]["download"]
    assert (going["state"], going["code"]) == ("failed", "speech_fails")
    assert going["bytes"] == going["size"] == len(WEIGHTS) + len(SOUND)
    assert set(chosen(server)) == {""}  # the one of docker-compose.yaml
    before, after = server.docker.read_text().splitlines()
    assert before.startswith("new/model.gguf: up") and after.startswith(": up")
    # Tried again, after somebody made room for it.
    server.broken.unlink()
    server.order("go_on")
    assert server.come()["report"]["speech"]["model"] == "new"


def test_an_installation_goes_first(server, site):
    server.order("speech", "new")
    with open(server.installer) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        seen, ask = [], server.program.ask

        def looks(said):
            if (said["download"] or {}).get("state") == "starts" and not seen:
                seen.append((chosen(server), server.docker.exists()))
                fcntl.flock(lock, fcntl.LOCK_UN)  # the installation is over
            return ask(said)

        server.program.ask = looks
        server.come()
    assert seen == [([], False)]
    assert chosen(server)[0] == "new/model.gguf" and server.docker.exists()


def test_a_speech_model_after_a_restart_of_the_server(server, site):
    """Both files are here, and the server went off before the service started."""
    server.program._keep("download.json", {"model": "new"})
    (server.models / "new").mkdir()
    (server.models / "new/model.gguf").write_bytes(WEIGHTS)
    (server.models / "new/projector.gguf").write_bytes(SOUND)
    server.restart()
    server.come()
    assert site.asked == [] and chosen(server)[0] == "new/model.gguf"


def test_speech_while_the_module_is_off(server):
    """An order from before it was turned off: chosen, and nothing starts."""
    server.env.write_text("COMPOSE_PROFILES=models\n")
    server.program._keep("download.json", {"model": "new"})
    server.come()
    assert chosen(server)[0] == "new/model.gguf" and not server.docker.exists()


def test_a_file_of_ones_own_isnt_taken_for_a_speech_model(server, site):
    (server.models / "new").mkdir()
    mine = server.models / "new/projector.gguf"
    mine.write_bytes(b"mine")
    server.order("speech", "new")
    assert server.come()["result"]["code"] == "name_taken"
    # Also one that is as large as the right one.
    mine.write_bytes(b"x" * len(SOUND))
    server.order("speech", "new")
    assert server.come()["report"]["download"]["code"] == "name_taken"
    assert mine.read_bytes()[:1] == b"x" and chosen(server) == []
    server.order("cancel")
    assert server.come()["report"]["download"] is None
    assert not server.program.do({"id": "1", "what": "speech", "model": "../x"}, None)[
        "ok"
    ]


def test_never_sent_on_to_an_address_without_encryption(server):
    handler = server.program.OnlyHttps()
    asked = server.program.urllib.request.Request("https://a.example/x")
    with pytest.raises(OSError):
        handler.redirect_request(asked, None, 302, "", {}, "http://b.example/x")
    assert handler.redirect_request(asked, None, 302, "", {}, "https://b.example/x")


def test_the_whole_way(tmp_path, infra):
    """As a program of its own, through server_console.py."""
    root, home = tmp_path / "nettrades", tmp_path / "home"
    for folder in ("scripts", "launcher"):
        (root / folder).mkdir(parents=True)
    home.mkdir()
    (root / "deploy/docker").mkdir(parents=True)
    script = root / "scripts" / "model-console.py"
    for name in (
        "scripts/model-console.py",
        "scripts/modules.py",
        "deploy/docker/catalogue.json",
        "deploy/docker/speech-models.json",
    ):
        (root / name).write_text((REPO / name).read_text())
    real = (REPO / "launcher/model-catalog.json").read_text()
    (root / "launcher/model-catalog.json").write_text(real)
    (root / "scripts/compose.sh").write_text(
        f'cd "{CORE}" && exec "{sys.executable}" "${{@: -2}}"\n'
    )
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "INFRA_DATABASE_URL": infra}
    done = subprocess.run(
        [sys.executable, str(script)], env=env, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    seen = run(infra, model_store.overview)
    offered = {m["id"]: m for m in seen["report"]["catalogue"]}
    assert set(offered) == {m["id"] for m in json.loads(real)}
    assert all(m["licence"] and m["bytes"] > 0 for m in offered.values())
    assert seen["report"]["models"] == [] and seen["report"]["free_bytes"] > 0
