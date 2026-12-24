# HANDOFF — NETTRADES Platform

**You are picking up work. Here is how to start.**

Read three things, in this order:
1. This document (5 minutes) — constraints and verification.
2. [`docs/developer/STRATEGIC-ROADMAP.md`](STRATEGIC-ROADMAP.md) — why the
   phases are ordered the way they are.
3. [GitHub Issues](https://github.com/nettrades/nettrades-platform/issues)
   — the task queue. Filter by area (below).

**Do not read the whole codebase before acting.** Find your issue, respect
the invariants, run the verification, ship.

---

## 1. Finding work

Work is tracked on GitHub Issues, not in this file. **One issue, one session,
one commit.**

| If you work on… | Pick issues with |
|---|---|
| Launcher / Node | `gh issue list --label launcher` |
| Coordinator control plane | `gh issue list --label coordinator` |
| Odoo modules | `gh issue list --label odoo-modules` |
| Scripts / installer | `gh issue list --label scripts` |
| Documentation | `gh issue list --label docs` |
| Any bug first | `gh issue list --label bug --state open` |
| Blockers only | `gh issue list --label p0 --state open` |
| Easiest start | `gh issue list --label good-first-issue` |

Claim it before you start:

```bash
gh issue edit <number> --add-assignee @me
```

## 2. Invariants — do not violate these

These apply to every issue. If a fix requires breaking one, the fix is
wrong — open a discussion instead.

1. **Never silently downgrade models**. On track failure, fail loud with
HTTP 503 + `Retry-After: 30`. Never fall back to a smaller local model.

2. **Zero external data leakage by default**. `allow_external_api_fallback`
is False unless an admin explicitly enables it per cluster.

3. **Zero Odoo imports in** `src/core/`. The control plane reads
`nettrades_infra`, `checkpoints`, Valkey, OpenBao — never Odoo JSON-RPC.

4. **Node runs natively**. No Docker, no WSL2, no repo clone at runtime.
SQLite + OS keychain + bundled llama-server.

5. **OpenBao** `cluster_address = "0.0.0.0:8201"` in `docker-compose.yaml`
is mandatory for Raft. Do not remove it.

6. **The baseline must pass**. See §3.

## 3. Verification — run before every commit

```bash
./scripts/verify-deployment.sh
```

The last line must show no failures and no warnings:

```text
PASS: <n>  WARN: 0  FAIL: 0
```

The number of passing checks changes as checks are added (the Keycloak
checks, for example), so the target is `FAIL: 0` and `WARN: 0`, not a
fixed `PASS` count.

If it does not, your change regressed something. Fix it or revert. Do not
commit a regression with a note saying "will fix later" — that is how the
baseline drifts.

## 4. Reading order for deep context

Only if your issue requires it:

[Architecture.md](architecture.md) — three-tier topology

[connector-architecture.md](connector-architecture.md) — Odoo proxy + MCP

[DECISIONS.md](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md) — the current product is defined by ADR-006, ADR-025, ADR-031, ADR-034, ADR-040, ADR-041 and ADR-043 to ADR-049

[docs/archive/BUG-CATALOG-2026-12-07.md](../archive/BUG-CATALOG-2026-12-07.md) — reasoning for past fixes

[docs/archive/OLD-HANDOFF-2026-11-30.md](../archive/OLD-HANDOFF-2026-11-30.md) — historical context

## 5. Where to get help

* Task → file a GitHub Issue.

* Question → comment on the relevant issue.

* Progress → update the issue, not this file. The issue tracker is the log.

