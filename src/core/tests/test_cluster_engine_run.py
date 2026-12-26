"""The program in the llama-rpc-master container (#480): it follows the
Coordinator's orders in rpc.env, starts the engine once for each, only with
every worker there, and says what has become of it when it is asked.

The engine is a stand-in here: a script that lists the workers it is told to
find, writes down how it was started, and then runs or ends as it is told. The
two workers, box.five and box.six, are sockets that take connections.
"""

import importlib.util
import json
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from conftest import REPO

RUN = REPO / "deploy" / "docker" / "cluster-engine" / "run.py"
DOCKERFILE = REPO / "deploy" / "docker" / "Dockerfile.cluster-engine"

ENGINE = """#!{python}
import json, pathlib, resource, signal, sys, time
here = pathlib.Path({here!r})
told = json.loads((here / "told.json").read_text())
if "--list-devices" in sys.argv:
    asked = sys.argv[sys.argv.index("--rpc") + 1].split(",")
    if set(asked) & set(told.get("silent", [])):
        time.sleep(60)
    print("Available devices:")
    for n, worker in enumerate(w for w in told["workers"] if w in asked):
        free = told.get("free", {{}}).get(worker, 23800)
        print(f"  RPC{{n}}: {{worker}} (24576 MiB, {{free}} MiB free)")
    print(told.get("stderr", ""), file=sys.stderr)
    sys.exit(0)
(here / "dumps").write_text(str(resource.getrlimit(resource.RLIMIT_CORE)))
with (here / "starts").open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
def leave(*_):
    (here / "asked-to-stop").touch()
    sys.exit(0)
signal.signal(signal.SIGTERM, leave)
for line in told.get("says", []):
    print(line, flush=True)
if "code" in told:
    sys.exit(told["code"])
time.sleep(60)
"""


def listener():
    return socket.create_server(("127.0.0.1", 0))


def address(of):
    return "%s:%d" % of.getsockname()


@pytest.fixture
def box(tmp_path, monkeypatch):
    """The program's module, set up in a folder of its own."""
    engine = tmp_path / "llama-server"
    engine.write_text(ENGINE.format(python=sys.executable, here=str(tmp_path)))
    engine.chmod(0o755)
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "big.gguf").write_bytes(b"GGUF")
    for name, path in {
        "RPC_ORDER_FILE": "rpc.env",
        "RPC_MODELS_DIR": "models",
        "RPC_SERVER": "llama-server",
    }.items():
        monkeypatch.setenv(name, str(tmp_path / path))
    spec = importlib.util.spec_from_file_location("cluster_engine_run", RUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class Box:
        run = module
        engine = module.Engine()
        sockets = listener(), listener()
        five, six = map(address, sockets)

        def tell(self, workers=(five, six), **more):
            (tmp_path / "told.json").write_text(
                json.dumps({"workers": list(workers), **more})
            )

        def order(self, generation="1", **values):
            values = {
                "RPC_BACKENDS": f"{self.six},{self.five}",
                "RPC_MEMORY": "18000,6000",
                "RPC_NEEDS": "20000",
                "RPC_MODEL_FILE": "big.gguf",
                "RPC_MODEL_NAME": "acme-assistant@v3",
            } | values
            text = "".join(f"{k}={v}\n" for k, v in values.items())
            (tmp_path / "rpc.env").write_text(
                f"# a comment = nothing\n{text}RPC_GENERATION={generation}\n"
            )
            return module.read_order(tmp_path / "rpc.env")

        def state(self):
            return self.engine.told

        def starts(self):
            try:
                lines = (tmp_path / "starts").read_text().splitlines()
            except FileNotFoundError:
                return []
            return [json.loads(line) for line in lines]

        def until(self, done, seconds=10.0):
            end = time.monotonic() + seconds
            while not done():
                assert time.monotonic() < end, self.state()
                time.sleep(0.02)

        def has_ended(self):
            self.engine.look()
            return self.state()["state"] == "ended"

        def asked_to_stop(self):
            return (tmp_path / "asked-to-stop").exists()

    box = Box()
    box.tell()
    yield box
    box.engine.stop()
    for s in box.sockets:
        s.close()


def test_an_order_starts_the_engine_with_exactly_its_workers(box):
    box.engine.follow(box.order())
    box.until(lambda: box.starts())
    [args] = box.starts()
    options = dict(zip(args, args[1:]))
    assert options["--rpc"] == f"{box.six},{box.five}"
    # The engine numbers the workers by itself. Each part goes to its worker.
    assert options["--device"] == "RPC1,RPC0"
    assert options["--tensor-split"] == "18000,6000"
    assert options["--split-mode"] == "layer"
    assert options["--n-gpu-layers"] == "all"
    assert options["--alias"] == "acme-assistant@v3"
    assert options["--model"].endswith("/models/big.gguf")
    free = {box.six: 23800, box.five: 23800}
    assert box.state() == {"generation": "1", "state": "running", "free": free}


def test_the_split_follows_the_memory_that_is_free_now(box):
    """Somebody uses the first computer's card for something else."""
    box.tell(free={box.six: 14500})
    box.engine.follow(box.order())
    box.until(lambda: box.starts())
    [args] = box.starts()
    assert args[args.index("--tensor-split") + 1] == "14500,6000"
    assert box.state()["free"][box.six] == 14500


def test_too_little_free_memory_stops_the_start(box):
    box.tell(free={box.six: 9000})
    box.engine.follow(box.order())
    assert box.starts() == []
    state = box.state()
    assert state["log"] == [
        "Not enough free memory: 15000 MiB, the model needs 20000 MiB"
    ]
    assert state["free"] == {box.six: 9000, box.five: 23800}


def test_a_missing_worker_stops_the_start(box):
    """llama.cpp itself would go on without it, on this computer's processor."""
    box.tell(workers=[box.six])
    box.engine.follow(box.order())
    assert box.starts() == []
    state = box.state()
    assert (state["generation"], state["state"]) == ("1", "ended")
    assert state["log"] == [f"Failed to connect to {box.five}"]


def test_a_computer_that_is_gone_is_named_without_asking_the_engine(box, monkeypatch):
    """llama.cpp says nothing at all while one of its workers doesn't answer.
    One connection to each of them, all at the same time, finds it sooner."""
    monkeypatch.setattr(box.run, "find", lambda workers: pytest.fail("asked"))
    box.sockets[0].close()  # its computer still answers: refused at once
    box.engine.follow(box.order())
    assert box.state()["log"] == [f"Failed to connect to {box.five}"]

    silent = []  # its computer doesn't answer: the time is limited

    def connect(where, timeout):
        silent.append((where[1], timeout))
        raise TimeoutError

    monkeypatch.setattr(box.run.socket, "create_connection", connect)
    box.engine.follow(box.order("2"))
    ports = [int(w.split(":")[1]) for w in (box.six, box.five)]
    assert sorted(silent) == sorted((port, 2.0) for port in ports)
    assert box.state()["log"] == [
        f"Failed to connect to {box.six}",
        f"Failed to connect to {box.five}",
    ]


def test_a_worker_that_gives_no_answer_does_not_hide_the_others(box, monkeypatch):
    """It takes the connection and then says nothing."""
    monkeypatch.setattr(box.run, "FIND_WITHIN_SECONDS", 1.0)
    box.tell(workers=[box.six], silent=[box.five])
    before = time.monotonic()
    box.engine.follow(box.order())
    assert time.monotonic() - before < 5
    assert box.starts() == []
    assert box.state()["log"] == [f"Failed to connect to {box.five}"]


def test_a_worker_with_another_release_is_named_as_that(box):
    box.tell(workers=[], stderr="0.00.1 E RPC server version mismatch: 3.0.0")
    box.engine.follow(box.order())
    assert box.starts() == []
    assert "version mismatch: 3.0.0" in box.state()["log"][0]


def test_an_engine_that_ends_stays_off_and_says_why(box):
    box.tell(says=["one", "0.1 E Remote RPC server crashed"], code=134)
    box.engine.follow(box.order())
    box.until(box.has_ended)
    state = box.state()
    assert (state["generation"], state["state"], state["code"]) == ("1", "ended", 134)
    assert state["log"] == ["one", "0.1 E Remote RPC server crashed"]
    box.engine.look()
    assert len(box.starts()) == 1


def test_only_the_last_lines_are_kept(box):
    box.tell(says=[f"line {n} " + "x" * 600 for n in range(200)], code=1)
    box.engine.follow(box.order())
    box.until(box.has_ended)
    log = box.state()["log"]
    assert len(log) == 40 and log[-1].startswith("line 199 ")
    assert max(map(len, log)) <= 500


def test_the_next_order_replaces_the_engine(box):
    box.engine.follow(box.order("1"))
    box.until(lambda: len(box.starts()) == 1)
    first = box.engine.process
    box.engine.follow(box.order("2", RPC_MODEL_NAME="another"))
    box.until(lambda: len(box.starts()) == 2)
    assert box.asked_to_stop() and first.poll() == 0
    assert "another" in box.starts()[1]
    assert box.state()["generation"] == "2"


def test_an_order_that_lacks_something_starts_nothing(box):
    for wrong in ({"RPC_MEMORY": "18000"}, {"RPC_NEEDS": "much"}):
        box.engine.follow(box.order(**wrong))
        assert box.starts() == [] and box.state()["state"] == "ended"


def test_an_order_without_workers_ends_the_engine(box):
    box.engine.follow(box.order("1"))
    box.until(lambda: box.starts())
    box.engine.follow(box.order("2", RPC_BACKENDS=""))
    assert box.engine.process is None and box.asked_to_stop()
    assert box.state() == {"generation": "2", "state": "off", "free": {}}


@pytest.mark.parametrize("file", ["../secret.gguf", "/etc/passwd", "", "none.gguf"])
def test_only_a_file_in_the_models_folder_is_loaded(box, file, tmp_path):
    (tmp_path / "secret.gguf").write_bytes(b"GGUF")
    box.engine.follow(box.order(RPC_MODEL_FILE=file))
    assert box.starts() == []
    assert box.state()["log"] == [f"There is no model file {file!r}"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "RPC_BACKENDS=\n",  # what the installer writes first
        "RPC_BACKENDS=10.0.0.5:50052\nRPC_GENERATION=17",  # half written
        "RPC_GENERATION=17\nRPC_BACKENDS=10.0.0.5:50052\n",
    ],
)
def test_an_order_without_its_last_line_is_none(box, text, tmp_path):
    (tmp_path / "rpc.env").write_text(text)
    assert box.run.read_order(tmp_path / "rpc.env") == {}
    assert box.run.read_order(tmp_path / "missing") == {}


@pytest.fixture
def program(box, monkeypatch):
    """The program itself, running, and what it says when it is asked."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("RPC_STATE_PORT", str(port))
    process = subprocess.Popen([sys.executable, str(RUN)], stdout=subprocess.PIPE)

    def told():
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                return json.load(r)
        except OSError:
            return None

    process.told = told
    try:
        box.until(told)
        yield process
    finally:
        process.kill()
        process.communicate()


def test_the_program_follows_the_file_and_leaves_cleanly(box, program):
    assert program.told() == {"generation": "", "state": "off", "free": {}}
    box.order("7")
    box.until(lambda: len(box.starts()) == 1)
    assert (program.told()["generation"], program.told()["state"]) == ("7", "running")
    program.send_signal(signal.SIGTERM)
    out, _ = program.communicate(timeout=15)
    assert program.returncode == 0 and box.asked_to_stop()
    assert b"Starting:" in out


def test_an_engine_that_breaks_off_leaves_no_copy_of_its_memory(box, program, tmp_path):
    """The memory holds the conversations. At a limit of 0, Linux still hands
    a dump to a program of the computer that collects them (core(5)); at 1 it
    makes none."""
    box.order("7")
    box.until(lambda: len(box.starts()) == 1)
    assert (tmp_path / "dumps").read_text() == "(1, 1)"


def test_the_cluster_and_its_workers_run_the_same_release():
    """A master and a worker of different releases don't understand each
    other: the engine then says that the worker can't be reached."""
    image = set(re.findall(r"/download/(b\d+)/llama-(b\d+)-", DOCKERFILE.read_text()))
    worker = (REPO / "scripts" / "install-spoke.sh").read_text()
    [tag] = re.findall(r'^LLAMA_CPP_TAG="(b\d+)"$', worker, re.MULTILINE)
    lock = json.loads((REPO / "launcher" / "node-runtime.lock.json").read_text())
    assert image == {(tag, tag)}
    assert lock["llama_cpp"]["tag"] == tag
