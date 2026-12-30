#!/usr/bin/env python3
# =============================================================================
# FILE: scripts/model-console.py
# PURPOSE:
#   The server's side of the page "Models on this server" (#617). A timer starts
#   it every minute (deploy/systemd/nettrades-model-console.timer). It tells the
#   Coordinator which models are in deploy/docker/dynamo-data/models, takes at
#   most one order with it, and does what the order says:
#
#     search   look for models on Hugging Face
#     files    the files of one of them, with size and checksum
#     get      download a model of the Launcher's catalogue, or one of those files
#     pause    stop the download, and keep what is there
#     go_on    go on with it
#     cancel   stop it, and remove what is there of it
#     delete   remove a model from this server
#
#   WHY THIS WAY. The Coordinator runs in a container that can only read the
#   models, and it has no way to the server. So this program comes to it, as the
#   one for backups does (backup-console.py). An order has words to look for, or
#   names a model of the catalogue, a file of a repository or a file in the
#   folder: never an address, a checksum or a place.
#
#   A SEARCH asks Hugging Face, for GGUF models that need no account there. What
#   is downloaded then comes from there too: at the commit that the repository
#   has at that moment, with the SHA-256 that Hugging Face says for the file.
#   After a search the program stays for a while, so the next answer is quick.
#
#   A DOWNLOAD OF THE CATALOGUE comes from Hugging Face or, when that fails, from
#   ModelScope: the same file, at a fixed commit, with one pinned SHA-256. Every
#   file gets its name only when its checksum is right. A download goes on where it was after a pause, a lost
#   connection or a restart of the server. Nothing is downloaded that an
#   administrator didn't ask for.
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
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "deploy" / "docker" / ".env"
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
# The search (the Launcher's is launcher/hf-search.js, with the same rules).
API = "https://huggingface.co/api/models"
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}"
REPO = re.compile(f"{_NAME}/{_NAME}")
FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.gguf")
COMMIT = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
FOUND = 30  # repositories of one search
FILES = 100  # files of one repository
MAX_ANSWER = 2 * 1024 * 1024
ANSWER_SECONDS = 15
STAY_SECONDS = 180  # after a search: somebody is reading, and will go on
STAY_VISIT_SECONDS = 3
ASK_SECONDS = 60
VISIT_SECONDS = 10  # between two visits while there is work
SILENT_SECONDS = 60  # a site that sends nothing for so long is left
TRIES = 5  # rounds over the sites that bring nothing, one after another
CHUNK = 1024 * 1024
KEEP_FREE = 5 * 1024**3  # the disk also holds the databases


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
    found = re.search(r"^MODEL_FILE=(.*)$", _env(), re.M)
    uses = []
    if found and found[1].strip().strip("'\"") == file:
        uses.append("engine")
    if file.startswith("audar-asr/"):
        uses.append("speech")
    return uses


def _env():
    try:
        return ENV_FILE.read_text()
    except OSError:
        return ""


# -----------------------------------------------------------------------------
# Models that aren't in the catalogue
# -----------------------------------------------------------------------------
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def asked(path):
    """What Hugging Face answers, as JSON."""
    request = urllib.request.Request(API + path, headers={"User-Agent": "nettrades"})
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=ANSWER_SECONDS) as answer:
            raw = answer.read(MAX_ANSWER + 1)
        if len(raw) > MAX_ANSWER:
            raise Failed("no_search", "the answer is too long")
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        raise Failed("no_search", f"HTTP {e.code}") from None
    except (OSError, ValueError) as e:
        why = getattr(e, "reason", None) or type(e).__name__
        raise Failed("no_search", str(why)[:300]) from None


def licence_of(meta):
    tags = meta.get("tags") or []
    names = [t[8:] for t in tags if isinstance(t, str) and t.startswith("license:")]
    return names[0][:60] if names else ""


def search(words):
    """Repositories with GGUF files that need no account, the most used first."""
    if not isinstance(words, str) or not 1 <= len(words) <= 100:
        raise Failed("unknown_order")
    about = ("downloads", "likes", "tags", "gated", "private")
    query = [("search", words), ("filter", "gguf"), ("sort", "downloads")]
    query += [("limit", FOUND), *(("expand[]", a) for a in about)]
    found = asked("?" + urllib.parse.urlencode(query))
    return [
        {
            "repo": m["id"],
            "downloads": int(m.get("downloads") or 0),
            "licence": licence_of(m),
        }
        for m in found[:FOUND]
        if REPO.fullmatch(m["id"])
        and m.get("gated") is False
        and m.get("private") is False
    ]


def files_of(repo):
    """The models of a repository that are one file, at its commit of now."""
    if not isinstance(repo, str) or not REPO.fullmatch(repo):
        raise Failed("unknown_model")
    meta = asked(f"/{repo}")
    if meta.get("gated") is not False or meta.get("private") is not False:
        raise Failed("needs_account")
    commit = meta["sha"]
    if not COMMIT.fullmatch(commit):
        raise Failed("no_search", "no commit")
    out = []
    for f in asked(f"/{repo}/tree/{commit}"):
        name, held = f.get("path", ""), f.get("lfs") or {}
        # A part of a model, and what a model needs beside it to see, are no
        # models of their own.
        if (
            FILE.fullmatch(name)
            and not PART.search(name[: -len(".gguf")])
            and "mmproj" not in name.lower()
            and SHA256.fullmatch(held.get("oid", ""))
            and int(held.get("size", 0)) > 0
        ):
            out.append({"file": name, "bytes": held["size"], "sha256": held["oid"]})
    out.sort(key=lambda f: f["bytes"])
    return {"commit": commit, "licence": licence_of(meta), "files": out[:FILES]}


def model_of(name):
    """What is needed to download it. name: the id of a model of the catalogue,
    or <repository>/<file>."""
    known = catalogue().get(name)
    if known or not isinstance(name, str) or name.count("/") != 2:
        return known
    repo, file = name.rsplit("/", 1)
    there_now = files_of(repo)
    found = next((f for f in there_now["files"] if f["file"] == file), None)
    return found and {
        "id": name,
        "name": file[: -len(".gguf")],
        "repo": repo,
        "filename": file,
        "commits": {"huggingface": there_now["commit"]},
        "sha256": found["sha256"],
        "approx_size_bytes": found["bytes"],
    }


def coming():
    """The model that is being downloaded: of the catalogue, or as it was found."""
    going = _kept("download.json", None) or {}
    return going.get("found") or catalogue().get(going.get("model"))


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
        target = MODELS / self.model["filename"]
        if target.exists():
            raise Failed("name_taken", self.model["filename"])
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
        try:
            os.link(self.part, target)  # never over a file that came meanwhile
        except FileExistsError:
            raise Failed("name_taken", self.model["filename"]) from None
        self.part.unlink()
        remember(self.model["filename"], self.model["sha256"])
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


# -----------------------------------------------------------------------------
# The orders
# -----------------------------------------------------------------------------
def do(order, work):
    """Does what the order says. Returns the result for the page. A download
    only begins or ends here (download.json); next_work() runs it."""
    what, model = order.get("what"), order.get("model")
    result = {"id": order["id"], "what": what, "model": model, "ok": True}
    if "words" in order:
        result["words"] = order["words"]
    now_on = _kept("download.json", None)
    try:
        if what == "search":
            result["found"] = search(order.get("words"))
        elif what == "files":
            result |= files_of(model)
        elif what == "get":
            if now_on:
                raise Failed("busy")
            known = model_of(model)
            if known is None:
                raise Failed("unknown_model")
            if (MODELS / known["filename"]).exists():
                raise Failed("name_taken", known["filename"])
            found = {} if model in catalogue() else {"found": known}
            _keep("download.json", {"model": model, **found})
        elif what in ("pause", "go_on", "cancel"):
            if not now_on:
                raise Failed("no_download")
            if isinstance(work, Download):
                work.end()
                if work.done:  # it became complete in the meantime
                    raise Failed("complete")
            if what == "cancel":
                shutil.rmtree(MODELS / COMING, ignore_errors=True)
                _keep("download.json", None)
            else:
                paused = {"paused": True} if what == "pause" else {}
                _keep("download.json", {**_which(now_on), **paused})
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


def _which(going):
    return {k: going[k] for k in ("model", "found") if k in going}


def next_work():
    """The download that isn't complete, or a file without a checksum."""
    going = _kept("download.json", None)
    if going and not going.get("paused") and not going.get("code"):
        model = coming()
        if model:
            return Download(model)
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
        now_on = _which(_kept("download.json", {"model": work.model["id"]}))
        _keep("download.json", {**now_on, "code": code, "detail": detail})
    elif work.done:
        _keep("download.json", None)
        shutil.rmtree(MODELS / COMING, ignore_errors=True)


# -----------------------------------------------------------------------------
# The report
# -----------------------------------------------------------------------------
def download(work):
    going = _kept("download.json", None)
    if not going:
        return None
    model = coming() or {}
    runs = isinstance(work, Download)
    part = MODELS / COMING / f"{model.get('sha256')}.part"
    have = work.have if runs else part.stat().st_size if part.exists() else 0
    failed = going.get("code")
    return {
        "model": going["model"],
        "name": model.get("name", going["model"]),
        "bytes": have,
        "size": model.get("approx_size_bytes"),
        "state": "failed" if failed else "paused" if going.get("paused") else "runs",
        "code": failed,
        "detail": going.get("detail", ""),
        "speed": work.speed() if runs else None,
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
    """One visit to the Coordinator, and what it orders. Returns what it was."""
    # What the last order did, if the Coordinator was away at its end. Else it
    # would give the same order again.
    answer = ask(report(work, _kept("result.json", None)))
    _keep("result.json", None)
    order = answer.get("order")
    if order:
        _keep("result.json", do(order, work))
    return order["what"] if order else None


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
    work, silent, until = None, None, 0
    while True:
        try:
            again, silent = visit(work), None
            if again in ("search", "files"):
                until = time.monotonic() + STAY_SECONDS
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
            again, silent, until = (
                None,
                e,
                0,
            )  # a download goes on without the Coordinator
        if work and not work.is_alive():
            ended(work)
            work, again = None, "ended"
        if work is None:
            work = next_work()
            if work:
                work.start()
            elif not again and time.monotonic() >= until:
                break
        stays = STAY_VISIT_SECONDS if time.monotonic() < until else VISIT_SECONDS
        if work:
            work.join(1 if again else stays)
        elif not again:
            time.sleep(stays)
    if silent:
        print(f"model-console: {silent}", file=sys.stderr)
    return 1 if silent else 0


if __name__ == "__main__":
    sys.exit(main())
