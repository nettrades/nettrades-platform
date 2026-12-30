# NETTRADES Contributor Workflow Review Report

**Prepared:** 2026-12-08  
**Review update:** 2026-12-08  
**Scope:** Complete [WORKFLOW.md](../../WORKFLOW.md), its deployment-verification
requirement, and related GitHub Actions branch triggers.
**Change scope:** Review and recommendations only. `WORKFLOW.md`, CI, and
product code remain unchanged.

## Executive summary

The workflow has useful goals—claim work, avoid duplicate branches, keep
changes bounded, and rebase consistently—but its current commands and release
gates are not production-ready. It contains shell syntax errors, does not
state a coherent PR target, mandates an Odoo/full-stack deployment check for
every change, and treats branch/assignment searches as stronger coordination
signals than they are. It also lacks a repeatable link between issue
acceptance criteria, regression tests, and required CI jobs.

This report is advisory: **the tagged `WORKFLOW.md` has not been fixed**.
The prior response implied a branch-check change had been made; only a
proposed example was added to this report. Contributors must continue to
regard the actual workflow commands below as incorrect until the source file
is updated.

## Findings

### High — Issue placeholders make the shell examples invalid

At issue claim, branch check, and unassignment,
[WORKFLOW.md](../../WORKFLOW.md) uses `<number>` inside shell snippets. In shell,
`<` is input redirection; it is not placeholder syntax. These commands do not
claim or inspect the intended issue.

**Recommended correction:** Define an issue number and quote it:

```bash
ISSUE=123
gh issue edit "$ISSUE" --add-assignee @me
git fetch --prune origin
git branch --all --list "*issue-${ISSUE}*"
gh pr list --state open
gh issue edit "$ISSUE" --remove-assignee @me
```

This is a suggested replacement, not a change already applied to
`WORKFLOW.md`.

### High — Fixed deployment count is neither stable nor appropriate per change

The workflow requires `PASS: 32 FAIL: 0` for every change. The
[verification script](../../../../scripts/verify-deployment.sh) exercises a running
legacy Docker/Odoo stack, including Odoo databases, installed modules, and
Odoo health. Its summary is dynamic (`PASS`, `WARN`, and `FAIL` counts); it
does not guarantee exactly 32 checks. This is not a universal gate for docs,
Launcher-only work, or an Odoo-free Coordinator.

**Recommended correction:** Require change-specific unit, integration,
security, packaging, and documentation checks. Keep this verifier for the
legacy deployment it tests, and create separate clean Node and Odoo-free
Coordinator gates. Define required CI status checks and branch protection
separately.

### High — Issue acceptance criteria have no test-traceability contract

The workflow says to use the issue as the progress log, but it does not require
observable, numbered acceptance criteria, a focused regression test, or a link
from each criterion to its CI job. The current issue examples illustrate the
problem: #17 says the UI and LangGraph should route while Odoo is stopped but
does not specify API outcomes; #24 combines heartbeat persistence and `/nodes`
behavior with a fixed verifier count; #28 includes real VRAM/no-swap criteria
that a generic hosted runner cannot prove; and #30 targets a chat route that
does not match the currently reviewed API. A passing general suite cannot
show which of these requirements was actually verified.

**Recommended correction:** Give each issue criterion an ID (`AC-1`, `AC-2`)
and a measurable Given/When/Then outcome. Require a regression test for each
changed criterion and maintain a small traceability manifest mapping
`issue -> AC -> test ID -> CI job`, with CI checking that referenced tests
still exist. PRs should list the tested AC IDs and commands. Keep GPU,
performance, and release-install checks in suitable hardware/scheduled/release
jobs rather than pretending unit tests prove them. The
[implementation plan](PLATFORM-AGENT-IMPLEMENTATION-PLAN.md) contains a
proposed test matrix and traceability example.

### High — Contributor branch policy conflicts with the active PR/CI target

The CI comments say all PRs target `dev-deployment1`, while
[ci-cd.yml](../../../../.github/workflows/ci-cd.yml) actually filters PRs to `main`.
The contributor workflow tells developers to rebase on `dev-deployment1` but
does not state the PR base. The repository default branch is `main`, and the
currently open PR #35 targets `main`, confirming the active PR path differs
from the contributor instructions and CI comments. The separate
[tests.yml](../../../../.github/workflows/tests.yml) runs on PRs to any branch, so
development PRs receive that test workflow but not the lint/security/image
workflow. This is an inconsistent gate, not a clearly documented exception.
The current PR and default branch are evidence of repository behavior, not
proof that required checks or branch protection are configured.

**Recommended correction:** Choose the normal PR base and release path, state
them in `WORKFLOW.md`, and align comments, workflow filters, required checks,
and branch protection. Unless the team explicitly retains
`dev-deployment1` as the integration branch, the current default/PR path points
to `main`; document any staged-development exception explicitly.

### Medium — File-area labels overlap

The `coordinator` area includes `src/core/**`; `inference` separately includes
`src/core/supervisor.py` and `src/core/rpc_scheduler.py`. These scopes overlap,
despite the instruction to stay within one area and split cross-area work.

**Recommended correction:** Define whether issues may have multiple area
labels, identify shared-file owners, and use parent issues/dependency links
for one feature that needs several work packages. Do not split work solely to
avoid conflicts if that creates unintegrated contracts.

### Medium — Branch and assignee checks are best-effort only

The proposed example fetches remote refs and checks branch names, but cannot
see another workspace's unpushed branch and can miss branches/PRs without the
expected issue naming. An assignee may also be stale. The proposed command
does not make the actual workflow safer until applied.

**Recommended correction:** Treat GitHub issue state, assignment, branch
search, and open PR search as coordination hints. Ask the current assignee or
comment on the issue when ambiguous; do not conclude that work is absent
solely because a name search returns no result.

### Medium — Issue closure depends on merge target

The workflow says `Closes #<number>` in a commit message closes the issue
“on merge,” but does not say which branch is the default/closing target.
GitHub closing-keyword behavior depends on the PR/commit reaching the default
branch.

**Recommended correction:** Put closing keywords in PR descriptions and
document when development merges close issues versus when release/backport
merges do.

## Recommended remediation order

1. Replace invalid shell placeholders and make all examples copy-pasteable.
2. Replace the fixed universal deployment count with scoped validation.
3. Add issue acceptance-criteria IDs and regression-test/CI traceability.
4. Select the PR target policy and align CI triggers and required checks.
5. Assign shared-file ownership and clarify cross-area issue dependencies.
6. Document branch/assignee checks as best-effort and define issue closure.

## Review limitations

The report reviews the tagged workflow and directly referenced verifier/CI
configuration. It checked the current repository default branch and open PR
list: `main` is default, and PR #35 targets `main`. It did not inspect
organization branch-protection settings or current issue assignments and did
not run the deployment verifier. It does not change `WORKFLOW.md`.
