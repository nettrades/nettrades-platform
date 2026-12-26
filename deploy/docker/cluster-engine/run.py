#!/usr/bin/env python3
# =============================================================================
# FILE: deploy/docker/cluster-engine/run.py
# PURPOSE:
#   Runs the engine of the Coordinator's RPC cluster: llama.cpp's server, which
#   splits one model across the GPU workers. It is the only program of the
#   llama-rpc-master container (Dockerfile.cluster-engine).
#
#   The Coordinator decides, this program carries out. The Coordinator has no
#   access to Docker, so it can't start or stop a container. It writes an
#   order into rpc.env instead (src/core/cluster_engine.py). This program
#   reads that file every second and starts, changes or stops the engine:
#
#     RPC_BACKENDS     the workers, "10.0.0.5:50052,10.0.0.6:50052";
#                      none: the engine is off
#     RPC_MEMORY       the memory each of them offers, in MiB
#     RPC_NEEDS        the memory the model needs, in MiB
#     RPC_MODEL_FILE   the model's file, below the models folder
#     RPC_MODEL_NAME   the name the model answers to
#     RPC_GENERATION   the order's number, in the last line; a new number is
#                      a new order
#
#   Each order starts the engine once. When the engine ends, for example
#   because a worker was lost, it stays off until the next order: a worker
#   serves one connection at a time, and an engine that starts again and
#   again would fill the workers' queues. The Coordinator decides when to try
#   again.
#
#   The engine starts only when every worker of the order answers. Left to
#   itself, llama.cpp goes on without a worker it can't reach, and without
#   any it computes everything on this computer's processor. So the engine
#   is first asked which workers it finds (--list-devices), and then told to
#   use exactly those.
#
#   The same answer says how much memory is free on each worker at this
#   moment: a person may be using the card for something else. The model is
#   split by what is free, at most by what the worker offers. When all of it
#   together is less than the model needs, the engine is not started.
#
#   What has become of the order, it says on port 8083 (GET /, JSON):
#     generation  the order it is about; "" before the first one
#     state       "off", "running" or "ended". "running" means that the
#                 engine was started; when the model is loaded, it says so
#                 itself (port 8082, GET /health)
#     code        ended: the exit code
#     log         ended: the engine's last lines
#     free        the memory that was free on each worker, in MiB
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
from __future__ import annotations

import collections
import json
import os
import re
import resource
import signal
import socket
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ORDER_FILE = Path(os.environ.get("RPC_ORDER_FILE", "/etc/nettrades/rpc.env"))
MODELS = Path(os.environ.get("RPC_MODELS_DIR", "/models"))
SERVER = os.environ.get("RPC_SERVER", "/opt/llama/llama-server")
STATE_PORT = int(os.environ.get("RPC_STATE_PORT", "8083"))

LOOK_EVERY_SECONDS = 1.0
REACH_WITHIN_SECONDS = 2.0
FIND_WITHIN_SECONDS = 5.0
STOP_WITHIN_SECONDS = 10.0
LAST_LINES = 40


def read_order(path: Path) -> dict[str, str]:
    """The order in the file, or {} while there is none. A file that is just
    being written has no complete last line yet and counts as none."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    lines = [l for l in text.splitlines() if "=" in l and not l.startswith("#")]
    if not text.endswith("\n") or not lines or "RPC_GENERATION=" not in lines[-1]:
        return {}
    pairs = (line.split("=", 1) for line in lines)
    return {key.strip(): value.strip() for key, value in pairs}


class CantStart(Exception):
    """Why the engine is not started: the lines for the Coordinator."""


# One line of "llama-server --list-devices":
#   RPC0: 10.0.0.5:50052 (24576 MiB, 23800 MiB free)
_DEVICE = re.compile(r"^\s*(RPC\d+): (\S+) \(\d+ MiB, (\d+) MiB free\)", re.MULTILINE)

Found = dict[str, tuple[str, int]]  # worker: the engine's name for it, free MiB


def reachable(worker: str) -> bool:
    """Whether something at this address takes a connection."""
    host, _, port = worker.partition(":")
    try:
        socket.create_connection((host, int(port)), REACH_WITHIN_SECONDS).close()
    except (OSError, ValueError):
        return False
    return True


def find(workers: list[str]) -> tuple[Found, list[str]]:
    """The workers among these that the engine finds, and what it says about
    versions that don't fit. While one of them doesn't answer it says nothing
    at all, so the time is limited."""
    try:
        asked = subprocess.run(
            [SERVER, "--rpc", ",".join(workers), "--list-devices"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=FIND_WITHIN_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return {}, []
    found: Found = {}
    for name, worker, free in _DEVICE.findall(asked.stdout):
        found.setdefault(worker, (name, int(free)))
    return found, [l for l in asked.stderr.splitlines() if "ersion mismatch" in l]


def devices(workers: list[str]) -> Found:
    """All of these workers. Raises CantStart with the missing ones when the
    engine doesn't find them all."""

    def without(there) -> list[str]:
        """The workers that aren't there. All are asked at the same time."""
        with ThreadPoolExecutor(len(workers)) as pool:
            answers = list(pool.map(there, workers))
        return [w for w, yes in zip(workers, answers) if not yes]

    said: list[str] = []
    # A computer that is gone is found out sooner this way than by the engine.
    missing = without(reachable)
    if not missing:
        found, said = find(workers)
        if all(w in found for w in workers):
            return found
        # One that doesn't answer hides the others: ask for each on its own.
        missing = without(lambda w: w in find([w])[0])
    if not missing:
        raise CantStart(*said, "Failed to connect to the workers together")
    raise CantStart(*said, *(f"Failed to connect to {w}" for w in missing))


def model_file(order: dict[str, str]) -> Path:
    """The order's model. Raises CantStart unless it is a file below the
    models folder."""
    folder = MODELS.resolve()
    model = (folder / order.get("RPC_MODEL_FILE", "")).resolve()
    if folder not in model.parents or not model.is_file():
        raise CantStart(f"There is no model file {order.get('RPC_MODEL_FILE')!r}")
    return model


def command(order: dict[str, str], found: Found) -> list[str]:
    """The engine's command line for these workers. Raises CantStart when
    they have too little free memory."""
    model = model_file(order)
    workers = order["RPC_BACKENDS"].split(",")
    offered = [int(mb) for mb in order["RPC_MEMORY"].split(",")]
    memory = [min(mb, found[w][1]) for w, mb in zip(workers, offered, strict=True)]
    needs = int(order["RPC_NEEDS"])
    if sum(memory) < needs:
        raise CantStart(
            f"Not enough free memory: {sum(memory)} MiB, the model needs {needs} MiB"
        )
    return [
        SERVER,
        *("--host", "0.0.0.0", "--port", "8082"),
        *("--model", str(model)),
        *("--alias", order.get("RPC_MODEL_NAME") or model.stem),
        *("--rpc", order["RPC_BACKENDS"]),
        *("--device", ",".join(found[w][0] for w in workers)),
        *("--tensor-split", ",".join(map(str, memory))),
        *("--split-mode", "layer"),
        # Every layer, the output layer with them, goes to the workers: only
        # then does llama.cpp let them work on several requests in turn. How
        # long a conversation may be, it chooses by the workers' memory.
        *("--n-gpu-layers", "all"),
        # The Coordinator's own computer keeps at most this many MiB of
        # earlier conversations.
        *("--cache-ram", "2048"),
        *("--no-ui", "--metrics"),
    ]


class Engine:
    """The engine's process, and what is known about it."""

    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None
        self.generation = ""
        self.free: dict[str, int] = {}  # each worker's free memory, MiB
        self.told: dict = {}  # what the Coordinator is told
        self.report("off")
        self._lines: collections.deque[str] = collections.deque(maxlen=LAST_LINES)
        self._reader: threading.Thread | None = None

    def report(self, state: str, **more) -> None:
        told = {"generation": self.generation, "state": state, "free": self.free}
        self.told = told | more

    def follow(self, order: dict[str, str]) -> None:
        """Carry out a new order: end the engine that runs, start the next."""
        self.stop()
        self.generation = order["RPC_GENERATION"]
        self.free = {}
        if not order.get("RPC_BACKENDS"):
            print("The cluster is off.", flush=True)
            self.report("off")
            return
        self.report("running")
        self._lines.clear()
        try:
            model_file(order)
            found = devices(order["RPC_BACKENDS"].split(","))
            self.free = {worker: free for worker, (_, free) in found.items()}
            args = command(order, found)
            print("Starting:", " ".join(args), flush=True)
            self.process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                # An engine that breaks off says why in one line; the trace
                # after it would only push that line out.
                env={**os.environ, "GGML_NO_BACKTRACE": "1"},
            )
        except (OSError, CantStart, KeyError, ValueError) as e:
            why = list(e.args) if isinstance(e, CantStart) else [repr(e)]
            print("Not started:", "; ".join(why), flush=True)
            self.report("ended", code=-1, log=why)
            return
        self.report("running")
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        """Pass the engine's output on, and keep the last lines."""
        for line in self.process.stdout:
            self._lines.append(line.rstrip()[:500])
            sys.stdout.write(line)
            sys.stdout.flush()

    def look(self) -> None:
        """Say so when the engine has ended by itself."""
        if self.process is None or self.process.poll() is None:
            return
        code = self.process.returncode
        self._reader.join(timeout=5)
        self.process = None
        print(f"The engine has ended with code {code}.", flush=True)
        self.report("ended", code=code, log=list(self._lines))

    def stop(self) -> None:
        """End the engine; a few seconds later, without asking."""
        if self.process is None:
            return
        self.process.terminate()
        try:
            self.process.wait(STOP_WITHIN_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self._reader.join(timeout=5)
        self.process = None


def serve(engine: Engine, port: int) -> ThreadingHTTPServer:
    """Answer the Coordinator's question what has become of its order."""

    class Teller(BaseHTTPRequestHandler):
        timeout = 5

        def do_GET(self) -> None:
            body = json.dumps(engine.told).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_) -> None:
            """It is asked every few seconds: nothing worth a line."""

    server = ThreadingHTTPServer(("0.0.0.0", port), Teller)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> None:
    # An engine that breaks off leaves no copy of its memory (a core dump):
    # the memory holds people's conversations, and writing a few gigabytes
    # would keep the cluster waiting. The engine takes this limit over. It is
    # 1, not 0: at 0, Linux still hands the copy to a program of this computer
    # that collects them, and only at 1 it makes none (core(5)).
    resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
    leave = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: leave.set())
    engine = Engine()
    serve(engine, STATE_PORT)
    while not leave.is_set():
        order = read_order(ORDER_FILE)
        if order and order["RPC_GENERATION"] != engine.generation:
            engine.follow(order)
        else:
            engine.look()
        leave.wait(LOOK_EVERY_SECONDS)
    engine.stop()


if __name__ == "__main__":
    main()
