# Agent Decision Workflow

Every change falls into exactly one agent workflow level. The level determines
whether the agent proceeds, stops, or is forbidden. The `agent-guard` workflow
computes the required level from the files touched and **fails if the declared
level is lower than the computed level**.

## Agent Workflow 0 — Autonomous
Formatting, whitespace, comments that do not change meaning, dependency patch
bumps that resolve a CVE with no API change. Agent proceeds. Full suite must
pass.

## Agent Workflow 1 — Autonomous with evidence
A single-file bug fix accompanied by a **failing test that reproduces the bug**
before the fix and passes after. A new test for an existing behaviour. A doc
correction that matches the code. Agent proceeds, opens the PR as draft, posts
the before/after test output.

## Agent Workflow 2 — Clarify first
The issue has no acceptance criteria, or two valid approaches exist with
different trade-offs, or the file being touched has no tests. Agent posts a
`CLARIFY` comment with the options and their trade-offs and **stops**.

## Agent Workflow 3 — Decision request
Any of the following:

| Trigger | Examples |
|---|---|
| API surface change | New FastAPI route, new field on `/invoke`, new public function |
| Schema change | `deploy/docker/migrations/**`, `deploy/docker/init-infra.sql` |
| Auth / secrets / network | `src/core/identity/**`, `src/core/middleware/auth.py`, OpenBao policy, WireGuard config |
| CI change | `.github/workflows/**` |
| Dependency major bump | `requirements/*.in`, `launcher/package.json` major version |
| Connector contract | `nettrades-connectors/**` |
| **Node daemon change** | **`nettrades-node/**`** (Go daemon ships to millions of users) |
| Updater change | `nettrades-updater/**` (installs releases on the Coordinator's host) |

The PR cannot leave draft until a maintainer adds the `human:approved` label.
The maintainer reviews the PR body and the diff.

## Agent Workflow 4 — Forbidden
- `AGENTS.md` (the agent constitution)
- `DECISIONS.md`
- `LEGAL/**`
- `ETHICAL-STATEMENT.md`
- `CONTRIBUTING.md` CLA text
- Removing or weakening a required status check
- Removing a working feature that is referenced by an ADR

Agent does not touch these. A human must author and open the PR.

## Enforcement
`agent-guard.yml` maps changed files to the workflow levels above. If the PR's
`Agent Workflow:N` label is lower than the computed level, the job fails. If
the computed level is 4, the job fails unconditionally.

## Recorded review bypasses
- **2026-12-09**, PR #59: 7 checks pending under the old combined ruleset.
  Bootstrap — the fix raised the CI timeout, so verifying the fix
  required waiting for a run that would have been cancelled under the
  old timeout.
- **2026-12-09**, PR #61: 7 checks pending. Bootstrap — `agent-guard`
  could not pass on its own introduction.
- **2026-12-09**, PR #62: `agent-guard` and `Lint & Quality` both red.
  **Not justified.** Should have fixed the three bugs and pushed a
  fix commit, which is what PR #64 now does.
- **2026-12-14**, PR #92: `agent-guard` red (missing `Agent Workflow:3` label),
  merged via `--admin`. Not justified — should have added both labels
  (Agent Workflow:3 + human:approved) and let the `labeled` event
  re-trigger the guard to green before merging.
