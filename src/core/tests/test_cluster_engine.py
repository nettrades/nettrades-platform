"""The engine of the RPC cluster as the Coordinator sees it (#480):
cluster_engine.py writes the orders, and says what has become of the last one.

Part 1 checks the orders, part 2 what look() and work() make of the engine's
answers, and part 3 lets the Coordinator's side and the container's program
(deploy/docker/cluster-engine/run.py) talk to each other.
"""

import asyncio
import importlib.util
import json
import re
import socket
import subprocess
import sys
import time

import httpx
import pytest

import cluster_engine as ce
from conftest import REPO

RUN = REPO / "deploy" / "docker" / "cluster-engine" / "run.py"
A, B = "10.0.0.5:50052", "10.0.0.6:50053"


@pytest.fixture
def order_file(tmp_path, monkeypatch):
    path = tmp_path / "rpc.env"
    path.write_text("RPC_BACKENDS=\n")  # as the installer leaves it
    monkeypatch.setattr(ce, "ORDER_FILE", path)
    return path


def give(workers=None, **more):
    how = {"model": "acme-assistant@v3", "file": "acme/v3.gguf", "needs_mb": 20000}
    ce.order(workers or {A: 18000, B: 6000}, **how | more)


# =============================================================================
# Part 1: orders
# =============================================================================
def test_an_order_names_the_workers_and_the_model(order_file):
    before = time.time()
    where = order_file.stat().st_ino
    give()
    # The container has this one file mounted: it must stay the same file.
    assert order_file.stat().st_ino == where
    lines = [l for l in order_file.read_text().splitlines() if l[0] != "#"]
    assert lines[:-1] == [
        "RPC_BACKENDS=10.0.0.5:50052,10.0.0.6:50053",
        "RPC_MEMORY=18000,6000",
        "RPC_NEEDS=20000",
        "RPC_MODEL_FILE=acme/v3.gguf",
        "RPC_MODEL_NAME=acme-assistant@v3",
    ]
    assert re.fullmatch(r"RPC_GENERATION=\d+", lines[-1])
    now = ce.ordered()
    assert now.workers == (A, B)
    assert (now.model, now.file) == ("acme-assistant@v3", "acme/v3.gguf")
    assert before <= now.since <= time.time()
    # The same order once more is a new one: it starts the engine again.
    give()
    assert ce.ordered().number != now.number


@pytest.mark.parametrize(
    "address",
    [
        "evil.example:50052",
        "10.8.0.2:99999",
        "10.8.0.2",
        "10.8.0.2:50052\nX=1",
        "10.8.0.2:50052:1",
        "$(id):1",
        "10.8.0.2:abc",
        "10.8.0.2:٣",
        "::1:50052",
        "10.8.0.2:0",
        "010.8.0.2:50052",
        "",
        None,
    ],
)
def test_only_an_ipv4_address_with_a_port_is_a_worker(order_file, address):
    """A worker names its own address when it enrols."""
    before = order_file.read_text()
    assert not ce.is_address(address)
    with pytest.raises(ValueError):
        give({A: 1000, address: 1000})
    assert order_file.read_text() == before


def test_nothing_else_gets_into_an_order(order_file):
    before = order_file.read_text()
    for workers, more in (
        ({}, {}),
        ({A: 0}, {}),
        ({A: -5}, {}),
        ({A: 1000}, {"file": "../x.gguf"}),
        ({A: 1000}, {"file": "a.gguf\nRPC_BACKENDS=1.2.3.4:5"}),
        ({A: 1000}, {"model": "m\nRPC_BACKENDS=1.2.3.4:5"}),
        ({A: 1000}, {"model": "m\rRPC_BACKENDS=1.2.3.4:5"}),
    ):
        with pytest.raises(ValueError):
            how = {"model": "m", "file": "a.gguf", "needs_mb": 1}
            ce.order(workers, **how | more)
    assert order_file.read_text() == before


def test_off_is_an_order_of_its_own_and_given_once(order_file):
    before = order_file.read_text()
    ce.order_off()  # nothing runs
    assert order_file.read_text() == before
    give()
    ce.order_off()
    off = ce.ordered()
    assert off.workers == () and off.number
    ce.order_off()
    assert ce.ordered() == off


@pytest.mark.parametrize("text", [None, b"", b"RPC_BACKENDS=\n", b"\xff\xfe\x00"])
def test_a_file_without_an_order(order_file, text):
    if text is None:
        order_file.unlink()
    else:
        order_file.write_bytes(text)
    assert ce.ordered().workers == ()
    assert ce.ordered().since == 0.0
    assert asyncio.run(ce.look()) == ce.State()


# =============================================================================
# Part 2: what has become of it
# =============================================================================
class Engine:
    """The container: its program (8083) and the engine itself (8082)."""

    def __init__(self):
        self.told = None  # None: the container doesn't run
        self.models = (503, {"error": {"code": 503, "message": "Loading model"}})
        self.props = {
            "total_slots": 4,
            "default_generation_settings": {"n_ctx": 61696},
            "modalities": {"vision": False, "audio": False},
        }
        self.metrics = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.rstrip("/") == ce.STATE_URL and self.told is not None:
            return httpx.Response(200, json=self.told)
        if url == f"{ce.URL}/v1/models" and self.models:
            return httpx.Response(self.models[0], json=self.models[1])
        if url == f"{ce.URL}/props":
            return httpx.Response(200, json=self.props)
        if url == f"{ce.URL}/metrics" and self.metrics:
            return httpx.Response(200, text=self.metrics)
        raise httpx.ConnectError("nobody there", request=request)

    def runs(self, **more):
        self.told = {
            "generation": ce.ordered().number,
            "state": "running",
            "free": {A: 17000, B: 5900},
        } | more

    def ready(self):
        listed = {"id": ce.ordered().model, "owned_by": "llamacpp"}
        self.models = (200, {"object": "list", "data": [listed]})

    def ended(self, *log, code=1):
        self.runs(state="ended", code=code, log=list(log))

    def ask(self, what=ce.look):
        async def go():
            transport = httpx.MockTransport(self)
            async with httpx.AsyncClient(transport=transport) as client:
                return await what(client)

        return asyncio.run(go())


@pytest.fixture
def engine(order_file):
    give()
    return Engine()


def test_from_the_order_to_the_first_answer(engine, monkeypatch):
    s = engine.ask()  # the container reads the order every second
    assert (s.state, s.model) == (ce.STARTING, "acme-assistant@v3")
    engine.runs()  # the engine has begun, and answers nothing yet
    engine.models = None
    assert engine.ask().state == ce.STARTING
    engine.models = (503, {"error": {}})  # it loads the model
    s = engine.ask()
    assert s.state == ce.STARTING and s.free == {A: 17000, B: 5900}
    engine.ready()
    s = engine.ask()
    assert s == ce.State(
        ce.READY,
        model="acme-assistant@v3",
        since=ce.ordered().since,
        free={A: 17000, B: 5900},
        places=4,
        context_tokens=61696,
        images=False,
    )
    engine.props["modalities"]["vision"] = True
    assert engine.ask().images is True


def test_a_service_that_does_not_run_is_said_after_a_while(engine, monkeypatch):
    begun = ce.ordered().since
    monkeypatch.setattr(ce.time, "time", lambda: begun + 10)
    assert engine.ask().state == ce.STARTING
    monkeypatch.setattr(ce.time, "time", lambda: begun + 30)
    s = engine.ask()
    assert s.state == ce.FAILED and "llama-rpc-master" in s.why
    # It runs, but follows an older order: it can't read the file.
    engine.told = {"generation": "5", "state": "running", "free": {}}
    assert engine.ask().state == ce.FAILED
    engine.runs()
    assert engine.ask().state == ce.STARTING


@pytest.mark.parametrize(
    "log, meaning",
    [
        (
            ["0.1 E Remote RPC server crashed or returned malformed response"],
            "the connection to a computer of the cluster broke",
        ),
        (["0.1 E send failed (bytes_sent=-1)"], "the connection to a computer"),
        (["E RPC server version mismatch: 3.0.0"], "another release of llama.cpp"),
        ([f"Failed to connect to {B}"], "can't be reached"),
        (["E error loading model: unknown model architecture: 'x'"], "kind of model"),
        (["Not enough free memory: 5 MiB, the model needs 9 MiB"], "not enough"),
        (["E unable to allocate RPC0 buffer"], "not enough"),
        (["one", "E error: something new", "two"], "ended: E error: something new"),
        (["one", "two"], "the engine has ended (code 1)"),
        ([], "the engine has ended (code 1)"),
    ],
)
def test_why_it_ended_in_words(engine, log, meaning):
    engine.ended(*log)
    s = engine.ask()
    assert s.state == ce.FAILED and meaning in s.why
    assert s.missing == ((B,) if "Failed" in "".join(log) else ())


def test_an_engine_that_was_not_started_says_its_reason(engine):
    engine.ended("There is no model file 'x.gguf'", code=-1)
    assert engine.ask().why == "There is no model file 'x.gguf'"


def test_every_worker_that_was_not_reached_is_named(engine):
    engine.ended(f"Failed to connect to {A}", f"Failed to connect to {B}", code=-1)
    assert engine.ask().missing == (A, B)


@pytest.mark.parametrize(
    "answer", [{"data": []}, {}, [], {"data": [{"name": "x"}]}, None]
)
def test_an_answer_that_makes_no_sense_is_not_ready(engine, answer):
    engine.runs()
    engine.models = (200, answer)
    assert engine.ask().state == ce.STARTING


def test_what_the_engine_has_to_do(engine):
    engine.metrics = """\
# HELP llamacpp:prompt_tokens_total Number of prompt tokens processed.
# TYPE llamacpp:prompt_tokens_total counter
llamacpp:prompt_tokens_total 120
llamacpp:tokens_predicted_total 4.5e+03
llamacpp:requests_processing 1
llamacpp:requests_deferred 0
"""
    w = engine.ask(ce.work)
    assert w == ce.Work(True, ("120", "4.5e+03"))
    engine.metrics = engine.metrics.replace("processing 1", "processing 0")
    assert engine.ask(ce.work) == ce.Work(False, ("120", "4.5e+03"))
    engine.metrics = engine.metrics.replace("deferred 0", "deferred 2")
    assert engine.ask(ce.work).busy
    engine.metrics = ""
    assert engine.ask(ce.work) is None


# =============================================================================
# Part 3: both sides together
# =============================================================================
SERVER = """#!{python}
import http.server, json, sys
here = {here!r}
told = json.load(open(here + "/told.json"))
if "--list-devices" in sys.argv:
    asked = sys.argv[sys.argv.index("--rpc") + 1].split(",")
    print("Available devices:")
    for n, worker in enumerate(w for w in asked if w in told["workers"]):
        print(f"  RPC{{n}}: {{worker}} (24576 MiB, 20000 MiB free)")
    sys.exit(0)
name = sys.argv[sys.argv.index("--alias") + 1]
answers = {{
    "/v1/models": {{"data": [{{"id": name}}]}},
    "/props": {{"total_slots": 4, "default_generation_settings": {{"n_ctx": 4096}}}},
}}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(answers[self.path]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_):
        pass
http.server.HTTPServer(("127.0.0.1", told["port"]), H).serve_forever()
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def refuses_connections(url: str, seconds: float = 10.0) -> bool:
    """True once nothing listens at the address any more.

    A program that is stopping can cut off a request it had already accepted
    (a read or protocol error). That isn't the end yet: only a refused
    connection is.
    """
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            httpx.get(url)
        except httpx.ConnectError:
            return True
        except httpx.TransportError:
            pass
        time.sleep(0.05)
    return False


def test_the_container_follows_the_coordinator(order_file, tmp_path, monkeypatch):
    # Two GPU workers: something takes connections at their addresses.
    workers = [socket.create_server(("127.0.0.1", 0)) for _ in range(2)]
    a, b = ("%s:%d" % w.getsockname() for w in workers)
    port, state_port = free_port(), free_port()
    monkeypatch.setattr(ce, "URL", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(ce, "STATE_URL", f"http://127.0.0.1:{state_port}")
    told = {"workers": [a, b], "port": port}
    (tmp_path / "told.json").write_text(json.dumps(told))
    server = tmp_path / "llama-server"
    server.write_text(SERVER.format(python=sys.executable, here=str(tmp_path)))
    server.chmod(0o755)
    (tmp_path / "models" / "acme").mkdir(parents=True)
    (tmp_path / "models" / "acme" / "v3.gguf").write_bytes(b"GGUF")

    def until(state, seconds=15.0):
        end = time.monotonic() + seconds
        while (now := asyncio.run(ce.look())).state != state:
            assert time.monotonic() < end, now
            time.sleep(0.05)
        return now

    program = subprocess.Popen(
        [sys.executable, str(RUN)],
        stdout=subprocess.DEVNULL,
        env={
            "RPC_ORDER_FILE": str(order_file),
            "RPC_MODELS_DIR": str(tmp_path / "models"),
            "RPC_SERVER": str(server),
            "RPC_STATE_PORT": str(state_port),
        },
    )
    try:
        until(ce.OFF)
        give({a: 18000, b: 6000})
        now = until(ce.READY)
        assert (now.model, now.places) == ("acme-assistant@v3", 4)
        assert now.free == {a: 20000, b: 20000}
        # One computer is gone, and the Coordinator doesn't know it yet.
        workers[1].close()
        give({a: 18000, b: 6000})
        now = until(ce.FAILED)
        assert now.missing == (b,) and "can't be reached" in now.why
        give({a: 21000})
        now = until(ce.READY)
        assert now.free == {a: 20000}
        ce.order_off()
        until(ce.OFF)
        assert refuses_connections(f"{ce.URL}/v1/models")
    finally:
        program.terminate()
        workers[0].close()
        assert program.wait(15) == 0


def test_both_sides_read_an_order_alike(order_file):
    spec = importlib.util.spec_from_file_location("cluster_engine_run", RUN)
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    give()
    there, here = run.read_order(order_file), ce.ordered()
    assert there["RPC_BACKENDS"].split(",") == list(here.workers)
    assert there["RPC_GENERATION"] == here.number
    assert there["RPC_MODEL_FILE"] == here.file
    assert there["RPC_MODEL_NAME"] == here.model
    ce.order_off()
    assert run.read_order(order_file)["RPC_BACKENDS"] == ""
