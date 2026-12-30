#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/model-console.py
# PURPOSE:
#   The server's side of the page "Models on this server" (#617). A timer starts
#   it every minute (deploy/systemd/nettrades-model-console.timer). It tells the
#   Coordinator which models are in deploy/docker/dynamo-data/models, takes at
#   most one order with it, and does what the order says:
#
#     get      download a model of the Launcher's catalogue
#     pause    stop the download, and keep what is there
#     go_on    go on with it
#     cancel   stop it, and remove what is there of it
#     delete   remove a model from this server
#     speech   use this speech model: get its two files if they aren't here, set
#              them in .env, and start the speech service with them (#779)
#
#   WHY THIS WAY. The Coordinator runs in a container that can only read the
#   models, and it has no way to the server. So this program comes to it, as the
#   one for backups does (backup-console.py). An order names a model of the
#   catalogue or a file in the folder, never an address or a place.
#
#   A DOWNLOAD comes from Hugging Face or, when that fails, from ModelScope: the
#   same file, at a fixed commit, with one pinned SHA-256. It gets its name only
#   when the checksum is right. It goes on where it was after a pause, a lost
#   connection or a restart of the server. Nothing is downloaded that an
#   administrator didn't ask for.
#
#   THE SPEECH SERVICE goes on with its present model until the new files are here
#   and checked. If it doesn't work with the new one, it gets the old one back.
#   An installation or another change of .env goes first.
#
#   A FILE COPIED INTO THE FOLDER BY HAND is found by itself, and its SHA-256 is
#   worked out while there is nothing else to do.
#
# USAGE:   scripts/model-console.py [--show]
#            --show   print the report, ask nobody and do nothing
#
# Python 3.9 or later.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import modules  # beside this program

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "deploy" / "docker" / "dynamo-data" / "models"
CATALOGUE = ROOT / "launcher" / "model-catalog.json"
STATE = Path(os.environ.get("HOME", "/")) / ".nettrades" / "model-console"
COMING = ".download"  # in MODELS: what isn't complete yet
DEPTH = 2  # folders below MODELS, as in src/core/cluster_models.py
SHOWN = 200  # models in the report
PART = re.compile(r"-(\d{5})-of-(\d{5})$")
SITES = (
    ("huggingface", "https://huggingface.co/{repo}/resolve/{commit}/{filename}"),
    (
        "modelscope",
        "https://www.modelscope.cn/models/{repo}/resolve/{commit}/{filename}",
    ),
)
ASK_SECONDS = 60
VISIT_SECONDS = 10  # between two visits while there is work
SILENT_SECONDS = 60  # a site that sends nothing for so long is left
TRIES = 5  # rounds over the sites that bring nothing, one after another
CHUNK = 1024 * 1024
KEEP_FREE = 5 * 1024**3  # the disk also holds the databases
SPEECH_SECONDS = 300  # until the speech service answers with its new model
BUSY_SECONDS = 5  # between two looks whether an installation is over


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class Failed(Exception):
    """code: what the page explains (WHY in launcher/models-admin.js)."""

    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, detail


class Stopped(Exception):
    """Somebody wants the work to stop."""


def _kept(name, otherwise):
    try:
        return json.loads((STATE / name).read_text())
    except (OSError, ValueError):
        return otherwise


def _keep(name, value):
    """Written whole or not at all. None: it is gone."""
    file = STATE / name
    if value is None:
        file.unlink(missing_ok=True)
        return
    new = STATE / f"{name}.new"
    new.write_text(json.dumps(value))
    new.replace(file)


# -----------------------------------------------------------------------------
# What is there
# -----------------------------------------------------------------------------
def catalogue():
    return {m["id"]: m for m in json.loads(CATALOGUE.read_text(encoding="utf-8"))}


def files_of(name):
    """The files of a model, by its id, each as Download takes it. A speech
    model has two. [] when nobody knows it."""
    if name in (known := catalogue()):
        return [{**known[name], "file": known[name]["filename"]}]
    model = modules.speech_models().get(name)
    if model is None:
        return []
    wanted = zip(("model", "projector"), modules.speech_settings(model).values())
    return [
        {
            **model,
            **model[kind],
            "file": file,
            "approx_size_bytes": model[kind]["bytes"],
        }
        for kind, file in wanted
    ]


def there():
    """The models in the folder: {name of the first file: all its files}."""
    found = {}
    for where, folders, names in os.walk(MODELS):
        below = Path(where).relative_to(MODELS)
        if len(below.parts) >= DEPTH:
            folders.clear()
        folders[:] = [f for f in folders if not f.startswith(".")]
        for name in sorted(names):
            if not name.endswith(".gguf") or not (Path(where) / name).is_file():
                continue
            part = PART.search(name[: -len(".gguf")])
            first = name.replace(f"-{part[1]}-of-", "-00001-of-") if part else name
            found.setdefault((below / first).as_posix(), []).append(
                (below / name).as_posix()
            )
    return dict(sorted(found.items()))


def mark(file):
    """What changes when a file does."""
    seen = (MODELS / file).stat()
    return [seen.st_size, seen.st_mtime_ns]


def checksum(file):
    """The SHA-256 worked out before, if the file is still the same."""
    known = _kept("checksums.json", {}).get(file)
    return known["sha256"] if known and known["mark"] == mark(file) else None


def remember(file, digest):
    known = _kept("checksums.json", {})
    known = {f: k for f, k in known.items() if (MODELS / f).is_file()}
    _keep("checksums.json", {**known, file: {"mark": mark(file), "sha256": digest}})


def used_by(file):
    """The engines of this server that load the file at their start."""
    uses = []
    if modules.read_env("MODEL_FILE") == file:
        uses.append("engine")
    if file in modules.speech_now().values():
        uses.append("speech")
    return uses


# -----------------------------------------------------------------------------
# Work that takes long: a download, or a checksum
# -----------------------------------------------------------------------------
class OnlyHttps(urllib.request.HTTPRedirectHandler):
    """The sites send on to their stores. Never without encryption."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.URLError("sent on to an address without https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_at(url, start):
    """The site's answer, from this byte on."""
    request = urllib.request.Request(url, headers={"User-Agent": "nettrades"})
    if start:
        request.add_header("Range", f"bytes={start}-")
    opener = urllib.request.build_opener(OnlyHttps())
    return opener.open(request, timeout=SILENT_SECONDS)


class Work(threading.Thread):
    """Runs beside the visits to the Coordinator."""

    def __init__(self):
        super().__init__(daemon=True)
        self.leave = threading.Event()
        self.failed = None

    def run(self):
        try:
            self.work()
        except Stopped:
            pass
        except Failed as e:
            self.failed = e
        except Exception as e:  # the type only
            self.failed = Failed("other", type(e).__name__)

    def read(self, source, into):
        """Reads to the end, and stops when it is told to."""
        # What is there already: a slow line fills no large piece.
        while chunk := source.read1(CHUNK):
            if self.leave.is_set():
                raise Stopped
            into(chunk)

    def end(self):
        self.leave.set()
        self.join()


class Checksum(Work):
    """The SHA-256 of a file that somebody put there."""

    def __init__(self, file):
        super().__init__()
        self.file = file

    def work(self):
        digest, before = hashlib.sha256(), mark(self.file)
        with open(MODELS / self.file, "rb") as f:
            self.read(f, digest.update)
        if mark(self.file) == before:  # not while it is still being copied
            remember(self.file, digest.hexdigest())


class Download(Work):
    def __init__(self, model):
        super().__init__()
        self.model, self.size = model, model["approx_size_bytes"]
        self.part = MODELS / COMING / f"{model['sha256']}.part"
        self.have, self.seen, self.done = self.on_disk(), [], False

    def on_disk(self):
        return self.part.stat().st_size if self.part.exists() else 0

    def speed(self):
        """Bytes a second, over the last visits."""
        self.seen = [*self.seen[-5:], (time.monotonic(), self.have)]
        (t0, a), (t1, b) = self.seen[0], self.seen[-1]
        return int(max(0, b - a) / (t1 - t0)) if t1 > t0 else None

    def room(self):
        if shutil.disk_usage(MODELS).free - (self.size - self.have) < KEEP_FREE:
            raise Failed("full")

    def work(self):
        target = MODELS / self.model["file"]
        if target.exists():
            raise Failed("name_taken", self.model["file"])
        self.part.parent.mkdir(exist_ok=True)
        digest = hashlib.sha256()
        if self.have:
            with open(self.part, "rb") as f:
                self.read(f, digest.update)
        why, empty = "", 0
        while self.have < self.size:
            before = self.have
            for site, address in SITES:
                if site not in self.model["commits"]:
                    continue
                self.room()
                url = address.format(**self.model, commit=self.model["commits"][site])
                try:
                    digest = self.fetch(url, digest)
                    break
                except (OSError, urllib.error.URLError) as e:
                    if getattr(e, "errno", None) == 28:
                        raise Failed("full") from None
                    why = f"{site}: {getattr(e, 'reason', None) or type(e).__name__}"
            empty = 0 if self.have > before else empty + 1
            if empty >= TRIES:
                raise Failed("away", why[:300])
            if self.have < self.size and self.leave.wait(2**empty):
                raise Stopped
        if self.have != self.size or digest.hexdigest() != self.model["sha256"]:
            self.part.unlink()
            raise Failed("not_the_same")
        target.parent.mkdir(exist_ok=True)
        try:
            os.link(self.part, target)  # never over a file that came meanwhile
        except FileExistsError:
            raise Failed("name_taken", self.model["file"]) from None
        self.part.unlink()
        remember(self.model["file"], self.model["sha256"])
        self.done = True

    def fetch(self, url, digest):
        """One answer of a site, to its end. Returns the digest of what is there."""
        with open_at(url, self.have) as answer, open(self.part, "ab") as f:
            goes_on = answer.headers.get("Content-Range", "")
            if self.have and not goes_on.startswith(f"bytes {self.have}-"):
                f.truncate(0)  # it sends the file from its start
                self.have, digest = 0, hashlib.sha256()

            def write(chunk):
                f.write(chunk)
                digest.update(chunk)
                self.have += len(chunk)
                if self.have > self.size:
                    raise OSError("longer than the model")

            try:
                self.read(answer, write)
            finally:
                f.flush()
                os.fsync(f.fileno())
        return digest


class Speech(Work):
    """The speech service starts with another model, whose files are here."""

    def __init__(self, name):
        super().__init__()
        self.model, self.done = modules.speech_models()[name], False

    def alone(self):
        """The locks of the installer and of modules.py, when both are free."""
        held = []
        for file in (
            ROOT / "scripts" / "nettrades-setup.sh",
            modules.folder() / ".modules.lock",
        ):
            # The installer locks its own file, which nothing may write to.
            lock = open(file, "r" if file.suffix == ".sh" else "a")
            held.append(lock)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                for lock in held:
                    lock.close()
                return None
        return held

    def work(self):
        while (held := self.alone()) is None:
            if self.leave.wait(BUSY_SECONDS):
                raise Stopped
        try:
            before = {key: modules.read_env(key) or "" for key in modules.speech_now()}
            if not self.starts(modules.speech_settings(self.model)):
                self.starts(before)
                raise Failed("speech_fails")
            self.done = True
        finally:
            for lock in held:
                lock.close()

    def starts(self, settings):
        """Whether the speech service answers with these files. While the module
        is off they are only set."""
        modules.write_env(settings)
        if "speech" not in modules.on():
            return True
        wait = ("--wait", f"--wait-timeout={SPEECH_SECONDS}")
        only = ("--no-deps", "--no-build", "--pull", "never")
        done = modules.compose("up", "--detach", *wait, *only, "llama-asr", quiet=True)
        if done.returncode:  # for the server's log
            last = done.stderr.strip().splitlines()[-1:] or ["no reason given"]
            print(f"model-console: llama-asr: {last[0][:300]}", file=sys.stderr)
        return done.returncode == 0


# -----------------------------------------------------------------------------
# The orders
# -----------------------------------------------------------------------------
def do(order, work):
    """Does what the order says. Returns the result for the page. A download
    only begins or ends here (download.json); next_work() runs it."""
    what, model = order.get("what"), order.get("model")
    result = {"id": order["id"], "what": what, "model": model, "ok": True}
    now_on = _kept("download.json", None)
    try:
        if what == "get":
            known = catalogue().get(model)
            if known is None:
                raise Failed("unknown_model")
            if now_on:
                raise Failed("busy")
            if (MODELS / known["filename"]).exists():
                raise Failed("name_taken", known["filename"])
            _keep("download.json", {"model": model})
        elif what == "speech":
            if model not in modules.speech_models():
                raise Failed("unknown_model")
            if now_on:
                raise Failed("busy")
            for part in files_of(model):
                file = MODELS / part["file"]
                if file.exists() and file.stat().st_size != part["bytes"]:
                    raise Failed("name_taken", part["file"])
            _keep("download.json", {"model": model})
        elif what in ("pause", "go_on", "cancel"):
            if not now_on:
                raise Failed("no_download")
            if isinstance(work, Speech):
                raise Failed("complete")
            if isinstance(work, Download):
                work.end()
                if work.done:  # it became complete in the meantime
                    raise Failed("complete")
            if what == "cancel":
                shutil.rmtree(MODELS / COMING, ignore_errors=True)
                _keep("download.json", None)
            else:
                paused = {"paused": True} if what == "pause" else {}
                _keep("download.json", {"model": now_on["model"], **paused})
        elif what == "delete":
            files = there().get(model)
            if not files:
                raise Failed("not_there")
            if used_by(model):
                raise Failed("in_use", ",".join(used_by(model)))
            for file in files:
                (MODELS / file).unlink()
        else:
            raise Failed("unknown_order")
    except Failed as e:
        result |= {"ok": False, "code": e.code, "detail": e.detail}
    except Exception as e:  # the type only
        result |= {"ok": False, "code": "other", "detail": type(e).__name__}
    return result | {"at": now()}


def next_work():
    """The download that isn't complete, or a file without a checksum."""
    going = _kept("download.json", None)
    if going and not going.get("paused") and not going.get("code"):
        files = files_of(going["model"])
        for part in files:
            if not (MODELS / part["file"]).exists():
                return Download(part)
            known = checksum(part["file"])
            if known is None and part["file"] not in unreadable:
                return Checksum(part["file"])
            if known != part["sha256"]:
                return Download(part)  # says that the name is taken
        if files:
            return Speech(going["model"])
        _keep("download.json", {**going, "code": "unknown_model"})
    for files in there().values():
        for file in files:
            if checksum(file) is None and file not in unreadable:
                return Checksum(file)
    return None


unreadable = set()  # not again before the next start


def ended(work):
    """What became of it."""
    if isinstance(work, Checksum):
        if checksum(work.file) is None:
            unreadable.add(work.file)
    elif work.failed:
        code, detail = work.failed.code, work.failed.detail
        now_on = {"model": work.model["id"], "code": code, "detail": detail}
        _keep("download.json", now_on)
    elif work.done:
        if isinstance(work, Speech) or work.model["id"] in catalogue():
            _keep("download.json", None)
        shutil.rmtree(MODELS / COMING, ignore_errors=True)


# -----------------------------------------------------------------------------
# The report
# -----------------------------------------------------------------------------
def download(work):
    going = _kept("download.json", None)
    if not going:
        return None
    files = files_of(going["model"])
    runs, have = isinstance(work, Download), 0
    for one in files:
        part = MODELS / COMING / f"{one['sha256']}.part"
        if runs and work.model["file"] == one["file"]:
            have += work.have
        elif (MODELS / one["file"]).exists():
            have += one["approx_size_bytes"]
        elif part.exists():
            have += part.stat().st_size
    size = sum(one["approx_size_bytes"] for one in files) or None
    failed = going.get("code")
    # All of a speech model is here: its service starts with it.
    state = "starts" if isinstance(work, Speech) else "runs"
    return {
        "model": going["model"],
        "name": files[0]["name"] if files else going["model"],
        "bytes": have,
        "size": size,
        "state": "failed" if failed else "paused" if going.get("paused") else state,
        "code": failed,
        "detail": going.get("detail", ""),
        "speed": work.speed() if runs else None,
    }


def speech():
    """The speech models, and which one is chosen."""
    now_on = modules.speech_model()
    offered = ("id", "name", "maker", "licence", "languages", "about")
    return {
        "on": "speech" in modules.on(),
        # None: files that somebody put there and set in .env.
        "model": now_on and now_on["id"],
        "file": modules.speech_now()["ASR_MODEL_FILE"],
        "models": [
            {
                **{k: m[k] for k in offered},
                "bytes": m["model"]["bytes"] + m["projector"]["bytes"],
                "here": all((MODELS / p["file"]).exists() for p in files_of(m["id"])),
            }
            for m in modules.speech_models().values()
        ],
    }


def report(work=None, result=None):
    models = []
    for file, files in list(there().items())[:SHOWN]:
        seen = [(MODELS / f).stat() for f in files]
        newest = max(s.st_mtime for s in seen)
        at = dt.datetime.fromtimestamp(newest, dt.timezone.utc)
        models.append(
            {
                "file": file,
                "bytes": sum(s.st_size for s in seen),
                "files": len(files),
                "sha256": checksum(file) if len(files) == 1 else None,
                "at": at.isoformat(timespec="seconds"),
                "used_by": used_by(file),
            }
        )
    offered = ("id", "name", "quant", "maker", "licence", "about", "recommended")
    return {
        "models": models,
        "catalogue": [
            {
                **{k: m.get(k) for k in offered},
                "file": m["filename"],
                "bytes": m["approx_size_bytes"],
                "sha256": m["sha256"],
            }
            for m in catalogue().values()
        ],
        "folder": str(MODELS),
        "free_bytes": shutil.disk_usage(MODELS).free,
        "speech": speech(),
        "download": download(work),
        "result": result,
    }


def ask(said):
    """Gives the report to the Coordinator, and returns its answer."""
    command = ["bash", str(ROOT / "scripts" / "compose.sh"), "exec", "-T"]
    done = subprocess.run(
        [*command, "langgraph-server", "python", "server_console.py", "models"],
        input=json.dumps(said),
        capture_output=True,
        text=True,
        timeout=ASK_SECONDS,
    )
    if done.returncode:
        last = done.stderr.strip().splitlines()[-1:] or ["no reason given"]
        raise RuntimeError(f"the Coordinator didn't answer: {last[0][:300]}")
    return json.loads(done.stdout)


def visit(work):
    """One visit to the Coordinator, and what it orders."""
    # What the last order did, if the Coordinator was away at its end. Else it
    # would give the same order again.
    answer = ask(report(work, _kept("result.json", None)))
    _keep("result.json", None)
    order = answer.get("order")
    if order:
        _keep("result.json", do(order, work))
    return bool(order)


def main():
    parser = argparse.ArgumentParser(description="The server's side of the models page")
    parser.add_argument("--show", action="store_true", help="print the report only")
    if parser.parse_args().show:
        print(json.dumps(report(), indent=2))
        return 0
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # the last one is still at work
    work, silent = None, None
    while True:
        try:
            again, silent = visit(work), None
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
            again, silent = False, e  # a download goes on without the Coordinator
        if work and not work.is_alive():
            ended(work)
            work, again = None, True
        if work is None:
            work = next_work()
            if work:
                work.start()
            elif not again:
                break
        if work:
            work.join(1 if again else VISIT_SECONDS)
    if silent:
        print(f"model-console: {silent}", file=sys.stderr)
    return 1 if silent else 0


if __name__ == "__main__":
    sys.exit(main())
