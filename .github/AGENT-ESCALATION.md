# Agent Escalation Template

Use this template for every `CLARIFY`, `DECISION-REQUEST`, or `BLOCKED` comment.
Post it **on the issue**, not the PR, so the decision is findable later.

## For CLARIFY (Class 2)

```markdown
## CLARIFY — Class 2

**Issue:** #NN
**Question:** <one sentence>

**Options:**
1. <option A> — pro: <…>; con: <…>
2. <option B> — pro: <…>; con: <…>

**What I will do when answered:** <one sentence>
**What is parked until then:** <files or scope>

## DECISION REQUEST — Class 3

**Recognition:** <why this is a decision, one sentence>
**Issue:** #NN
**ADR reference:** <ADR-XXX or "none">

**Options:**
1. <option A> — pro: <…>; con: <…>
2. <option B> — pro: <…>; con: <…>

**Recommendation:** <which option and why, one sentence>

**Default if no reply:** none. The agent does not proceed.

**Park-and-continue scope:** <what can proceed in parallel>
**Pause-scope:** <files that are frozen until answered>

**Blast radius if wrong:** <what breaks, one sentence>

**Quick-reply:** `approve 1` or `approve 2` with the reasoning.

## For BLOCKED (second failure of the same check)

## BLOCKED — Class <N>

**Issue:** #NN
**Check:** <name of the failing check>
**Attempts:** 2
**Command:** `<exact command>`
**Output:**

<paste the last 40 lines>

```text
**What I tried:** <one line per attempt>
**What I need:** <human decision or fix>
```

```text 
A maintainer approves a `DECISION-REQUEST` by adding the `human:approved`
label and replying `approve <n>`. The agent reads the label, proceeds, and
quotes the approval in the PR body.
```