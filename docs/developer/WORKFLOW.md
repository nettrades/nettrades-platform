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

File-scope discipline
Issues are labelled with the area they belong to. Stay in that area.

| Label	| Files you may change |
|---|---|
| `launcher	| `launcher/**` |
| `coordinator	| `src/core/**`, `deploy/docker/**`, `scripts/phase-*.sh` |
| `inference	| `src/core/supervisor.py`, `src/core/rpc_scheduler.py`, `scripts/spoke-agent.py` |
| `odoo-modules	| `odoo-modules/**` |
| `scripts	| `scripts/**` (excluding `phase-*.sh`, which is coordinator) |
| `docs	| `docs/**`, `*.md` at root |

If your issue requires cross-area changes, split it into two issues first.
Cross-area commits are the primary cause of merge conflicts.

Rebase before pushing

```bash
git fetch origin
git rebase origin/dev-deployment1
```

Never `merge dev-deployment1` into your feature branch — always rebase on top.

### When done

1. Run `./scripts/verify-deployment.sh` — must pass `PASS: 32 FAIL: 0`.

2. Commit with `Closes #<number>` in the message so the issue closes on merge.

3. Push and open a PR. Do not push directly to `dev-deployment1` unless you
are the only session active.

4. Un-assign yourself: `gh issue edit <number> --remove-assignee @me`.

### When you are stuck

* Comment on the issue — do not edit HANDOFF.md to record progress.

* The issue is the log. Update it. Add screenshots, paste error output,
describe what you tried. The next session reads the issue to continue.



### Step 3 — Add area labels to the 32 existing issues

The labels `launcher`, `coordinator`, `odoo-modules`, `scripts` already exist but weren't applied to every issue. Apply them now based on the issue's primary file scope:

```bash
cd ~/nettrades-platform

# Launcher issues
for n in 7 8 9 10 28; do gh issue edit $n --add-label launcher; done

# Coordinator issues
for n in 3 11 12 13 14 15 17 21 22 23 24 25 26 29 30 33 34; do
    gh issue edit $n --add-label coordinator
done

# Odoo module issues
for n in 4 5; do gh issue edit $n --add-label odoo-modules; done

# Scripts / installer issues
for n in 32; do gh issue edit $n --add-label scripts; done

# Documentation / decision issues
for n in 18 19 20; do gh issue edit $n --add-label docs; done

# License header — deploy file
gh issue edit 16 --add-label coordinator

echo "Labels applied. Verify with:"
echo "  gh issue list --label launcher"
echo "  gh issue list --label coordinator"
```

Then verify the assignment makes sense:

```bash
gh issue list --state open --limit 100 --json number,title,labels \
  --jq '.[] | "#\(.number) [\(.labels | map(.name) | join(","))] \(.title)"'
```

Expected result: every issue has at least one area label. If any issue has only p1/p2 (no area), it needs a label added.