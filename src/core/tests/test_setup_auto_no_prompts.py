"""`nettrades-setup.sh --auto` must never stop at a prompt (#318).

Running every phase in a test would need sudo, Docker and apt, so this test
reads the shell code instead. It finds every `read` that waits for the
person at the terminal, and checks that it sits in a branch that runs only
without --auto:

- the then-branch of a condition that requires `"$AUTO" != true` (joined
  with && to other tests, never with ||);
- the elif/else branch after a condition that is exactly
  `"$AUTO" == true`;
- the right-hand side of `[[ "$AUTO" != true ]] &&` on the same line;
- or a function whose every call site is guarded in one of those ways.

Text inside here-documents (generated scripts, embedded Python) is not run
by the phase and is skipped. A `read` that takes its input from a pipe, a
redirection or a `while read` loop is not a prompt.

The checks cover nettrades-setup.sh, every phase-*.sh and lib/*.sh, so a
new prompt that forgets --auto fails here.
"""

import re
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "scripts"

HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
FUNC_DEF = re.compile(r"^\s*(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(\)\s*\{\s*$")
AUTO_OFF = re.compile(r"\"\$\{?AUTO(?::-[a-z]+)?\}?\"\s*!=\s*\"?true\"?")
AUTO_ON = re.compile(r"\"\$\{?AUTO(?::-[a-z]+)?\}?\"\s*==\s*\"?true\"?")
READ_CMD = re.compile(r"(?:^|[;&|]\s*|\bthen\s+|\bdo\s+|\belse\s+)read\b([^;|&<]*)")


def _code_lines(text):
    """(line number, line) outside here-documents and comments."""
    out, end = [], None
    for i, line in enumerate(text.splitlines(), 1):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        code = line.split(" #", 1)[0] if not line.lstrip().startswith("#") else ""
        out.append((i, code))
        m = HEREDOC.search(code)
        if m:
            end = m.group(2)
    return out


def _is_prompt(code):
    """A `read` that waits at the terminal: it has -p, or reads a plain
    variable with no pipe, redirection or loop around it."""
    s = code.strip()
    if s.startswith("while ") or re.search(r"\|\s*while\b", s):
        return False
    for m in READ_CMD.finditer(s):
        args = m.group(1)
        rest = s[m.end() :]
        if rest.lstrip().startswith(("<", "<<<")) or "<<<" in rest or "< " in rest:
            continue
        if m.group(0).lstrip().startswith("|") or s[: m.start()].rstrip().endswith("|"):
            continue  # reads from a pipe
        if re.search(r"(?:^|\s)-[a-zA-Z]*p", args):
            return True
        if not args.strip().startswith("-a") and "-ra" not in args:
            return True
    return False


def _guard_state(lines):
    """For each line number: whether it runs only without --auto."""
    stack = []  # frames: {"conds": [...], "branch": "then"|"else"}
    guarded = {}

    def active():
        for f in stack:
            conds, branch = f["conds"], f["branch"]
            if branch == "then":
                cur = conds[-1]
                if AUTO_OFF.search(cur) and "||" not in cur:
                    return True
                prev = conds[:-1]
            else:
                prev = conds
            for c in prev:  # every earlier condition was false
                inner = re.sub(r"^\s*(?:if|elif)\s+|;\s*then\s*$", "", c).strip()
                if AUTO_ON.fullmatch(inner.strip("[] ").strip()) or re.fullmatch(
                    r"\[\[\s*" + AUTO_ON.pattern + r"\s*\]\]", inner
                ):
                    return True
        return False

    for n, code in lines:
        s = code.strip()
        word = s.split(" ", 1)[0].rstrip(";") if s else ""
        if word == "if" and not re.search(r"\bfi\s*;?\s*$", s):
            stack.append({"conds": [s], "branch": "then"})
        elif word == "elif" and stack:
            stack[-1]["conds"].append(s)
            stack[-1]["branch"] = "then"
        elif word == "else" and stack:
            stack[-1]["branch"] = "else"
        elif word == "fi" and stack:
            stack.pop()
        g = active()
        one_line_if = re.match(r"if\s+(.*?);\s*then\b.*\bfi\s*;?\s*$", s)
        if (
            not g
            and one_line_if
            and AUTO_OFF.search(one_line_if.group(1))
            and "||" not in one_line_if.group(1)
        ):
            g = True
        if not g and re.search(r"\[\[\s*" + AUTO_OFF.pattern + r"\s*\]\]\s*&&", s):
            g = True
        guarded[n] = g
    return guarded


def _functions(lines):
    """name -> (first line, last line) for functions that end with `}` at
    the start of a line."""
    out, open_name, start = {}, None, 0
    for n, code in lines:
        m = FUNC_DEF.match(code)
        if m and open_name is None:
            open_name, start = m.group(1), n
        elif open_name and code.startswith("}"):
            out[open_name] = (start, n)
            open_name = None
    return out


def unguarded_prompts(path):
    text = path.read_text(encoding="utf-8")
    lines = _code_lines(text)
    guarded = _guard_state(lines)
    funcs = _functions(lines)

    def inside(n):
        for name, (a, b) in funcs.items():
            if a <= n <= b:
                return name
        return None

    bad, prompting = [], {}
    for n, code in lines:
        if _is_prompt(code) and not guarded[n]:
            f = inside(n)
            if f:
                prompting.setdefault(f, []).append(n)
            else:
                bad.append("%s:%d: %s" % (path.name, n, code.strip()))
    # A prompting function must be called only where --auto is off.
    seen = set()
    while prompting:
        name, at = prompting.popitem()
        if name in seen:
            continue
        seen.add(name)
        a, b = funcs[name]
        call = re.compile(r"(?:^|[\s;&|(`$])" + re.escape(name) + r"(?:\s|$|\)|;)")
        for n, code in lines:
            if a <= n <= b or not call.search(code) or FUNC_DEF.match(code):
                continue
            if guarded[n]:
                continue
            f = inside(n)
            if f:
                prompting.setdefault(f, []).append(n)
            else:
                bad.append(
                    "%s:%d: calls %s() (prompts at line %s) with --auto"
                    % (path.name, n, name, ", ".join(map(str, at)))
                )
    return bad


SETUP_SCRIPTS = sorted(
    [SCRIPTS / "nettrades-setup.sh"]
    + list(SCRIPTS.glob("phase-*.sh"))
    + list((SCRIPTS / "lib").glob("*.sh"))
)


@pytest.mark.parametrize("path", SETUP_SCRIPTS, ids=lambda p: p.name)
def test_no_prompt_runs_with_auto(path):
    assert unguarded_prompts(path) == []


def test_the_checker_finds_unguarded_prompts(tmp_path):
    """The checker itself: guarded prompts pass, unguarded ones are found."""
    s = tmp_path / "x.sh"
    s.write_text(
        "\n".join(
            [
                "#!/bin/bash",
                'read -rp "unguarded: " a',  # 2: found
                'if [[ "$AUTO" != true ]]; then',
                '    read -rp "ok: " b',
                "fi",
                'if [[ "$AUTO" == true ]]; then',
                "    b=default",
                "else",
                '    read -rp "ok: " b',
                "fi",
                'if [[ "$AUTO" == true ]] && [[ -f x ]]; then',
                "    :",
                "else",
                '    read -rp "found: " b',  # 14: else of a compound test
                "fi",
                '[[ "$AUTO" != true ]] && read -rp "ok: " c',
                "ask() {",
                "    read -r answer",  # prompting function
                "}",
                'if [[ "$AUTO" != true ]]; then ask; fi',  # guarded one-line if
                "ask",  # 21: unguarded call
                "cat > gen.sh <<'EOF'",
                'read -sp "inside a here-document: " p',
                "EOF",
                "while IFS= read -r line; do :; done < file",
                "echo x | read -r y",
                'IFS="," read -ra parts <<< "$list"',
            ]
        )
        + "\n"
    )
    bad = unguarded_prompts(s)
    assert [b.split(":")[1] for b in bad] == ["2", "14", "21"], bad


def test_every_script_is_executable_in_git():
    out = subprocess.run(
        ["git", "ls-files", "-s", "--", "scripts/*.sh", "scripts/**/*.sh"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    not_exec = [
        line.split("\t", 1)[1]
        for line in out.splitlines()
        if line.split(" ", 1)[0] != "100755"
        and not line.split("\t", 1)[1].startswith("scripts/lib/")
    ]
    assert not_exec == []


def test_lib_files_are_sourced_not_run():
    """scripts/lib/*.sh are sourced by other scripts; they need not be
    executable, but each must parse."""
    for p in sorted((SCRIPTS / "lib").glob("*.sh")):
        subprocess.run(["bash", "-n", str(p)], check=True)
        assert stat.S_IMODE(p.stat().st_mode) & 0o400


def _run_help(tmp_path, *args):
    """Run nettrades-setup.sh with stub sudo/pkill/ip/pgrep that only record
    their calls, so the run can't change this machine even if it tried."""
    import os

    stubs = tmp_path / "bin"
    stubs.mkdir()
    calls = tmp_path / "calls"
    for name in ("sudo", "pkill", "ip", "pgrep", "usermod", "groupadd", "chown"):
        f = stubs / name
        f.write_text('#!/bin/sh\necho "%s $*" >> "%s"\nexit 0\n' % (name, calls))
        f.chmod(0o755)
    marker = REPO / ".line-endings-fixed"
    had_marker = marker.exists()
    env = dict(os.environ, PATH="%s:%s" % (stubs, os.environ["PATH"]))
    try:
        proc = subprocess.run(
            ["bash", str(SCRIPTS / "nettrades-setup.sh"), *args],
            cwd=REPO,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        made_marker = not had_marker and marker.exists()
    finally:
        if not had_marker and marker.exists():
            marker.unlink()
    return proc, (calls.read_text() if calls.exists() else ""), made_marker


def test_help_changes_nothing(tmp_path):
    proc, calls, made_marker = _run_help(tmp_path, "--help")
    assert proc.returncode == 0, proc.stderr
    assert calls == ""
    assert not made_marker
    assert "Pre-flight" not in proc.stdout + proc.stderr


def test_help_matches_what_the_profiles_do(tmp_path):
    proc, _, _ = _run_help(tmp_path, "--help")
    out = re.sub(r"\x1b\[[0-9;]*m", "", proc.stdout)
    assert "\\033" not in proc.stdout  # colours, not escape text
    for n, name in enumerate(
        [
            "System Preparation",
            "Development Environment",
            "Single-VM Deployment",
            "Kubernetes Scaling",
            "Module Installation",
            "Monitoring Setup",
            "Inference Backend Deployment",
        ]
    ):
        assert re.search(r"^\s+%d\s+%s" % (n, name), out, re.M), name
    assert re.search(r"^\s+all\s+:.*0 \+ 1 \+ 2 \+ 4 \+ 5 \+ 6", out, re.M)
    assert "--with-router" not in out and "bridge" not in out
    for tier in ("HUB", "Coordinator", "NODE"):
        assert re.search(r"^\s+%s\s" % tier, out, re.M), tier
    assert re.search(r"^\s+coordinator\s+:", out, re.M)
    assert re.search(r"^\s+node\s+:", out, re.M)
    assert "no SSH hardening" not in out


def test_profiles_and_phases_agree():
    setup = (SCRIPTS / "nettrades-setup.sh").read_text()
    # One table, for a profile on the command line and for the answer to "What
    # do you want to install?". It knows the tier names.
    assert setup.count("coordinator|sub-hub) PHASES=(0 1 2 4 5 6)") == 1
    assert setup.count("node|spoke) PHASES=(2)") == 1
    assert setup.count("all)       PHASES=(0 1 2 4 5 6)") == 1
    assert len(re.findall(r"PHASES=\(0", setup)) == 5  # no second table
    # A Coordinator deploys the full stack, which phase-deploy.sh runs only
    # in "hub" mode.
    deploy = (SCRIPTS / "phase-deploy.sh").read_text()
    m = re.search(r'DETECTION_MODE" == "sub-hub" \]\].*?\n(.*?)\n\s*elif', deploy, re.S)
    assert m and 'DEPLOYMENT_MODE="hub"' in m.group(1)
    assert 'if [[ "$DEPLOYMENT_MODE" == "hub" ]]; then' in deploy


def test_interactive_and_auto_are_refused_together(tmp_path):
    proc, calls, _ = _run_help(tmp_path, "--interactive", "--auto", "--validate-config")
    assert proc.returncode == 1
    assert "can't be used together" in proc.stdout + proc.stderr
    assert calls == ""


def test_the_environment_is_recorded_in_env():
    env = (SCRIPTS / "phase-env.sh").read_text()
    assert (
        'safe_sed_replace "$ENV_FILE" "ENVIRONMENT" "${ENVIRONMENT:-development}"'
        in env
    )


def test_ssh_keygen_is_a_prerequisite():
    setup = (SCRIPTS / "nettrades-setup.sh").read_text()
    assert "ssh-keygen:openssh-client" in setup


def test_port_80_is_opened_once():
    system = (SCRIPTS / "phase-system.sh").read_text()
    assert system.count('log_step "Ensuring port 80 is open') == 1
