"""recovery_kit.py: the passphrase-encrypted recovery kit (issue #235)."""

from __future__ import annotations

import io
import json
import os
import stat
import struct
import tarfile
from pathlib import Path

import pytest

import recovery_kit as rk

PASS = "correct horse battery staple"
# Fast key derivation for tests; the default is much slower on purpose.
FAST = 2**14


def _layout(root: Path) -> None:
    """A Coordinator's key files, as the scripts lay them out."""
    (root / "secrets" / "unseal").mkdir(parents=True)
    (root / "secrets" / "app").mkdir()
    (root / "secrets" / "node-tls-ca").mkdir()
    (root / "secrets" / "unseal" / "openbao_unseal").write_text("unseal-key\n")
    (root / "secrets" / "app" / "openbao_token").write_text("s.token\n")
    (root / "secrets" / "node-tls-ca" / "ca.key").write_bytes(b"\x00key\xff")
    (root / ".env").write_text("POSTGRES_PASSWORD=x\n")


def _files(root: Path, members) -> dict[str, bytes]:
    out = {}
    for m in members:
        p = root / m
        paths = [p] if p.is_file() else sorted(q for q in p.rglob("*") if q.is_file())
        for q in paths:
            out[str(q.relative_to(root))] = q.read_bytes()
    return out


def _make(tmp_path: Path) -> tuple[Path, Path]:
    src = tmp_path / "src"
    _layout(src)
    kit = tmp_path / "kit.ntkit"
    rk.create(src, ["secrets", ".env"], kit, PASS, n=FAST)
    return src, kit


def test_round_trip_gives_the_same_files_and_owner_only_modes(tmp_path):
    src, kit = _make(tmp_path)
    assert stat.S_IMODE(kit.stat().st_mode) == 0o600
    dst = tmp_path / "dst"
    dst.mkdir()
    restored = rk.open_kit(kit, dst, PASS)
    assert sorted(restored) == [".env", "secrets"]
    assert _files(dst, ["secrets", ".env"]) == _files(src, ["secrets", ".env"])
    for p in [dst / "secrets", *(dst / "secrets").rglob("*"), dst / ".env"]:
        want = 0o700 if p.is_dir() else 0o600
        assert stat.S_IMODE(p.stat().st_mode) == want, p


def test_info_reads_the_header_without_the_passphrase(tmp_path):
    _, kit = _make(tmp_path)
    info = rk.info(kit)
    assert info["format"] == rk.FORMAT
    assert info["kdf"]["name"] == "scrypt" and info["kdf"]["n"] == FAST
    assert info["created_at"].endswith("Z")
    # The header names no files and holds nothing secret.
    assert "openbao" not in json.dumps(info)


def test_open_keeps_the_current_files_under_a_suffix(tmp_path):
    src, kit = _make(tmp_path)
    dst = tmp_path / "dst"
    (dst / "secrets").mkdir(parents=True)
    (dst / "secrets" / "old").write_text("old")
    (dst / ".env").write_text("OLD=1\n")
    rk.open_kit(kit, dst, PASS, keep_suffix=".pre-restore-1")
    assert (dst / "secrets.pre-restore-1" / "old").read_text() == "old"
    assert (dst / ".env.pre-restore-1").read_text() == "OLD=1\n"
    assert (dst / ".env").read_text() == "POSTGRES_PASSWORD=x\n"
    assert not (dst / "secrets" / "old").exists()


def _refused(kit: Path, tmp_path: Path, passphrase: str = PASS) -> str:
    dst = tmp_path / "refused"
    dst.mkdir(exist_ok=True)
    with pytest.raises(rk.KitError) as e:
        rk.open_kit(kit, dst, passphrase)
    assert list(dst.iterdir()) == [], "something was written"
    return str(e.value)


def test_a_wrong_passphrase_is_refused_and_nothing_is_written(tmp_path):
    _, kit = _make(tmp_path)
    assert "passphrase" in _refused(kit, tmp_path, "not the passphrase at all")


@pytest.mark.parametrize("where", ["header", "contents", "truncated"])
def test_a_changed_or_truncated_kit_is_refused(tmp_path, where):
    _, kit = _make(tmp_path)
    data = bytearray(kit.read_bytes())
    hlen = struct.unpack(">I", data[len(rk.MAGIC) : len(rk.MAGIC) + 4])[0]
    start = len(rk.MAGIC) + 4
    if where == "header":
        header = json.loads(bytes(data[start : start + hlen]))
        header["created_at"] = "2000-01-01T00:00:00Z"
        new = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
        new = new.ljust(hlen)  # same length: only the content changes
        data[start : start + hlen] = new[:hlen]
    elif where == "contents":
        data[-20] ^= 0x01
    else:
        data = data[:-30]
    kit.write_bytes(bytes(data))
    _refused(kit, tmp_path)


def test_key_derivation_limits_are_enforced_before_deriving(tmp_path):
    """A header asking for huge scrypt costs is refused, not run."""
    _, kit = _make(tmp_path)
    data = kit.read_bytes()
    hlen = struct.unpack(">I", data[len(rk.MAGIC) : len(rk.MAGIC) + 4])[0]
    start = len(rk.MAGIC) + 4
    header = json.loads(data[start : start + hlen])
    header["kdf"]["n"] = 2**30
    new = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    kit.write_bytes(rk.MAGIC + struct.pack(">I", len(new)) + new + data[start + hlen :])
    assert "limits" in _refused(kit, tmp_path)


def test_a_short_passphrase_is_refused(tmp_path):
    src = tmp_path / "src"
    _layout(src)
    with pytest.raises(rk.KitError):
        rk.create(src, ["secrets"], tmp_path / "k", "short", n=FAST)
    assert not (tmp_path / "k").exists()


def test_links_are_never_packed(tmp_path):
    src = tmp_path / "src"
    _layout(src)
    (src / "secrets" / "link").symlink_to("/etc/passwd")
    with pytest.raises(rk.KitError):
        rk.create(src, ["secrets"], tmp_path / "k", PASS, n=FAST)


def _kit_with(tmp_path: Path, add) -> Path:
    """A correctly encrypted kit whose contents add() builds, as an attacker
    who knows the passphrase could."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        add(tar)
    kit = tmp_path / "evil.ntkit"
    rk._seal(buf.getvalue(), ["secrets"], kit, PASS, n=FAST)
    return kit


def _file(tar, name, data=b"x"):
    ti = tarfile.TarInfo(name)
    ti.size = len(data)
    tar.addfile(ti, io.BytesIO(data))


@pytest.mark.parametrize(
    "build",
    [
        lambda t: _file(t, "../outside"),
        lambda t: _file(t, "/abs/outside"),
        lambda t: _file(t, "secrets/../../outside"),
        lambda t: _file(t, "not-a-member/x"),
        lambda t: t.addfile(_link("secrets/link", "/etc/passwd")),
    ],
    ids=["dotdot", "absolute", "nested-dotdot", "unlisted", "symlink"],
)
def test_entries_outside_the_kit_are_refused(tmp_path, build):
    kit = _kit_with(tmp_path, build)
    _refused(kit, tmp_path)
    assert not (tmp_path / "outside").exists()


def _link(name, target):
    ti = tarfile.TarInfo(name)
    ti.type = tarfile.SYMTYPE
    ti.linkname = target
    return ti


def test_command_line_reads_the_passphrase_from_a_file(tmp_path, capsys):
    src = tmp_path / "src"
    _layout(src)
    pf = tmp_path / "pass"
    pf.write_text(PASS + "\n")
    kit = tmp_path / "kit.ntkit"
    argv = ["create", "--root", str(src), "--member", "secrets", "--member", ".env"]
    argv += ["--out", str(kit), "--passphrase-file", str(pf), "--scrypt-n", str(FAST)]
    assert rk.main(argv) == 0
    dst = tmp_path / "dst"
    dst.mkdir()
    argv = ["open", "--kit", str(kit), "--root", str(dst), "--passphrase-file"]
    assert rk.main(argv + [str(pf)]) == 0
    assert (dst / ".env").read_text() == "POSTGRES_PASSWORD=x\n"
    pf.write_text("a wrong passphrase here\n")
    dst2 = tmp_path / "dst2"
    dst2.mkdir()
    argv = ["open", "--kit", str(kit), "--root", str(dst2), "--passphrase-file"]
    assert rk.main(argv + [str(pf)]) == 2
    assert "passphrase" in capsys.readouterr().err
    assert os.listdir(dst2) == []


# ---------------------------------------------------------------------------
# scripts/recovery-kit.sh, in a throwaway copy of the repository layout
# ---------------------------------------------------------------------------
REPO = Path(__file__).resolve().parents[3]


def _script_layout(tmp_path: Path) -> Path:
    import shutil
    import sys

    proj = tmp_path / "proj"
    (proj / "scripts" / "lib").mkdir(parents=True)
    (proj / "src" / "core").mkdir(parents=True)
    shutil.copy(REPO / "scripts" / "recovery-kit.sh", proj / "scripts")
    shutil.copy(REPO / "scripts/lib/key-files.sh", proj / "scripts" / "lib")
    shutil.copy(REPO / "src" / "core" / "recovery_kit.py", proj / "src" / "core")
    _layout(proj / "deploy" / "docker")
    # python3 on PATH is this interpreter, which has cryptography.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python3").symlink_to(sys.executable)
    return proj


def _run(proj: Path, tmp_path: Path, *args, stdin=None):
    import subprocess

    env = {
        "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
    }
    return subprocess.run(
        ["bash", str(proj / "scripts" / "recovery-kit.sh"), *args],
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_script_creates_and_opens_a_kit(tmp_path):
    proj = _script_layout(tmp_path)
    docker = proj / "deploy" / "docker"
    before = _files(docker, ["secrets", ".env"])
    pf = tmp_path / "pass"
    pf.write_text(PASS + "\n")
    out = tmp_path / "kits"
    r = _run(
        proj, tmp_path, "create", "--output-dir", str(out), "--passphrase-file", str(pf)
    )
    assert r.returncode == 0, r.stderr
    kits = list(out.glob("nettrades-recovery-kit-*.ntkit"))
    assert len(kits) == 1 and stat.S_IMODE(kits[0].stat().st_mode) == 0o600
    assert PASS not in kits[0].read_bytes().decode("latin-1")

    r = _run(proj, tmp_path, "info", str(kits[0]))
    assert r.returncode == 0 and '"created_at"' in r.stdout, r.stderr

    # A new computer: the key files are gone.
    import shutil

    shutil.rmtree(docker / "secrets")
    (docker / ".env").unlink()
    wrong = tmp_path / "wrong"
    wrong.write_text("this is not the passphrase\n")
    r = _run(proj, tmp_path, "open", str(kits[0]), "--passphrase-file", str(wrong))
    assert r.returncode != 0 and "passphrase" in r.stderr
    assert not (docker / "secrets").exists()

    r = _run(proj, tmp_path, "open", str(kits[0]), "--passphrase-file", str(pf))
    assert r.returncode == 0, r.stderr
    assert _files(docker, ["secrets", ".env"]) == before


def test_script_without_a_terminal_needs_a_passphrase_file(tmp_path):
    proj = _script_layout(tmp_path)
    r = _run(proj, tmp_path, "create", "--output-dir", str(tmp_path / "k"), stdin="")
    assert r.returncode != 0 and "--passphrase-file" in r.stderr


def test_check_opens_nothing_and_says_what_the_kit_holds(tmp_path):
    """check: decrypt and check every entry, write nothing (restore.sh runs it
    before it stops any service)."""
    src, kit = _make(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    assert rk.check(kit, PASS) == ["secrets", ".env"]
    with pytest.raises(rk.KitError):
        rk.check(kit, "not the passphrase at all")
    assert sorted(p.name for p in tmp_path.iterdir()) == before
