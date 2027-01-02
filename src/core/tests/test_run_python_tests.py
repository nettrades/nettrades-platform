"""#484: CI runs the Python tests in parts, each on a computer of its own.

No test may get lost on the way:

  - every test file is in exactly one part, also a new one that nobody named;
  - a failure, a test that never ends and a wrong call all end with an error;
  - the check that GitHub requires ("python") passes only when every part has
    passed, and not when a part was skipped or cancelled.
"""

import importlib.util
import subprocess

import pytest
import yaml

from conftest import REPO

spec = importlib.util.spec_from_file_location(
    "run_python_tests", REPO / "scripts" / "run-python-tests.py"
)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


# -----------------------------------------------------------------------------
# The parts
# -----------------------------------------------------------------------------
def test_every_test_file_is_in_exactly_one_part():
    files = runner.test_files()
    # What pytest looks for: test_*.py and *_test.py.
    there = {
        p
        for p in (REPO / "src" / "core" / "tests").rglob("*.py")
        if p.name.startswith("test_") or p.name.endswith("_test.py")
    }
    assert {runner.CORE / f for f in files} == there and len(files) > 80
    for parts in range(1, 13):
        groups = runner.split(files, parts)
        assert len(groups) == parts and all(groups)
        assert sorted(f for group in groups for f in group) == files


def test_a_new_file_needs_no_entry_anywhere(tmp_path):
    (tmp_path / "tests" / "more").mkdir(parents=True)
    for name in ("test_new.py", "more/test_other.py", "conftest.py", "helper.py"):
        (tmp_path / "tests" / name).touch()
    files = ["tests/more/test_other.py", "tests/test_new.py"]
    assert runner.test_files(tmp_path) == files
    assert sorted(sum(runner.split(files, 2), [])) == files


def test_the_slowest_files_are_in_different_parts():
    files = runner.test_files()
    slowest = sorted(runner.SECONDS, key=runner.SECONDS.get)[-3:]
    assert {f"tests/{name}" for name in runner.SECONDS} <= set(files)
    groups = runner.split(files, 3)
    assert all(sum(f"tests/{s}" in g for s in slowest) == 1 for g in groups)


@pytest.mark.parametrize("wrong", [["4", "4"], ["-1", "4"], ["1"], ["x", "4"]])
def test_a_wrong_part_is_an_error(wrong, capsys):
    assert runner.main(wrong) == 2


# -----------------------------------------------------------------------------
# One part
# -----------------------------------------------------------------------------
@pytest.fixture()
def some(tmp_path):
    """Runs one small test file: (exit code, what was printed)."""

    def run(code, minutes=1.0):
        (tmp_path / "tests").mkdir(exist_ok=True)
        (tmp_path / "tests" / "test_some.py").write_text(code)
        return runner.run(
            ["tests/test_some.py"], tmp_path / "log", minutes, core=tmp_path
        )

    return run


def test_a_good_run_says_what_was_skipped_and_which_files_are_slow(some, capsys):
    code = """
import time, pytest
def test_a(): pass
def test_b(): pytest.skip('no Docker')
class TestMore:
    def test_c(self): time.sleep(0.6)
"""
    assert some(code) == 0
    said = capsys.readouterr().out.splitlines()
    assert "no Docker" in " ".join(said) and "2 passed, 1 skipped" in said[-2]
    assert said[-1] == "Slowest files, in seconds: test_some.py 1"


def test_a_time_that_is_wrong_by_now_is_named(monkeypatch):
    """Files grow. What the list says about them has to follow, or one part gets
    more work than it can do in its time."""
    monkeypatch.setattr(runner, "SECONDS", {"test_a.py": 100, "test_b.py": 20})
    took = {"test_a.py": 140, "test_b.py": 29, "test_new.py": 11}
    assert runner.outdated(runner.Counter(took)) == ""
    took = {"test_a.py": 30, "test_b.py": 45, "test_new.py": 25}
    assert (
        runner.outdated(runner.Counter(took))
        == "test_b.py 45, test_a.py 30, test_new.py 25"
    )


def test_every_part_has_time_to_spare():
    """The parts of the workflow, by the times of the list: each in two thirds
    of its time at most, because some computers are slower than others."""
    jobs = yaml.safe_load((REPO / ".github/workflows/tests.yml").read_text())["jobs"]
    parts = len(jobs["python-tests"]["strategy"]["matrix"]["part"])
    for group in runner.split(runner.test_files(), parts):
        names = [file.rsplit("/", 1)[-1] for file in group]
        seconds = sum(runner.SECONDS.get(name, runner.OTHER) for name in names)
        assert seconds <= runner.LIMIT_MINUTES * 60 * 2 / 3


def test_a_failure_is_shown(some, capsys):
    assert some("def test_a(): assert 1 == 2\ndef test_b(): pass\n") == 1
    said = capsys.readouterr().out
    assert "assert 1 == 2" in said and "1 failed, 1 passed" in said


def test_a_file_that_cannot_be_loaded_is_an_error(some, capsys):
    assert some("import a_module_that_is_not_there\n") != 0
    assert "a_module_that_is_not_there" in capsys.readouterr().out


def test_no_tests_at_all_is_an_error(some):
    assert some("x = 1\n") != 0


def test_a_test_that_never_ends_is_named(some, capsys):
    code = "import time\ndef test_a(): pass\ndef test_forever(): time.sleep(50)\n"
    assert some(code, minutes=0.1) == 1
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[-1].startswith("ERROR: not finished after 0.1 minutes")
    assert "test_forever" in lines[-2]


# -----------------------------------------------------------------------------
# The workflow
# -----------------------------------------------------------------------------
def test_the_required_check_needs_every_part():
    jobs = yaml.safe_load((REPO / ".github/workflows/tests.yml").read_text())["jobs"]
    parts, gate = jobs["python-tests"], jobs["python"]

    # Every part that exists is run, whatever their number is.
    commands = " ".join(s.get("run", "") for s in parts["steps"])
    assert "run-python-tests.py" in commands
    assert "${{ strategy.job-index }} ${{ strategy.job-total }}" in commands
    assert len(parts["strategy"]["matrix"]["part"]) > 1
    assert parts["strategy"]["fail-fast"] is False
    assert "if" not in parts and "continue-on-error" not in str(parts)

    # GitHub skips a job when one it needs has failed, and a skipped job
    # counts as passed. So this one always runs, and looks for itself.
    assert gate["needs"] == ["python-tests"] and gate["if"] == "always()"
    (step,) = gate["steps"]
    assert step["env"] == {"RESULTS": "${{ join(needs.*.result, ' ') }}"}
    for results, passes in {
        "success": True,
        "success success": True,
        "failure": False,
        "cancelled": False,
        "skipped": False,
        "success skipped": False,
        "": False,
    }.items():
        r = subprocess.run(
            ["bash", "-e", "-c", step["run"]],
            env={"RESULTS": results, "PATH": "/usr/bin:/bin"},
            capture_output=True,
        )
        assert (r.returncode == 0) is passes, results
