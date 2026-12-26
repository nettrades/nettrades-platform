"""What surrounds the Coordinator's updater (#11, ADR-041): the files of a
release, the scripts that the updater calls, and its systemd units.

The updater itself is tested in Go (nettrades-updater/internal/updater), and
with real Docker by scripts/test-coordinator-update.sh.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import tarfile

import pytest
import yaml

from conftest import REPO

SCRIPTS = REPO / "scripts"
SPEC = importlib.util.spec_from_file_location(
    "coordinator_release", SCRIPTS / "release" / "coordinator_release.py"
)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)

DIGEST = "sha256:" + "a" * 64
COMPOSE = yaml.safe_load((REPO / "deploy/docker/docker-compose.yaml").read_text())
BUILT = sorted(n for n, s in COMPOSE["services"].items() if "build" in s)


def arguments(tmp_path, built=None, **more) -> list[str]:
    for arch in ("amd64", "arm64"):
        (tmp_path / arch).write_bytes(b"program for " + arch.encode())
    args = ["--version", "1.2.0", "--min-from-version", "1.0.0"]
    args += ["--disk-bytes", "9", "--published", "2027-01-02T03:04:05Z"]
    args += ["--updater", f"amd64={tmp_path}/amd64"]
    args += ["--updater", f"arm64={tmp_path}/arm64"]
    for service in BUILT if built is None else built:
        args += ["--image", f"{service}=ghcr.io/example/{service}@{DIGEST}"]
    for name, value in more.items():
        args += [f"--{name}", value]
    return args


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("release")
    release.main([*arguments(tmp), "--out", str(tmp / "out")])
    return tmp


def bundle(folder) -> tarfile.TarFile:
    raw = (folder / "nettrades-coordinator-1.2.0.tar.gz").read_bytes()
    return tarfile.open(fileobj=io.BytesIO(raw))


def test_the_description_covers_the_bundle_and_every_image(made):
    manifest = json.loads((made / "out" / "coordinator-release.json").read_text())
    raw = (made / "out" / manifest["bundle"]["name"]).read_bytes()
    assert manifest["bundle"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert manifest["bundle"]["size"] == len(raw)
    assert (manifest["version"], manifest["channel"]) == ("1.2.0", "stable")
    for service in COMPOSE["services"].values():
        if "build" not in service:
            assert release.default_image(service["image"]) in manifest["images"]
    assert all(release.WITH_DIGEST.fullmatch(i) for i in manifest["images"])
    offer = json.loads((made / "out" / "coordinator-stable.json").read_text())
    assert offer == {"releases": [{"version": "1.2.0", "percent": 10}]}
    assert "changes" not in manifest


def test_a_new_major_version_says_what_changes_and_keeps_the_older_one(tmp_path):
    published = tmp_path / "published.json"
    older = [{"version": "1.9.0", "percent": 100}, {"version": "0.9.0", "percent": 5}]
    published.write_text(json.dumps({"releases": older}))
    more = {"version": "2.0.0", "list": str(published)}
    out = ["--out", str(tmp_path / "out")]
    with pytest.raises(SystemExit, match="--change"):
        release.main([*arguments(tmp_path, **more), *out])
    release.main(
        [*arguments(tmp_path, **more, change="Sign-in looks different."), *out]
    )
    manifest = json.loads((tmp_path / "out/coordinator-release.json").read_text())
    assert manifest["changes"] == ["Sign-in looks different."]
    offer = json.loads((tmp_path / "out/coordinator-stable.json").read_text())
    assert offer == {"releases": [{"version": "2.0.0", "percent": 10}, *older]}


def test_a_newer_release_takes_the_place_of_the_one_before_it(tmp_path):
    published = tmp_path / "published.json"
    published.write_text(
        '{"releases": [{"version": "2.0.0", "percent": 50}, {"version": "1.1.0", "percent": 9}]}'
    )
    release.main(
        [
            *arguments(tmp_path, list=str(published)),
            "--out",
            str(tmp_path / "out"),
        ]
    )
    offer = json.loads((tmp_path / "out/coordinator-stable.json").read_text())
    assert offer["releases"] == [
        {"version": "2.0.0", "percent": 50},
        {"version": "1.2.0", "percent": 10},
    ]


def test_the_bundle_has_the_programs_and_nothing_of_an_installation(made):
    with bundle(made / "out") as tar:
        members = {m.name: m for m in tar}
        assert all(m.isfile() for m in members.values())
        listed = tar.extractfile("RELEASE-FILES").read().decode().split()
        assert listed == sorted(members)
        assert tar.extractfile("VERSION").read() == b"1.2.0\n"
        placed = yaml.load(
            tar.extractfile("deploy/docker/docker-compose.release.yaml").read(),
            Loader=type("Any", (yaml.SafeLoader,), {}),
        )
    for name in ("scripts/compose.sh", "scripts/nettrades-updater"):
        assert members[name].mode == 0o755
    assert members["bin/nettrades-updater-amd64"].mode == 0o755
    assert "deploy/docker/.env" not in members
    assert not [n for n in members if n.startswith("src/")]
    assert sorted(placed["services"]) == BUILT


yaml.SafeLoader.add_constructor("!reset", lambda loader, node: "reset")


def test_no_service_of_a_release_is_built_on_the_computer(made):
    with bundle(made / "out") as tar:
        text = tar.extractfile("deploy/docker/docker-compose.release.yaml").read()
    placed = yaml.safe_load(text)["services"]
    for service in BUILT:
        assert placed[service]["build"] == "reset"
        assert placed[service]["image"].endswith("@" + DIGEST)


def test_the_same_commit_gives_the_same_bytes(made, tmp_path):
    release.main([*arguments(tmp_path), "--out", str(tmp_path / "out")])
    for file in (made / "out").iterdir():
        assert file.read_bytes() == (tmp_path / "out" / file.name).read_bytes()


@pytest.mark.parametrize(
    "change",
    [
        {"built": BUILT[1:]},
        {"built": [*BUILT, "postgres"]},
        {"image": f"{BUILT[0]}=again@{DIGEST}"},
        {"version": "1.2"},
        {"updater": "amd64=/again"},
    ],
)
def test_an_incomplete_release_is_not_made(change, tmp_path):
    with pytest.raises(SystemExit) as stopped:
        release.main([*arguments(tmp_path, **change), "--out", str(tmp_path / "out")])
    assert isinstance(stopped.value.code, str)
    assert not (tmp_path / "out").exists()


def test_an_image_without_a_digest_is_refused(tmp_path):
    args = arguments(tmp_path, built=BUILT[1:])
    args += ["--image", f"{BUILT[0]}=ghcr.io/example/x:latest"]
    with pytest.raises(SystemExit, match="without a digest"):
        release.main([*args, "--out", str(tmp_path / "out")])


# --- The scripts that the updater calls ---------------------------------------


@pytest.fixture
def installed(tmp_path):
    """A folder with the real scripts, and a docker that says how it is called."""
    root = tmp_path / "an installation"
    (root / "scripts" / "lib").mkdir(parents=True)
    (root / "deploy" / "docker").mkdir(parents=True)
    for name in (
        "compose.sh",
        "update-gate.sh",
        "modules.py",
        "nettrades",
        "nettrades-updater",
    ):
        (root / "scripts" / name).write_bytes((SCRIPTS / name).read_bytes())
    catalogue = "deploy/docker/catalogue.json"
    (root / catalogue).write_bytes((SCRIPTS.parent / catalogue).read_bytes())
    (root / "deploy/docker/.env").write_text("COMPOSE_PROFILES=models\n")
    lib = "lib/compose-gpu.sh"
    (root / "scripts" / lib).write_bytes((SCRIPTS / lib).read_bytes())
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "nvidia-smi").write_text("#!/bin/bash\nexit 1\n")
    (stubs / "docker").write_text(
        '#!/bin/bash\nprintf "%s\\n" "$@" >> "$CALLS"\nprintf "%s" "${ANSWER:-}"\n'
    )
    for stub in stubs.iterdir():
        stub.chmod(0o755)

    def run(script: str, *args: str, **env: str):
        (tmp_path / "calls").write_text("")
        done = subprocess.run(
            ["bash", str(root / "scripts" / script), *args],
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(
                os.environ,
                PATH=f"{stubs}:{os.environ['PATH']}",
                CALLS=str(tmp_path / "calls"),
                **env,
            ),
        )
        return done, (tmp_path / "calls").read_text().splitlines()

    return root, run


def test_compose_uses_the_images_of_an_installed_release(installed):
    root, run = installed
    folder = root / "deploy" / "docker"
    done, called = run("compose.sh", "config", "--images", ANSWER="one\ntwo\n")
    # Only what docker compose says is on standard output.
    assert (done.returncode, done.stdout) == (0, "one\ntwo\n")
    main = str(folder / "docker-compose.yaml")
    common = ["--project-directory", str(folder), "config", "--images"]
    assert called == ["compose", "-f", main, *common]

    file = folder / "docker-compose.release.yaml"
    file.write_text("services: {}\n")
    _, called = run("compose.sh", "config", "--images")
    assert called == ["compose", "-f", main, "-f", str(file), *common]


def test_compose_can_read_a_new_releases_files_for_this_installation(installed):
    root, run = installed
    _, called = run("compose.sh", "ps", NETTRADES_COMPOSE_DIR="/opt/n/deploy/docker")
    assert called[-3:] == ["--project-directory", "/opt/n/deploy/docker", "ps"]
    assert str(root / "deploy/docker/docker-compose.yaml") in called


@pytest.mark.parametrize(
    "checks,answer,code,says",
    [
        ("exit 0", '{"choices":[]}', 0, "the model answers"),
        ("exit 0", '{"error":"loading"}', 1, "The model doesn't answer"),
        ("echo ' ✓ one'; echo ' ✗ two is down'; exit 1", "", 1, "two is down"),
    ],
)
def test_the_gate(installed, checks, answer, code, says):
    root, run = installed
    (root / "scripts" / "verify-deployment.sh").write_text(checks + "\n")
    done, called = run("update-gate.sh", ANSWER=answer)
    assert done.returncode == code
    assert says in done.stdout + done.stderr
    assert "✓ one" not in done.stdout + done.stderr
    assert ("llama-cpp" in called) == (checks == "exit 0")


def test_the_gate_asks_no_model_where_there_is_none(installed):
    root, run = installed
    (root / "scripts" / "verify-deployment.sh").write_text("exit 0\n")
    (root / "deploy/docker/.env").write_text("COMPOSE_PROFILES=documents\n")
    done, called = run("update-gate.sh", ANSWER="")
    assert done.returncode == 0 and "on other computers" in done.stdout
    assert "llama-cpp" not in called

    # Not knowing it is no reason to pass.
    (root / "deploy/docker/catalogue.json").unlink()
    done, _ = run("update-gate.sh", ANSWER='{"choices":[]}')
    assert done.returncode == 1 and "can't be read" in done.stderr


def test_nettrades_upgrade_uses_the_updater_of_a_release(installed):
    root, run = installed
    (root / "bin").mkdir()
    for arch in ("amd64", "arm64"):
        program = root / "bin" / f"nettrades-updater-{arch}"
        program.write_text('#!/bin/bash\nprintf "%s|" "$@"\n')
        program.chmod(0o755)
    for args, passed in {
        ("upgrade", "--dry-run"): f"upgrade|--root={root}|--dry-run|",
        ("rollback",): f"rollback|--root={root}|",
        ("updates", "--json"): f"status|--root={root}|--json|",
    }.items():
        done, _ = run("nettrades", *args)
        assert (done.returncode, done.stdout) == (0, passed), done.stderr


def test_a_checkout_has_no_updater(installed):
    _, run = installed
    done, _ = run("nettrades-updater", "run")
    assert done.returncode == 1
    assert "nettrades-setup.sh --upgrade" in done.stderr


# --- systemd ------------------------------------------------------------------


@pytest.fixture
def schedule(tmp_path):
    root = tmp_path / "nettrades"
    (root / "deploy").mkdir(parents=True)
    (root / "deploy" / "systemd").symlink_to(REPO / "deploy" / "systemd")
    units = tmp_path / "units"
    units.mkdir()
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
    (stubs / "systemctl").write_text('#!/bin/bash\necho "$*" >> "$CALLS"\n')
    for stub in stubs.iterdir():
        stub.chmod(0o755)

    def run(systemd: bool = True):
        (tmp_path / "calls").write_text("")
        script = (
            f'source "{SCRIPTS}/lib/backup-timer.sh"\n'
            f'source "{SCRIPTS}/lib/updater-timer.sh"\n'
            f'nettrades_schedule_updates "{root}" deploy\n'
        )
        env = dict(
            os.environ,
            PATH=f"{stubs}:{os.environ['PATH']}",
            CALLS=str(tmp_path / "calls"),
            NETTRADES_SYSTEMD_UNIT_DIR=str(units),
            NETTRADES_SYSTEMD_RUN_DIR=str(tmp_path if systemd else tmp_path / "no"),
        )
        done = subprocess.run(
            ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60
        )
        assert done.returncode == 0, done.stderr
        return done.stdout, (tmp_path / "calls").read_text().splitlines()

    return root, units, run


def test_a_release_updates_itself(schedule):
    root, units, run = schedule
    (root / "bin").mkdir()
    says, calls = run()
    assert "Automatic updates: on" in says
    assert calls == [
        "daemon-reload",
        "enable nettrades-updater-recover.service",
        "enable --now nettrades-updater.timer",
    ]
    service = (units / "nettrades-updater.service").read_text()
    assert f"\nExecStart={root}/scripts/nettrades-updater run\n" in service
    assert "\nUser=deploy\n" in service
    assert all("@INSTALL_DIR@" not in u.read_text() for u in units.glob("*r.*"))
    # A second time nothing is written.
    assert "daemon-reload" not in run()[1]


def test_a_checkout_and_a_computer_without_systemd_are_left_alone(schedule):
    root, units, run = schedule
    assert run() == ("", [])
    (root / "bin").mkdir()
    says, calls = run(systemd=False)
    assert "scripts/nettrades upgrade" in says and calls == []
    (root / ".git").mkdir()
    assert run() == ("", [])
    assert not list(units.iterdir())


def test_the_nightly_backup_waits_for_an_update():
    unit = (REPO / "deploy/systemd/nettrades-backup.service").read_text()
    [after] = [li for li in unit.splitlines() if li.startswith("After=")]
    assert "nettrades-updater.service" in after
