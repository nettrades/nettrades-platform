"""scripts/backup.sh and scripts/restore.sh, end to end, with Docker.

The scripts run in a throwaway copy of the repository layout, against a
small Compose project with its own name, so a developer's running stack is
never touched. The cycle is: seed data, back up, damage everything, restore,
and check that the platform is back to the backed-up state, while the model
files that are on disk are kept, not backed up and not overwritten.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tarfile
import uuid
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]

COMPOSE = """\
services:
  postgres:
    image: postgres:16-alpine
    environment:
      - POSTGRES_USER=odoo
      - POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U odoo"]
      interval: 1s
      timeout: 3s
      retries: 60
  # backup.sh and restore.sh read and write volumes with this image.
  valkey:
    image: VALKEY_IMAGE
    init: true
    command: ["sleep", "infinity"]
  app:
    image: alpine:3.20
    command: ["sleep", "infinity"]
    volumes:
      - app_data:/data
      - ./dynamo-data/models:/models:ro
volumes:
  postgres_data: {}
  app_data: {}
"""


def platforms(service: str) -> str:
    """The image that the platform's own Compose file has for a service."""
    compose = (REPO / "deploy/docker/docker-compose.yaml").read_text()
    return yaml.safe_load(compose)["services"][service]["image"]


def _docker_ok() -> bool:
    try:
        return (
            subprocess.run(
                ["docker", "info"], capture_output=True, timeout=20
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = [
    pytest.mark.skipif(not _docker_ok(), reason="needs a working Docker daemon"),
    pytest.mark.timeout(900),
]


class Stack:
    def __init__(self, root: Path):
        self.root = root
        self.project = "ntbr" + uuid.uuid4().hex[:10]
        self.env = {**os.environ, "COMPOSE_PROJECT_NAME": self.project, "AUTO": "true"}
        self.dd = root / "deploy/docker"

    def compose(self, *args, check=True):
        return subprocess.run(
            ["docker", "compose", "-f", str(self.dd / "docker-compose.yaml"), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=check,
            timeout=300,
        )

    def psql(self, sql: str, db: str = "nettrades_infra") -> str:
        r = self.compose(
            "exec", "-T", "postgres", "psql", "-U", "odoo", "-d", db, "-tAc", sql
        )
        return r.stdout.strip()

    def app(self, cmd: str) -> str:
        return self.compose("exec", "-T", "app", "sh", "-c", cmd).stdout.strip()

    def script(self, name: str, *args):
        return subprocess.run(
            ["bash", str(self.root / "scripts" / name), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=600,
        )


@pytest.fixture
def stack(tmp_path):
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    for f in ("backup.sh", "restore.sh", "init-openbao.sh"):
        shutil.copy(REPO / "scripts" / f, root / "scripts" / f)
    shutil.copytree(REPO / "scripts/lib", root / "scripts/lib")
    dd = root / "deploy/docker"
    (dd / "dynamo-data/models").mkdir(parents=True)
    (dd / "docker-compose.yaml").write_text(
        COMPOSE.replace("VALKEY_IMAGE", platforms("valkey"))
    )
    (dd / ".env").write_text("POSTGRES_PASSWORD=test-pw\n")
    s = Stack(root)
    # A volume that only shares the SHORT name with the project's app_data.
    # The old backup.sh tarred this one instead of the project's volume.
    decoy = "app_data"
    pre_existing_decoy = (
        subprocess.run(
            ["docker", "volume", "inspect", decoy], capture_output=True
        ).returncode
        == 0
    )
    if not pre_existing_decoy:
        subprocess.run(
            ["docker", "volume", "create", decoy], check=True, capture_output=True
        )
    try:
        s.compose("up", "-d", "--wait")
        yield s
    finally:
        s.compose("down", "-v", "--remove-orphans", check=False)
        if not pre_existing_decoy:
            subprocess.run(["docker", "volume", "rm", "-f", decoy], capture_output=True)


def seed(s: Stack):
    s.psql("CREATE DATABASE nettrades_infra", db="postgres")
    s.psql("CREATE TABLE t (v text); INSERT INTO t VALUES ('before')")
    s.app("echo v1 > /data/state.txt")
    (s.dd / "dynamo-data/engine.txt").write_text("f1")
    (s.dd / "dynamo-data/models/a.gguf").write_bytes(b"A" * 1_000_000)
    (s.dd / "dynamo-data/models/b.gguf").write_bytes(b"B" * 1000)


def only_backup(bk: Path) -> Path:
    files = sorted(bk.iterdir())
    archives = [
        p
        for p in files
        if p.name.startswith("nettrades-backup-") and p.name.endswith(".tar.gz")
    ]
    assert len(archives) == 1, [p.name for p in files]
    return archives[0]


def test_backup_then_restore_returns_to_a_working_state_and_keeps_models(
    stack, tmp_path
):
    s = stack
    seed(s)
    bk = tmp_path / "backups"

    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    archive = only_backup(bk)
    assert not [p for p in bk.iterdir() if p.is_dir() or p.name.endswith(".partial")]
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600  # it contains .env

    with tarfile.open(archive) as t:
        names = t.getnames()
        inner_names = []
        for n in names:
            if n.endswith(".tar.gz"):
                with tarfile.open(fileobj=t.extractfile(n)) as inner_tar:
                    inner_names += inner_tar.getnames()
        assert not [
            n for n in names + inner_names if n.endswith(".gguf")
        ], "models must not be in the backup"
        manifest = next(n for n in names if n.endswith("config/models-manifest.tsv"))
        listed = t.extractfile(manifest).read().decode()
        assert "a.gguf" in listed and "b.gguf" in listed
        vols = sorted(
            Path(n).name for n in names if "/volumes/" in n and n.endswith(".tar.gz")
        )
        # The project's app_data volume (not the decoy); Postgres is in the dump.
        assert vols == ["app_data.tar.gz"]
        inner = t.extractfile(
            next(n for n in names if n.endswith("volumes/app_data.tar.gz"))
        )
        with tarfile.open(fileobj=inner) as v:
            assert v.extractfile("./state.txt").read() == b"v1\n"

    # Damage everything.
    s.psql("UPDATE t SET v = 'after'; INSERT INTO t VALUES ('extra')")
    s.app("echo v2 > /data/state.txt")
    (s.dd / "dynamo-data/engine.txt").unlink()
    (s.dd / "dynamo-data/models/a.gguf").write_bytes(b"Z" * 10)  # the current model
    (s.dd / "dynamo-data/models/b.gguf").unlink()

    r = s.script("restore.sh", str(archive), "--auto")
    out = r.stdout + r.stderr
    assert r.returncode == 0, out

    assert s.psql("SELECT string_agg(v, ',') FROM t") == "before"
    assert s.app("cat /data/state.txt") == "v1"
    assert (s.dd / "dynamo-data/engine.txt").read_text() == "f1"
    # Models on disk are kept as they are; missing ones are reported.
    assert (s.dd / "dynamo-data/models/a.gguf").read_bytes() == b"Z" * 10
    assert not (s.dd / "dynamo-data/models/b.gguf").exists()
    assert "b.gguf" in out and "missing" in out.lower()
    # A safety dump of the state before the restore is kept next to the backup.
    assert list(bk.glob("pre-restore-*.sql.gz"))
    states = s.compose("ps", "--format", "{{.Service}} {{.State}}").stdout.split("\n")
    assert sorted(x for x in states if x) == [
        "app running",
        "postgres running",
        "valkey running",
    ]


def test_backup_refuses_to_start_without_enough_free_space(stack, tmp_path):
    s = stack
    seed(s)
    bk = tmp_path / "backups"
    s.env["NETTRADES_BACKUP_RESERVE_BYTES"] = str(10**18)
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode != 0
    assert "not enough free space" in (r.stdout + r.stderr).lower()
    assert not bk.exists() or not list(bk.glob("nettrades-backup-*"))


def test_old_copies_at_the_other_place_are_removed_across_archives(stack, tmp_path):
    """Every archive has a name of its own, and restic applies the rule for old
    copies to each path by itself unless it is told to group by computer."""
    s = stack
    seed(s)
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "restic").write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/restic.log\n')
    (tools / "restic").chmod(0o755)
    s.env["PATH"] = f"{tools}:{s.env['PATH']}"
    with (s.dd / ".env").open("a") as env:
        env.write("BACKUP_REPOSITORY=/elsewhere\nBACKUP_PASSWORD=x\n")
    r = s.script("backup.sh", "--auto", "--remote", "--output-dir", str(tmp_path / "b"))
    assert r.returncode == 0, r.stdout + r.stderr
    calls = (tmp_path / "restic.log").read_text().splitlines()
    forget = next(c.split() for c in calls if c.startswith("forget"))
    assert forget[forget.index("--group-by") + 1] == "host"
    assert forget[forget.index("--tag") + 1] == "nettrades"
    for keep in (
        ["--keep-daily", "7"],
        ["--keep-weekly", "4"],
        ["--keep-monthly", "12"],
    ):
        assert forget[forget.index(keep[0]) + 1] == keep[1]


def test_restore_with_a_recovery_kit_puts_the_key_files_back(stack, tmp_path):
    """#235: backup.sh reminds about the recovery kit; restore.sh
    --recovery-kit checks the kit before changing anything, then restores
    the key files the backup does not hold."""
    import sys

    s = stack
    seed(s)
    shutil.copy(REPO / "scripts" / "recovery-kit.sh", s.root / "scripts")
    (s.root / "src" / "core").mkdir(parents=True)
    shutil.copy(REPO / "src" / "core" / "recovery_kit.py", s.root / "src" / "core")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python3").symlink_to(sys.executable)  # has cryptography
    s.env["PATH"] = f"{bindir}:{s.env['PATH']}"
    (s.dd / "secrets" / "unseal").mkdir(parents=True)
    (s.dd / "secrets" / "unseal" / "openbao_unseal").write_text("unseal-key\n")
    (s.dd / "secrets" / "node-tls-ca").mkdir()
    (s.dd / "secrets" / "node-tls-ca" / "ca.key").write_text("ca-key\n")
    (s.dd / "secrets" / "node-tls").mkdir()
    (s.dd / "secrets" / "node-tls" / "ca.crt").write_text("the authority\n")
    # In place of the script that makes the certificate: what it was asked, and
    # what it found, because it needs the key files and the restored .env.
    (s.root / "scripts" / "init-node-tls.sh").write_text(
        'cd "$(dirname "$0")/../deploy/docker"\n'
        'echo "$* $(cat secrets/node-tls-ca/ca.key .env | tr "\\n" " ")" >> took-over\n'
    )
    bk = tmp_path / "backups"
    pf = tmp_path / "pass"
    pf.write_text("a long enough passphrase\n")

    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "No recovery kit" in r.stdout + r.stderr
    archive = only_backup(bk)
    with tarfile.open(archive) as t:
        assert not [n for n in t.getnames() if "openbao_unseal" in n]

    r = s.script(
        "recovery-kit.sh",
        "create",
        "--output-dir",
        str(bk),
        "--passphrase-file",
        str(pf),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    kit = next(bk.glob("nettrades-recovery-kit-*.ntkit"))
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0 and "recovery kit" not in (r.stdout + r.stderr).lower()
    archive = sorted(bk.glob("nettrades-backup-*.tar.gz"))[-1]

    # A new computer: no key files.
    shutil.rmtree(s.dd / "secrets")

    # A wrong passphrase stops the restore before anything changes.
    wrong = tmp_path / "wrong"
    wrong.write_text("not the passphrase at all\n")
    s.env["NETTRADES_RECOVERY_PASSPHRASE_FILE"] = str(wrong)
    r = s.script("restore.sh", str(archive), "--auto", "--recovery-kit", str(kit))
    assert r.returncode != 0 and "Nothing was changed" in r.stdout + r.stderr
    assert not (s.dd / "secrets").exists()
    states = s.compose("ps", "--format", "{{.Service}} {{.State}}").stdout.split("\n")
    assert sorted(x for x in states if x) == [
        "app running",
        "postgres running",
        "valkey running",
    ]

    s.env["NETTRADES_RECOVERY_PASSPHRASE_FILE"] = str(pf)
    r = s.script("restore.sh", str(archive), "--auto", "--recovery-kit", str(kit))
    assert r.returncode == 0, r.stdout + r.stderr
    assert (s.dd / "secrets/unseal/openbao_unseal").read_text() == "unseal-key\n"
    assert (s.dd / "secrets/node-tls-ca/ca.key").read_text() == "ca-key\n"
    assert stat.S_IMODE((s.dd / "secrets").stat().st_mode) == 0o700
    # #669: this one is in force now, and not the computer that the kit is from.
    said = (s.dd / "took-over").read_text()
    assert said == "--take-over ca-key POSTGRES_PASSWORD=test-pw \n"
    # The backup's .env is the one kept: it matches the restored databases.
    assert (s.dd / ".env").read_text() == "POSTGRES_PASSWORD=test-pw\n"


# ---- OpenBao's snapshot and encrypted archives (#614) --------------------------
OPENBAO = """\
  openbao:
    image: {image}
    cap_add: [IPC_LOCK]
    environment:
      BAO_ADDR: http://127.0.0.1:8200
      BAO_LOCAL_CONFIG: |
        disable_mlock = true
        storage "raft" {{
          path = "/openbao/file"
          node_id = "openbao-1"
          performance_multiplier = 1
        }}
        listener "tcp" {{
          address = "0.0.0.0:8200"
          cluster_address = "0.0.0.0:8201"
          tls_disable = 1
        }}
        api_addr = "http://openbao:8200"
        cluster_addr = "http://openbao:8201"
    command: ["server", "-config=/openbao/config/local.json"]
    volumes:
      - openbao_data:/openbao/file
"""


@pytest.fixture
def with_openbao(stack):
    """The stack, with the OpenBao that the platform runs."""
    s = stack
    seed(s)
    real = (REPO / "deploy/docker/docker-compose.yaml").read_text()
    image = real.split("\n  openbao:\n", 1)[1].split("image: ", 1)[1].split("\n", 1)[0]
    text = (s.dd / "docker-compose.yaml").read_text()
    text = text.replace(
        "\nvolumes:\n", "\n" + OPENBAO.format(image=image) + "volumes:\n"
    )
    (s.dd / "docker-compose.yaml").write_text(text + "  openbao_data: {}\n")
    s.compose("up", "-d", "--wait")
    s.env["HOME"] = str(s.root.parent)  # where encrypted archives are put together
    r = s.script("init-openbao.sh", "ensure")
    assert r.returncode == 0, r.stdout + r.stderr
    return s


def put(s: Stack, name: str, value: str):
    r = subprocess.run(
        ["bash", str(s.root / "scripts/init-openbao.sh"), "put", name],
        env=s.env,
        input=value,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def secrets_in(s: Stack) -> str:
    token = (s.dd / "secrets/app/openbao_token").read_text()
    return s.compose(
        *("exec", "-T", "-e", f"BAO_TOKEN={token}", "openbao", "bao", "kv", "get"),
        *("-mount=secret", "-format=json", "nettrades/global"),
    ).stdout


def test_an_encrypted_backup_opens_on_a_new_computer_with_the_kit(
    with_openbao, tmp_path
):
    import sys

    s = with_openbao
    shutil.copy(REPO / "scripts" / "recovery-kit.sh", s.root / "scripts")
    (s.root / "src" / "core").mkdir(parents=True)
    shutil.copy(REPO / "src" / "core" / "recovery_kit.py", s.root / "src" / "core")
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "python3").symlink_to(sys.executable)  # has cryptography
    s.env["PATH"] = f"{tools}:{s.env['PATH']}"
    put(s, "BEFORE", "one")
    bk = tmp_path / "backups"

    r = s.script("backup.sh", "--auto", "--encrypt", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OpenBao: snapshot made" in r.stdout
    archive = next(bk.glob("nettrades-backup-*"))
    assert archive.name.endswith(".tar.gz.gpg") and stat.S_IMODE(
        archive.stat().st_mode
    ) == (0o600)
    assert not tarfile.is_tarfile(archive)
    # The parts are gone, also where they were put together.
    left = [p.name for p in tmp_path.rglob("nettrades-backup-*")]
    assert left == [archive.name]

    secret = tmp_path / "pass"
    secret.write_text("a long enough passphrase\n")
    r = s.script(
        *("recovery-kit.sh", "create", "--output-dir", str(bk)),
        *("--passphrase-file", str(secret)),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    kit = next(bk.glob("*.ntkit"))
    put(s, "AFTER", "two")

    # A new computer: no key files, no data.
    shutil.rmtree(s.dd / "secrets")
    s.compose("down", "-v")
    r = s.script("restore.sh", str(archive), "--auto")
    assert r.returncode != 0 and "add --recovery-kit KIT" in r.stdout + r.stderr
    assert "Nothing was changed" in r.stdout + r.stderr

    damaged = bk / "nettrades-backup-damaged.tar.gz.gpg"
    whole = archive.read_bytes()
    damaged.write_bytes(whole[:-200] + bytes(200))
    s.env["NETTRADES_RECOVERY_PASSPHRASE_FILE"] = str(secret)
    r = s.script("restore.sh", str(damaged), "--auto", "--recovery-kit", str(kit))
    assert r.returncode != 0 and "Nothing was changed" in r.stdout + r.stderr
    assert not (s.dd / "secrets").exists()

    r = s.script("restore.sh", str(archive), "--auto", "--recovery-kit", str(kit))
    assert r.returncode == 0, r.stdout + r.stderr
    assert s.psql("SELECT v FROM t") == "before"
    held = secrets_in(s)
    assert "BEFORE" in held and "AFTER" not in held
    # Both go on: a secret can be stored, and the next backup made.
    put(s, "LATER", "three")


def test_a_closed_openbao_is_copied_as_it_is(with_openbao, tmp_path):
    s = with_openbao
    put(s, "BEFORE", "one")
    s.compose("restart", "openbao")  # closed until somebody opens it
    bk = tmp_path / "backups"
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    with tarfile.open(only_backup(bk)) as t:
        names = t.getnames()
    assert any(n.endswith("volumes/openbao_data.tar.gz") for n in names)
    assert not any(n.endswith("openbao.snap") for n in names)


def test_a_setting_that_is_not_clear_makes_no_backup(stack, tmp_path):
    s = stack
    (s.dd / ".env").write_text("POSTGRES_PASSWORD=test-pw\nBACKUP_ENCRYPT=maybe\n")
    r = s.script("backup.sh", "--auto", "--output-dir", str(tmp_path / "b"))
    assert r.returncode != 0 and "BACKUP_ENCRYPT" in r.stdout + r.stderr
    assert not list((tmp_path / "b").glob("nettrades-backup-*"))


def test_a_damaged_volume_stops_the_restore_before_it_starts(stack, tmp_path):
    """The archive around it is whole, so only reading the volume finds it."""
    s = stack
    seed(s)
    bk = tmp_path / "backups"
    r = s.script("backup.sh", "--auto", "--output-dir", str(bk))
    assert r.returncode == 0, r.stdout + r.stderr
    whole = only_backup(bk)
    s.app("echo v2 > /data/state.txt")

    parts = tmp_path / "parts"
    with tarfile.open(whole) as t:
        t.extractall(parts, filter="data")
    (volume,) = parts.glob("*/volumes/app_data.tar.gz")
    volume.write_bytes(volume.read_bytes()[:-9])
    damaged = tmp_path / whole.name
    with tarfile.open(damaged, "w:gz") as t:
        t.add(volume.parent.parent, volume.parent.parent.name)

    r = s.script("restore.sh", str(damaged), "--auto")
    out = r.stdout + r.stderr
    assert r.returncode == 1 and "app_data.tar.gz" in out
    assert "Nothing was changed" in out
    # Nothing was stopped, and what is there is as it was.
    assert s.app("cat /data/state.txt") == "v2"
    assert not list(tmp_path.glob("pre-restore-*"))
