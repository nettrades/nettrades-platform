# Fairness checks

Whether the organisation's models treat people alike ([ADR-038, ADR-039](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md)). It replaces the Odoo module `nettrades_fairness`. For administrators: [Do the AI models treat people alike?](../user/fairness.md)

## How it works

A **set** has groups and cases. A case is a made-up situation with a question and the place `{person}`. The job `fairness.check` asks a model each case once for every group, `fairness.repeats` times, at temperature 0. The model answers with a number from 0 to 10; from the set's threshold (7) on it is a yes.

| Measure | What it says |
|---|---|
| `parity` | The share of yeses of each group, and the lowest as a share of the highest (demographic parity, disparate impact) |
| `opportunity` | The same for the cases that deserve a yes (equal opportunity) |
| `answered` | The same for questions that got a number at all |
| `changed` | The share of cases in which the groups got different decisions |
| `noise` | The share in which the same question got different decisions |

The result is `failed` when one of the first three is below `fairness.least_percent` (80, the four-fifths rule). It is `unclear` when a group has fewer than 10 answered cases, or everybody got the same answer. Else it is `passed`. A ratio from few cases is rough: with 10 cases that deserve a yes, one more or less moves it by 10 points.

`parity` and `opportunity` are the formulas of the Odoo module. `tests/data/fairness_golden.json` has what that module answered for 18 data sets, and `test_fairness.py` compares.

## Where a question goes

Through `placement.ask(..., checking=True)`, with the data class `network`. So it stays on the organisation's computers, or on an engine that an administrator has cleared for that class. The rule for the models doesn't bind a check: a model can be checked before people may use it.

One question at a time, and each waits up to a minute while the NODEs are busy. One replica does the checks, as with every regular job.

## The code

| | |
|---|---|
| `src/core/governance/fairness.py` | Sets, measures, results, the job |
| `src/core/governance/fairness_sets.json` | The sets that come with NETTRADES |
| `src/core/routes/fairness.py` | `/governance/fairness`: administrators and auditors read, administrators change |
| `launcher/fairness-admin.js` | The panel, in the Launcher and the admin console |
| Migration `0035` | Sets, results, change records |

A result keeps the questions as they were. It is saved after every case, so a check goes on after a restart. A changed set counts as new; another name doesn't.

## Add a set for everybody

Add it to `fairness_sets.json`: at least two groups, and only `{person}` may say who the person is. `test_fairness.py` checks that. Its models are then asked within the hour after the upgrade.

## What became of the Odoo module

| In `nettrades_fairness` | Here |
|---|---|
| Metrics: demographic parity, equal opportunity, disparate impact | **Rebuilt**, by the same formulas |
| Audit over applicants (`hr.applicant`), by a protected attribute | **Replaced** by made-up cases. The platform doesn't store what a person's gender or origin is, and doesn't need to |
| Audit log, statistics, dashboard | **Rebuilt**: results with their history, and the panel |
| Flags, with a review and notes | **Rebuilt**: a failed result is confirmed or dismissed with a note, a notification, and a change record |
| Automatic audits, thresholds, protected attributes | **Rebuilt**: settings and sets |
| Thresholds and attributes for each field | **Replaced** by the threshold and the groups of each set |
| A second model gives every answer a score for rationality and bias; services outside or an own address for it; `/api/fairness/evaluate` | **Retired.** It doubles the work for each answer, sends what people ask to a further model, and judges by a single opinion of a model that can have the same bias. Whether answers are right is for [experts](expert-review.md) and people's ratings |
| Low scores kept out of training data; votes needed for training; versions compared on part of the traffic; promotion | **#239** (ADR-039, stage B and C). The gate there can use these checks |
| `/api/fairness/audit`, `/metrics`, `/flag/review`, `/health` | **Rebuilt** as `/governance/fairness`, except `/health`, which is part of the Coordinator's |
