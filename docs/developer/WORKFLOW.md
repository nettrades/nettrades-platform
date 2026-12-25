# Working in parallel — agent workflow

Multiple sessions can work on this repository simultaneously. The rules that
keep them from colliding:

## Claim the issue first

```bash
gh issue edit <number> --add-assignee @me
```

If it already has an assignee, pick a different issue. Assigned issues
mean an active session is working on it.

### Check for existing branches

```bash
git branch -r | grep issue-<number>

```

If a branch like `feature/issue-7-*` exists, another session has already
started. Do not create a competing branch — pick a different issue or comment
on the existing PR.

### One issue, one branch, one commit

Branch naming:

```text
feature/issue-<number>-<short-slug>
fix/issue-<number>-<short-slug>
```

One logical change per commit. If your fix touches three files for three
unrelated reasons, that is three issues, not one.

### File-scope discipline

Issues are labelled with the area they belong to. Stay in that area.

| Label	| Files you may change |
|---|---|
| `launcher`	| `launcher/**` |
| `coordinator`	| `src/core/**`, `deploy/docker/**`, `scripts/phase-*.sh` |
| `inference`	| `src/core/supervisor.py`, `src/core/rpc_scheduler.py`, `nettrades-netsvc/internal/worker/` |
| `odoo-modules`	| `odoo-modules/**` |
| `scripts`	| `scripts/**` (excluding `phase-*.sh`, which is coordinator) |
| `docs`	| `docs/**`, `*.md` at root |

If your issue requires cross-area changes, split it into two issues first.
Cross-area commits are the primary cause of merge conflicts.

### Rebase before pushing

```bash
git fetch origin
git rebase origin/main
```

Never merge `main` into your feature branch — always rebase on top.

### When done

1. Run `./scripts/verify-deployment.sh` — the last line must show `WARN: 0  FAIL: 0`.

2. Commit with `Closes #<number>` in the message so the issue closes on merge.

3. Push the branch and open a **draft** PR against `main`. Never push to
`main` directly, and never merge: only the maintainer merges (`AGENTS.md`).

4. Un-assign yourself: `gh issue edit <number> --remove-assignee @me`.

### When you are stuck

* Comment on the issue — do not edit HANDOFF.md to record progress.

* The issue is the log. Update it. Add screenshots, paste error output,
describe what you tried. The next session reads the issue to continue.