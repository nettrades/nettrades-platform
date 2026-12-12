# Agent Decision Classes

Every change falls into exactly one class. The class determines whether the
agent proceeds, stops, or is forbidden. The `agent-guard` workflow computes the
class from the files touched and **fails if the declared class is lower than the
computed class**.

## Class 0 — Autonomous
Formatting, whitespace, comments that do not change meaning, dependency patch
bumps that resolve a CVE with no API change. Agent proceeds. Full suite must
pass.

## Class 1 — Autonomous with evidence
A single-file bug fix accompanied by a **failing test that reproduces the bug**
before the fix and passes after. A new test for an existing behaviour. A doc
correction that matches the code. Agent proceeds, opens the PR as draft, posts
the before/after test output.

## Class 2 — Clarify first
The issue has no acceptance criteria, or two valid approaches exist with
different trade-offs, or the file being touched has no tests. Agent posts a
`CLARIFY` comment with the options and their trade-offs and **stops**.

## Class 3 — Decision request
Any of the following:

| Trigger | Examples |
|---|---|
| API surface change | New FastAPI route, new field on `/invoke`, new public function |
| Schema change | `deploy/docker/init-infra.sql`, any migration file |
| Auth / secrets / network | `src/core/odoo_proxy/auth.py`, OpenBao policy, WireGuard config |
| CI change | `.github/workflows/**` |
| Dependency major bump | `requirements/*.in`, `launcher/package.json` major version |
| Connector contract | `src/core/odoo_proxy/**`, `src/mcp/**` |
| **Node daemon change** | **`nettrades-netsvc/**`** (Go daemon ships to millions of users) |

Agent posts a `DECISION-REQUEST` using `.github/AGENT-ESCALATION.md` and stops.
The PR cannot leave draft until a maintainer adds the `human:approved` label.

## Class 4 — Forbidden
- `DECISIONS.md`
- `LEGAL/**`
- `ETHICAL-STATEMENT.md`
- `CONTRIBUTING.md` CLA text
- Removing or weakening a required status check
- Removing a working feature that is referenced by an ADR

Agent does not touch these. The PR must be opened by a human.

## Enforcement
`agent-guard.yml` maps changed files to the classes above. If the PR's
`class:N` label is lower than the computed class, the job fails. If the computed
class is 4, the job fails unconditionally.