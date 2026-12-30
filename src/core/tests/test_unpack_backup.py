"""scripts/lib/unpack-backup.py: a backup is checked before a restore changes
anything. Each test makes an archive that isn't a whole backup of ours, and
looks that it is refused with its reason, and that nothing was written outside.
"""

import io
import subprocess
import sys
import tarfile

import pytest

from conftest import REPO

PROGRAM = REPO / "scripts" / "lib" / "unpack-backup.py"
ROOT = "nettrades-backup-20261230_020000"


def archive(*entries):
    """entries: (name, content) or a TarInfo."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for entry in entries:
            if isinstance(entry, tarfile.TarInfo):
                tar.addfile(entry)
                continue
            name, data = entry
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def other(name, kind, target=""):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info


def run(what, folder, given=b""):
    done = subprocess.run(
        [sys.executable, "-I", PROGRAM, what, folder], input=given, capture_output=True
    )
    return done.returncode, done.stdout.decode(), done.stderr.decode()


@pytest.fixture
def into(tmp_path):
    folder = tmp_path / "into"
    folder.mkdir()
    return folder


def test_a_whole_backup_is_unpacked_for_its_owner_only(into):
    volume = archive(
        ("./people.txt", b"ada"), other("./current", tarfile.SYMTYPE, "people.txt")
    )
    given = archive(
        other(ROOT, tarfile.DIRTYPE),
        (f"{ROOT}/format", b"2\n"),
        (f"{ROOT}/postgres/dumpall.sql", b"-- PostgreSQL database cluster dump"),
        (f"{ROOT}/config/.env", b"A=1\n"),
        (f"{ROOT}/volumes/app_data.tar.gz", volume),
        (f"{ROOT}/volumes/empty.tar.gz", archive(other("./", tarfile.DIRTYPE))),
    )
    code, out, err = run("unpack", into, given)
    assert (code, err) == (0, "")
    backup = into / ROOT
    assert out.strip() == str(backup)
    assert (backup / "config" / ".env").read_bytes() == b"A=1\n"
    assert {f.stat().st_mode & 0o777 for f in backup.rglob("*") if f.is_file()} == {
        0o600
    }
    assert run("check", backup) == (0, "app_data\t3\t2\nempty\t0\t0\n", "")


@pytest.mark.parametrize(
    "entry, why",
    [
        ((f"{ROOT}/../outside", b"x"), "leads out of it"),
        (("/tmp/outside", b"x"), "leads out of it"),
        (("something/else", b"x"), "isn't part of a backup"),
        ((f"{ROOT}/config/unknown.sh", b"x"), "isn't part of a backup"),
        (("nettrades-backup-2/format", b"2"), "isn't part of a backup"),
        (
            other(f"{ROOT}/config/.env", tarfile.SYMTYPE, "/etc/hostname"),
            "neither file nor folder",
        ),
        (
            other(f"{ROOT}/config/.env", tarfile.LNKTYPE, f"{ROOT}/format"),
            "neither file nor folder",
        ),
        (other(f"{ROOT}/vault", tarfile.FIFOTYPE), "neither file nor folder"),
    ],
)
def test_what_backup_sh_does_not_write_is_refused(into, entry, why):
    code, out, err = run("unpack", into, archive((f"{ROOT}/format", b"2\n"), entry))
    assert (code, out) == (1, "") and why in err
    assert [f.name for f in into.rglob("*") if f.is_file()] == ["format"]


def test_the_same_file_twice_is_refused(into):
    twice = [(f"{ROOT}/config/.env", b"A=1\n"), (f"{ROOT}/config/.env", b"A=2\n")]
    code, _, _ = run("unpack", into, archive(*twice))
    assert code == 1
    assert (into / ROOT / "config" / ".env").read_bytes() == b"A=1\n"


def test_more_than_the_disk_holds_is_refused_before_it_is_written(into):
    huge = tarfile.TarInfo(f"{ROOT}/postgres/dumpall.sql")
    huge.size = 2**60
    code, _, err = run("unpack", into, archive(huge))
    assert code == 1 and "can hold" in err
    assert not (into / ROOT / "postgres").exists()


@pytest.mark.parametrize("keep", [0, 100, -12, -4])
def test_a_file_that_ends_too_early_is_refused(into, keep):
    given = archive((f"{ROOT}/format", bytes(range(256)) * 40))[:keep]
    code, _, err = run("unpack", into, given)
    assert code == 1 and err


@pytest.mark.parametrize(
    "volume, why",
    [
        (archive(("./a", bytes(range(256)) * 40))[:-12], "app_data.tar.gz"),
        (archive(other("./sda", tarfile.BLKTYPE)), "a device"),
        (archive(("../a", b"x")), "leads out of it"),
        (
            archive(other("./a", tarfile.SYMTYPE, "/etc"), ("./a/b", b"x")),
            "behind a link",
        ),
    ],
)
def test_a_volume_that_cannot_be_restored_is_found_first(into, volume, why):
    run("unpack", into, archive((f"{ROOT}/volumes/app_data.tar.gz", volume)))
    code, _, err = run("check", into / ROOT)
    assert code == 1 and why in err
