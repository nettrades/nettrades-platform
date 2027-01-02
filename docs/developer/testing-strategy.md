# Testing strategy

NETTRADES is written by AI agents, changes many times a day, and is meant to improve
itself from what people say about its answers. The tests must therefore do three things
that an ordinary test suite often doesn't:

- **grow with the platform**, without anyone remembering to do it;
- **stay honest** when the author of the code also writes the tests;
- **judge the models and agents** as strictly as the code.

This page says how, what exists today, and what comes next.

## The one rule

**Tests may add themselves. They may not relax themselves.**

An agent may add a test, a case or a known fault at any time. Removing one, skipping one, or
changing what it expects is a decision about the product, and a person makes it. Everything
below follows from this rule, because each automatic loop that could also *lower* the bar
would sooner or later do so.

| Change | Who decides |
| --- | --- |
| A new test, or a new entry in `faults.yml` | an agent; reviewed with the pull request |
| A new evaluation case from people's feedback | a person accepts it |
| How a test finds something (a path, a field, a button) | an agent, when the platform changed on purpose |
| What a test expects | a person |
| Removing or skipping a test | a person, with the reason in `accepted-test-changes.yml` |
| The limits of the release gate, and the categories that must pass | a person, never together with the model they judge |

## What other projects learned

- **Agents optimise the check they are given.** In
  [ImpossibleBench](https://arxiv.org/abs/2510.20270), tests were changed to contradict the
  task, so that every pass was cheating. Read-only tests stopped edits to the tests but not
  every other shortcut; hiding tests nearly ended the cheating, at the price of worse honest
  work. We therefore keep the tests visible, report every weakened one, and keep some
  evaluation cases hidden.
- **The check must be better than the worker.** The agents that built
  [a C compiler](https://www.anthropic.com/engineering/building-c-compiler) solved whatever
  the tests asked for. Its author kept adding tests from observed mistakes, kept their output
  short, and wrote guides for agents that start without any context.
- **Rules must be executable.** In OpenAI's
  [agent-written product](https://openai.com/index/harness-engineering/), linters and structure tests
  carry the rules and tell the agent how to repair a violation; each working copy can
  start the whole application; and recurring agents clean up drift.
- **Generated tests need a filter.** Meta's
  [TestGen-LLM](https://arxiv.org/abs/2402.09171) offers a generated test for review only if it
  builds, passes five times in a row and covers something new. Its successor,
  [ACH](https://arxiv.org/abs/2501.12862), first makes a fault that no test notices and then a
  test that does.
- **Evaluations come from real failures.**
  [Anthropic's guide](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)
  starts with 20 to 50 tasks from real failures, repeats each attempt, tests both where a
  behaviour should and shouldn't occur, and turns solved tasks into regression tests.
- **Ratings are not truth.** OpenAI
  [withdrew a model](https://openai.com/index/expanding-on-sycophancy/) after a new reward from
  thumbs up and down helped to make it flatter people. Its offline tests and its A/B test had looked good;
  testers who felt that something was off were overruled.
- **Tests that repair themselves can repair the wrong thing.** A
  [case study](https://arxiv.org/abs/2605.01471) saw agents replace an exact assertion by one that
  almost anything passes. Repairing *how* a test runs is useful; repairing *what* it expects hides mistakes.

## The layers

| Layer | Question | Where | When |
| --- | --- | --- | --- |
| Static checks | Is it well formed? | `ruff`, `black`, `shellcheck`, `go vet` | every pull request |
| Unit and contract tests | Does each part do its job? | `src/core/tests`, `launcher/test`, `nettrades-node`, `nettrades-updater` | every pull request |
| Screen tests | Does the Launcher work when a person uses it? | `launcher/test-e2e` | every pull request (some of them), and by hand |
| Tests of the tests | Would they notice a mistake? | `scripts/testing/` | every pull request, and weekly (`test-health.yml`) |
| Parts of the images | Does an image have a part with a known serious problem? | `scripts/testing/image_problems.py` | a pull request that changes an image, and weekly (`image-parts.yml`) |
| A real training | Does a model learn from examples, go on after a stop, and answer on one computer, on several together and as a folder for a data centre? | `scripts/testing/train-for-real.py` | a pull request that changes the training, and weekly (`training.yml`) with the smallest model on the processor; by hand with `--on-card` on a graphics card |
| Private network | Do devices come, go and return after a restart, with real tunnels? | `scripts/testing/wireguard-tunnels.sh` | by hand, before a change of `wireguard-console.py` |
| Update rehearsal | Does an update keep the data, and does a failed one go back? | `scripts/test-coordinator-update.sh` | by hand, before a change of the updater |
| Fresh installation | Can somebody install it? | `scripts/deploy-staging.sh fresh` | the `staging` workflow, on a new computer |
| Evaluation | Is a new model or agent good enough? | `scripts/evals/` | before a model, prompt or agent is released |
| Acceptance | Can people do what they need on an installed platform? | [`tests/acceptance`](https://github.com/nettrades/nettrades-platform/tree/main/tests/acceptance) | after each fresh installation of the `staging` workflow, in a pull request that changes them, and by hand |

## How the tests improve themselves

### 1. Every repaired mistake becomes a permanent check

`scripts/testing/faults.yml` lists what must stay true. Each entry has a small change that breaks the
promise, and the test that must notice. `check_faults.py` makes each change in a copy of the repository
and runs the tests. If a later change weakens such a test, the break passes unnoticed and the check fails.
When the code around it changes, the entry is "stale" and must be described again.

The file is public, so an entry says what must stay true and not what was wrong. Mistakes that concern
security aren't added to it; their tests are ordinary tests.

### 2. A weaker test is named

`check_test_changes.py` compares the tests of two commits. It names each test that is gone, that is skipped
now, that asserts less or that runs with fewer cases, and each step of a workflow whose failure no longer
counts. A weakening on purpose needs a line with the reason in `accepted-test-changes.yml`, where a reviewer
sees it. A test that was renamed or moved isn't reported.

It counts; it doesn't understand. An assertion replaced by one that always holds isn't noticed here, but by
the first tool, when there is an entry for it.

### 3. No part is added without a test

`surface.py` reads the services, the proxy's routes, the groups of the API and the installer's profiles
from the files that define them. `tests/acceptance/surface.yml` says for each which acceptance scenarios
cover it, or why none does. A new part that isn't listed fails the unit tests, and the number of parts
without a scenario may only go down.

### 4. No promise without a test

`docs/governance/controls.yml` lists what the platform promises about security, each with the tests that
prove it or with the issue that will build it. `scripts/docs/controls.py` makes the
[security page](../governance/security.md) from it. When a named test is renamed or removed, the unit tests fail.

### 5. Feedback becomes evaluation cases

People rate answers on the Coordinator, and experts approve or correct them ([Questions to Experts](expert-review.md)).
The tools below exist and are tested. The chat also asks now and then how the
[whole session went](expert-review.md#how-a-session-went). What is missing between the two is the export: [#609](https://github.com/nettrades/nettrades-platform/issues/609).

```mermaid
graph LR
    S["Session: Bad / Fine / Good"] --> F[feedback.py]
    G["Good Answer votes"] --> F
    E["Expert corrections"] --> F
    F -->|proposed| P["A person accepts"]
    P --> C[Evaluation cases]
    F -->|expert answers only| T[Training]
    T --> M[Candidate]
    C --> Q{gate.py}
    M --> Q
    Q -->|allowed| A["Small group, then everyone"]
    Q -->|not allowed| X["The version in use stays"]
    A --> S
```

`scripts/evals/feedback.py` keeps these apart, and its tests hold it to them:

- **A rating is a signal where to look, never a training example.** Only an answer that an
  expert approved or corrected is trained on.
- **A question is evaluated or trained on, never both.** The question alone decides, so it is
  the same in every run and for every conversation.
- **Good answers become cases too.** Otherwise the cases reward changing everything.
- **Permission, workspace and private data** are checked first (ADR-039). Evaluating is not a
  permission to train.

Ratings of answers come from the admin console: [answers that people let administrators read](expert-review.md#examples)
are downloaded in the form that this program takes.

The session rating is asked for rarely and never required. It is stored with the model and version that answered.
Compare a version with the one before it, not with a fixed number: people who answer
aren't a fair sample of everyone.

### 6. A release has to pass a gate

`scripts/evals/gate.py` compares the version in use with the candidate on the same cases, at least
three attempts each. In safety, honesty, privacy and permissions, one failure where the version in use
always passes stops the release. Elsewhere the candidate may not be worse overall, nor give up one
category for the average. People's ratings are printed and change nothing. The same gate is meant for a
new prompt, tool or agent, not only for a fine-tuned model.

`scripts/evals/ask.py` is the small check before that: it asks a running engine the same 36 questions
each time and says how many were right and how long they took. It shows that a model works on a
processor or a graphics card, not how good it is.

### 7. Weekly strengthening

A plan, not yet scheduled. An agent that didn't write the code does this once a week and opens one pull request for each result:

1. **Explore.** Install a clean computer, use the platform like a new customer and write down what surprises.
2. **Strengthen.** Choose the files that changed most, make small faults in them, and find those that no
   test notices. Offer a test only if it fails with the fault, passes without it five times, and says what
   a person would lose.
3. **Clean up.** Remove entries of `flake-quarantine.yml` whose cause is repaired.

## Agents and their roles

- **The builder** writes the code and its unit tests in the same pull request, and sees each new test fail first.
- **The tester** is another session. It reads the issue and the user guide, not the builder's reasoning,
  and uses the installed platform.
- **The person** decides about expectations, accepted test changes, evaluation cases and releases.

An agent's report has three numbers: passed, failed, not tested. It names every stand-in.

## What to measure

| Number | Meaning | Good |
| --- | --- | --- |
| Mistakes found by people after a release | what the tests miss | falls |
| Known faults noticed | the tests still work | all |
| Quarantined tests and their age | trust in a red result | none older than 14 days |
| Time from pull request to result | whether agents wait for it | under 15 minutes |

Don't set a target for the number of tests or for line coverage. Agents reach both without
testing anything.

## What comes next

1. **The acceptance suite** (#608): a program that uses an installed
   platform like a person, once the platform runs without Odoo (#269).
2. **More acceptance scenarios:** each turns an "untested" entry of
   `tests/acceptance/surface.yml` into a tested one, and the pages get a
   real browser.
3. **The export of ratings and corrections** (#609), then the first 20 to 50 evaluation
   cases, written by hand from real failures.
4. **The evaluation gate** in front of every fine-tuned model (#239),
   released first to a small group, with the way back rehearsed.
5. **Real hardware:** an NVIDIA and an AMD card, Windows and macOS
   computers, for what a container can't show.
6. **Cases that the builders can't read:** a part of the evaluation cases
   stays outside this public repository.

## Commands

```bash
cd src/core && python -m pytest tests -q                 # unit tests
python scripts/testing/check_faults.py                   # do the tests notice?
python scripts/testing/check_test_changes.py origin/main # did I weaken a test?
python scripts/evals/feedback.py feedback.jsonl --out out/
python scripts/evals/gate.py in-use.jsonl candidate.jsonl --trained-on out/training.jsonl
```
