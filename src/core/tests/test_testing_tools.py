"""The tools that look after the tests work (docs/developer/testing-strategy.md)."""

import importlib.util
import subprocess
import sys
import textwrap

import pytest
import yaml

from conftest import REPO


def _load(name):
    path = REPO / "scripts" / "testing" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


surface, changes, faults = map(_load, ("surface", "check_test_changes", "check_faults"))


# --- every part of the platform has an acceptance test, or a reason -----------


def test_every_part_is_in_the_list_of_the_acceptance_tests():
    listed = yaml.safe_load(surface.LISTED.read_text(encoding="utf-8"))
    found = surface.problems(surface.parts(), surface.scenarios(), listed)
    assert not found, "\n".join(["see scripts/testing/surface.py", *found])


SURFACE = {
    "max_untested": 1,
    "services": {"web": ["a.b"], "gpu": "untested: needs one"},
}


def test_a_complete_list_has_no_problem():
    assert surface.problems({"services": {"web", "gpu"}}, {"a.b"}, SURFACE) == []


@pytest.mark.parametrize(
    ("exists", "known", "change", "said"),
    [
        ({"web", "gpu", "new"}, {"a.b"}, {}, "'new' is new"),
        ({"web"}, {"a.b"}, {}, "'gpu' doesn't exist any more"),
        ({"web", "gpu"}, set(), {}, "no test has the scenario 'a.b'"),
        ({"web", "gpu"}, {"a.b", "c.d"}, {}, "'c.d' is listed nowhere"),
        ({"web", "gpu"}, {"a.b"}, {"max_untested": 0}, "max_untested is 0"),
        ({"web", "gpu"}, {"a.b"}, {"max_untested": 2}, "lower max_untested"),
        ({"web"}, {"a.b"}, {"services": {"web": "later"}}, "give scenarios"),
    ],
)
def test_a_gap_in_the_list_is_named(exists, known, change, said):
    found = surface.problems({"services": exists}, known, {**SURFACE, **change})
    assert any(said in line for line in found), found


# --- weakened tests are noticed ----------------------------------------------

TEST = """
    def test_sum():
        assert add(1, 2) == 3
        assert add(0, 0) == 0
"""


@pytest.mark.parametrize(
    ("after", "what"),
    [
        ("", "removed"),
        (
            "def test_sum():\n    assert add(1, 2) == 3\n",
            "asserts less: 2 before, 1 now",
        ),
        (
            "def test_sum():\n    pytest.skip('later')\n"
            "    assert add(1, 2) == 3\n    assert add(0, 0) == 0\n",
            "skipped in more cases",
        ),
    ],
)
def test_a_weaker_test_is_named(after, what):
    before = {"t.py": changes.python_tests(textwrap.dedent(TEST))}
    found = changes.compare_python(before, {"t.py": changes.python_tests(after)})
    assert found == [("t.py::test_sum", what)]


def test_moving_renaming_and_adding_are_fine():
    old = changes.python_tests(textwrap.dedent(TEST))
    renamed = changes.python_tests(textwrap.dedent(TEST).replace("sum", "addition"))
    more = changes.python_tests(textwrap.dedent(TEST) + "    assert add(1, 1) == 2\n")
    for after in ({"t.py": {}, "u.py": old}, {"t.py": renamed}, {"t.py": more}):
        assert changes.compare_python({"t.py": old}, after) == []


def test_a_decorator_that_skips_is_noticed():
    source = "@pytest.mark.skip\n" + textwrap.dedent(TEST).lstrip()
    before = changes.python_tests(textwrap.dedent(TEST))
    found = changes.compare_python({"t": before}, {"t": changes.python_tests(source)})
    assert found == [("t::test_sum", "skipped in more cases")]


def test_fewer_cases_are_noticed():
    source = "@pytest.mark.parametrize('n', [1, 2, 3])\ndef test_n(n):\n    assert n\n"
    before = {"t": changes.python_tests(source)}
    after = {"t": changes.python_tests(source.replace(", 3]", "]"))}
    assert changes.compare_python(before, after) == [
        ("t::test_n", "fewer cases: 3 before, 2 now")
    ]
    assert changes.compare_python(after, before) == []


def test_any_file_and_any_file_name_can_be_in_the_change(tmp_path, monkeypatch, capsys):
    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    picture, test = tmp_path / "logo\u2011größe.png", tmp_path / "test_sum.py"
    git("init", "-q")
    picture.write_bytes(b"\x89PNG\x97\xff")
    test.write_text(textwrap.dedent(TEST), encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "before")
    picture.write_bytes(b"\x89PNG\x98\xfe")
    test.write_text("", encoding="utf-8")
    monkeypatch.setattr(changes, "REPO", tmp_path)
    monkeypatch.setattr(changes, "ACCEPTED", tmp_path / "accepted.yml")
    changes.ACCEPTED.write_text("accepted: []\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["check_test_changes.py", "HEAD"])
    assert changes.main() == 1
    assert "ERROR test_sum.py::test_sum: removed" in capsys.readouterr().out


def test_every_accepted_change_has_a_reason():
    listed = yaml.safe_load(changes.ACCEPTED.read_text())
    assert all(e.get("test") and e.get("reason") for e in listed["accepted"] or [])


# --- the catalogue of faults fits the code ------------------------------------
# Whether the tests notice the faults takes minutes: scripts/testing/check_faults.py


@pytest.mark.parametrize("fault", faults.load(), ids=lambda f: f["id"])
def test_the_fault_can_be_put_in(fault):
    assert set(fault) == {"id", "promise", "file", "find", "replace", "tests"}
    text = (REPO / fault["file"]).read_text(encoding="utf-8")
    broken = faults.broken_text(fault, text)
    assert broken is not None, f"stale: see {faults.CATALOGUE.name}"
    assert broken != text
    for test in fault["tests"]:
        assert (REPO / "src/core" / test.split("::")[0]).is_file()


def test_fault_names_are_unique():
    names = [f["id"] for f in faults.load()]
    assert len(names) == len(set(names))


def test_a_break_changes_a_copy_and_not_the_checkout(tmp_path, monkeypatch, capsys):
    """One entry of its own, in a small repository: noticed, then not."""
    repo = tmp_path / "repo"
    tests = repo / "src/core/tests"
    tests.mkdir(parents=True)
    (repo / "price.py").write_text("PRICE = 5\n")
    check = tests / "test_price.py"
    strict = "assert 'PRICE = 5' in open('../../price.py').read()"
    check.write_text(f"def test_price():\n    {strict}\n")
    for command in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *command], cwd=repo, check=True)
    entry = {
        "id": "price",
        "promise": "the price stays",
        "file": "price.py",
        "find": "5",
        "replace": "6",
        "tests": ["tests/test_price.py"],
    }
    monkeypatch.setattr(faults, "REPO", repo)
    monkeypatch.setattr(faults, "load", lambda: [entry])
    monkeypatch.setattr(sys, "argv", ["check_faults.py"])
    assert faults.main() == 0
    assert "noticed price" in capsys.readouterr().out

    check.write_text("def test_price():\n    assert True\n")
    assert faults.main() == 1
    assert "not noticed" in capsys.readouterr().out
    assert (repo / "price.py").read_text() == "PRICE = 5\n"


def test_both_tools_run_on_every_pull_request():
    path = REPO / ".github" / "workflows" / "test-health.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    # YAML reads the key "on" as true; None means every pull request
    assert workflow[True]["pull_request"] is None
    commands = "\n".join(
        step.get("run", "")
        for job in workflow["jobs"].values()
        for step in job["steps"]
    )
    for tool in ("check_test_changes", "check_faults"):
        assert f"python scripts/testing/{tool}.py" in commands
