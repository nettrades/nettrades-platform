# AGENTS.md — NETTRADES Agent Constitution

Read `README-AGENT.md` for the operational manual and `DECISIONS.md` for the
architecture record. This file is the contract; those are the references.

## Before you start
- One issue, one branch, one PR. Do not bundle.
- Read the issue's acceptance criteria. If they are missing, STOP and post a
  `CLARIFY` comment using `.github/AGENT-ESCALATION.md`.
- Read the ADRs for the area you are touching. If the issue contradicts an ADR,
  STOP — the ADR wins.

## Decision classes (full table: `.github/AGENT-DECISION-CLASSES.md`)
- **Class 0/1** — proceed autonomously. Formatting, tests, one-file bug fix with
  a failing-test-first proof, doc correction.
- **Class 2** — STOP and post `CLARIFY`. Ambiguous issue, two valid approaches.
- **Class 3** — STOP and post `DECISION-REQUEST`. New API endpoint, schema
  migration, auth/secrets/network, CI change, dependency major bump.
- **Class 4** — DO NOT TOUCH. `DECISIONS.md`, `LEGAL/`, `ETHICAL-STATEMENT.md`,
  removing a required check. The human opens the PR.

## Hard boundaries — never do these
- Never add `Co-authored-by`, `Signed-off-by`, or `Assisted-by` trailers.
- Never modify `DECISIONS.md`, `LEGAL/`, `ETHICAL-STATEMENT.md`.
- Never modify `.github/workflows/` without a Class 3 decision request.
- Never merge. Open the PR as **draft**; only the human merges.
- Never use `--admin` to bypass a required check. If a check is red, report it.
- Never claim "verified" before the command has run. Paste the output.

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