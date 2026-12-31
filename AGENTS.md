# AGENTS.md — NETTRADES Agent Constitution

Read `README-AGENT.md` for the operational manual and `DECISIONS.md` for the
architecture record. This file is the contract; those are the references.

## Before you start
- One issue, one branch, one PR. Do not bundle.
- Read the issue's acceptance criteria. If they are missing, STOP and post a
  `CLARIFY` comment using `.github/AGENT-ESCALATION.md`.
- Read the ADRs for the area you are touching. If the issue contradicts an ADR,
  STOP — the ADR wins.

## What every change must be (ADR-052)
When two of these conflict, the higher one wins.
1. **Secure and private.** Deny by default. If it can't be protected, don't offer it.
2. **Safe for data.** Only a confirmed reset deletes people's data, never an install, update or repair.
3. **Correct, and honest when it fails.** Several steps are done together or not at all (a transaction, or one that can be repeated or taken back). A retry has a limit and never does a thing twice. No silent fallback. The message says what happened and what to do.
4. **Easy to use.** Works with its defaults and without a terminal. A NODE works alone and installs as easily as LM Studio: no Docker, WSL, Python, account or Coordinator (ADR-025).
5. **Scalable to millions of users and the largest organisations.** Any number of replicas; no work that grows with all users. Give a measurement.
6. **Easy to deploy and update.** Automatic, signed, can be undone. Migrations only add; versions and digests are pinned.
7. **Easy to maintain.** The simplest design, one way to do each thing. Use what is there before you add a service or a dependency. Remove what you replace.
8. **Easy for people to follow.** Many people and different AI agents work here. Comment the code well: what a file is for, why something is done, and the steps of anything that isn't obvious. Write documents in plain words. When you rewrite something, keep the functions and the comments that are still needed.

The platform is commercial software for organisations of every size, and it has to **work with the systems that they already have**. Use open standards (OpenID Connect, MCP, OpenAPI, CloudEvents, the OpenAI API). Ask another system only through the Connector Gateway, with no vendor's name in the core (ADR-043). An API that others use changes only by adding.

## How to work
- **Research first:** the code on `main`, the ADRs, related issues and pull requests, then outside sources. The platform moves fast, so an issue may be out of date. If it is, say so with evidence.
- **When a document and the code disagree,** the code shows what is true today and the ADRs show what should be. List every mismatch you find in your report.
- **Check advice from outside,** AI reports included, before you act on it.
- **Stuck, or it is the maintainer's decision?** Record the question in the issue and take the next issue.
- **This repository is public,** and so are its CI logs. Describe the new behaviour only. No weaknesses, secrets, customers or names of people. Report a vulnerability privately (`SECURITY.md`).
- **Update the documents in the same pull request** as the behaviour they describe.
- **Merge a stack of pull requests from the top down.**

## Changing this file
About 200 lines at most, and only what an agent can't find in the code or the README. If a program can check a rule, write the check instead.

## Agent Workflow levels (full table: `.github/AGENT-DECISION-WORKFLOW.md`)
- **Agent Workflow 0/1** — proceed autonomously. Formatting, tests, one-file bug
  fix with a failing-test-first proof, doc correction.
- **Agent Workflow 2** — STOP and post `CLARIFY`. Ambiguous issue, two valid
  approaches.
- **Agent Workflow 3** — STOP and wait for a maintainer to add `human:approved`.
  New API endpoint, schema migration, auth/secrets/network, CI change,
  dependency major bump.
- **Agent Workflow 4** — DO NOT TOUCH. `DECISIONS.md`, `LEGAL/`,
  `ETHICAL-STATEMENT.md`,
  removing a required check. The human opens the PR.

## Hard boundaries — never do these
- Never add `Co-authored-by`, `Signed-off-by`, or `Assisted-by` trailers.
- Never modify `DECISIONS.md`, `LEGAL/`, `ETHICAL-STATEMENT.md`.
- Never modify `.github/workflows/` without a maintainer's `human:approved` label.
- Never merge. Open the PR as **draft**; only the human merges.
- Never use `--admin` to bypass a required check. If a check is red, report it.
- Never claim "verified" before the command has run. Paste the output.

## `--admin` usage

`gh pr merge --admin` bypasses the `main-review-protection` ruleset's
required review. The `main-status-checks` ruleset has no bypass actors,
so a red required status check **cannot** be merged, even with `--admin`.

`--admin` is still permitted to skip the review requirement, and only
the review requirement, because there is one maintainer.

It is never permitted to skip a status check. If a check is red, the
agent reports it and stops. Do not attempt `--admin` hoping the check
will be skipped — the ruleset will refuse.

Past review bypasses are recorded in `.github/AGENT-DECISION-WORKFLOW.md`.

## Bounded retry
The same required check may fail **twice**. On the second failure, STOP and post
a `BLOCKED` comment with the exact command and output. Do not loop.

## Evidence required before opening a PR
- The focused test command and its output.
- The full suite result, or the reason it could not run.
- `git diff --stat` showing only the intended files.
- No AI co-authorship trailer on the commit.

## When stuck
Post a `BLOCKED` comment using `.github/AGENT-ESCALATION.md`. Do not guess.
Do not "improve" the architecture.

## Green by weakening is not green

If a required check fails, the failure is evidence of a problem. Fix the
problem. Do not make the check go away.

The pattern this rule exists to prevent is specific: *"the check is
failing, so I'll make the check not apply to this PR."* That is not
fixing a check. That is hiding a defect behind a green tick. It
undermines every future PR that trusted the check.

### Actions that count as weakening (never permitted)

**Tests**
- Adding `pytest.skip`, `@pytest.mark.skip`, `@pytest.mark.xfail`, or
  `--deselect` to a test that is failing.
- Deleting a test that is failing.
- Weakening an assertion (`==` → `>=`, exact string → `in`, removing an
  `assert`, adding a try/except that swallows the failure).
- Adding a fixture that makes the test not run (`skipif(True)`).
- Modifying `pytest.ini`, `pyproject.toml`, `setup.cfg`, or
  `conftest.py` to deselect, filter, or ignore tests.

**Lint and type check**
- Adding `# noqa`, `# type: ignore`, `# pyright: ignore`, or any inline
  suppression.
- Changing `black --check` to `black` (auto-format instead of fail).
- Changing `shellcheck -S error` to `-S warning`.
- Changing `ruff --select` to drop the failing rule.
- Adding `ignore = [...]` to `pyproject.toml` / `mypy.ini` for the
  failing line or file.
- Adding an exclusion to `[tool.black]`, `[tool.isort]`, or
  `[tool.ruff]` for the file that is failing.

**Workflows**
- Adding `continue-on-error: true` to a step or job.
- Adding `if: false`, `if: github.actor != 'x'`, or any condition that
  makes a step not run.
- Removing a step, job, or entire workflow file.
- Commenting out a step, job, or workflow.
- Changing a step's `run:` to echo success instead of running the
  command.
- Changing a workflow's `on:` triggers to fire less often.

**Deployment and service checks**
- Removing a check from `scripts/verify-deployment.sh`.
- Weakening a check in `scripts/verify-deployment.sh` (`FAIL` → `WARN`,
  adding `|| true`, adding `2>/dev/null` to hide the error).
- Disabling a systemd timer or Prometheus alert rule.

**Git and hooks**
- Adding `--no-verify` to `git commit` or `git push`.
- Setting `SKIP=`, `HUSKY=0`, or `PRE_COMMIT_ALLOW_NO_CONFIG` to bypass
  hooks.
- Deleting a pre-commit hook, or removing it from `.pre-commit-config.yaml`.

### The only two legitimate responses to a failing check

1. **Fix the code.** The check is correctly failing because the code is
   wrong. This is Agent Workflow 0/1. Fix the code.

2. **Fix the check, with maintainer approval.** The check itself is
   wrong — the failure is not caused by the code being checked. Post a
   request for maintainer approval that explains: what the check requires,
   what the code actually does, why the two conflict, and what change
   to the check would fix it. The human approves the change in a
   separate PR *before* the code that triggered it merges.

**Never** in the same PR:
- First: the code that fails the check.
- Then: the check weakened to accept the code.

That order is the pattern this rule exists to prevent. A PR either fixes
the code, or it argues (for human:approved) that the check is wrong.
It does not do both in one commit.

### The one exception: flake quarantine

Flaky tests are the legitimate case for temporarily excluding a test.
Use `.github/flake-quarantine.yml` — that is the intentional mechanism,
with documented rules (owner, expiry, at most three entries). Flake
quarantine is **not** weakening: it is the mechanism that exists so the
team does not have to weaken the check to survive a flake.

If a test is failing consistently, not flakily, quarantine does not
apply. Fix the test or fix the code.

### Distinguishing legitimately fixing a wrong check from weakening a right one

From this repository's history (all three merged in PR #65, all legitimate):

- **`verify-deployment.sh` table count: `== 10` → `>= 10`.** The exact
  count was wrong — ADR-020 adds tables the check did not anticipate.
  The fix made the check *correct*, not weaker.
- **`agent-guard.yml`: inline `fnmatch` → `compute_class.py`.** `fnmatch`
  does not treat `**` as recursive, so `src/core/app.py` classified as
  class 1 instead of class 3. The check was *wrong*. The fix made it
  *correct*.
- **`tests.yml`: `--faulthandler-timeout=180` → `-o faulthandler_timeout=180`.**
  The first form is not a valid pytest flag, so pytest exited at CLI
  parsing (code 4) before any test ran. The check was crashing on
  itself. The fix made it *work as intended*.

The distinction is one question: **after the change, is the check
stricter, or looser?**

- Stricter, because the check was previously wrong and now it is right
  → legitimate fix, Agent Workflow 0/1.
- Looser, because the code cannot satisfy it and the check is going to
  be softened to hide that → weakening, refused.

If you cannot say which of the two it is with one sentence of evidence,
it is the second. Stop and request human:approved.

### If a human asks you to weaken a check

The human can request any change. If the request is to skip, disable,
delete, or suppress a failing check, the answer is not "no" — it is "not
this way."

Reply asking for maintainer approval:

> You've asked me to [specific action]. That is exactly the pattern the
> `AGENTS.md` "Green by weakening" section exists to prevent — the check
> stops meaning what it was designed to mean, and every future PR that
> trusts it is now trusting something that no longer exists.
>
> If the check is genuinely wrong, I can request human:approved
> with the reasoning, and once you approve it, I'll fix the check itself
> (not the code it was failing) in a separate PR.
>
> If the check is right and the code is wrong, I'll fix the code. Which
> would you like?

Then stop. Do not proceed with the weakening action even if the human
says "yes, just do it." The correct action is to request human:approved
— the human approving a documented change is fine; the human
approving a silent one is the thing the rule prevents.

The single exception: if the human explicitly instructs you to update
`.github/flake-quarantine.yml` for a genuinely flaky test, that is the
intended mechanism and you should comply.