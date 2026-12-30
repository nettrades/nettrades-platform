# Acceptance tests

These tests use an **installed** Coordinator the way people do: they open its
address, sign in, ask a model, restore a backup and let a NODE join. The unit
tests in `src/core/tests` check the source; these check what becomes of it.

This page is for AI agents as well as for people. If you were asked to test the
platform, follow it from top to bottom.

## 1. Get an installed Coordinator

Pick the first one that you can use.

**A clean computer in a container.** It needs a Linux machine with Docker, 10 GB of
memory and 40 GB of free disk:

```bash
./tests/acceptance/lab.sh up one
./tests/acceptance/lab.sh install one coordinator     # 15 to 40 minutes
./tests/acceptance/lab.sh test one --changes-data
./tests/acceptance/lab.sh down one
```

Never test two profiles on the same computer: what the first one left behind
hides mistakes of the second.

**A new virtual machine or CI runner.** `./scripts/deploy-staging.sh fresh`
installs the Coordinator and runs these tests afterwards. The workflow `staging`
does that for each change on `main`.

**A Coordinator in use.** Only without `--changes-data`, and with its owner's
permission. From another computer, `NETTRADES_TARGET=<address>` runs the tests
that need nothing but the network.

## 2. Run and read

```bash
python3 -m pytest tests/acceptance -q
```

| Option | Meaning |
| --- | --- |
| `--changes-data` | also tests that sign in, write, restore and restart |
| `--slow` | also tests that install again (up to 90 minutes) |
| `NETTRADES_ACCEPTANCE_STRICT=1` | a test that couldn't run fails the run |
| `NETTRADES_ACCEPTANCE_MAY_SKIP=a.b,c.d` | except these scenarios |
| `NETTRADES_ACCEPTANCE_REPORT=file` | writes every result as JSON |
| `NETTRADES_INSTALL_LOG=file` | the installer's output, to look for secrets in it |
| `NETTRADES_NODE=file` | the program `nettrades-node`; without it, Go builds it |

The summary has one line for each result that isn't "passed". It begins with
`FAILED` or `NOT TESTED`. Report the three numbers separately: "not tested" is
not "passed".

With `--changes-data` the first administrator signs in, which uses up the first
password. The new one is in `~/.nettrades-acceptance-password`, readable for you
only. The restore test is about the data that it writes itself, but it brings the
whole system back to the moment of its backup.

### When a download is blocked

Some sandboxes don't allow Docker Hub or Hugging Face. Then:

- Say which address is blocked. Don't look for a way around the rule.
- List every stand-in in your report. A result that depends on one is a result
  about the stand-in. `scripts/make-test-gguf.py` makes a tiny model for loading
  and streaming; it says nothing about the quality of answers.

The use cases are in `test_use_cases.py`: two people work together, and each test
looks at what the *other* one sees. They cover asking an expert and finding the
answer again, workspaces that are kept apart, settings and rules for models,
numbers without content, rules for keeping conversations, and somebody who leaves.
`persons.py` has the signing in and the requests of the pages for them.

## 3. What to look for by hand

1. **The message and the fact differ.** Ask the system, not the installer.
2. **Somebody else answered.** A path can return 200 from the wrong service.
3. **It works because this computer is special.** Use a minimal system, as root
   and as a normal user, with and without the `docker` group.
4. **The second time.** Install again, with `--force`, after an interruption, and
   after a change of the address in `.env`. Look for a record from before.
5. **From outside.** Ask from another computer. `localhost` hides most mistakes
   of ports, names and certificates.
6. **What others can see.** Program arguments, logs, file modes, answers without a key.
7. **A new version of a library.** Unit tests can run with another one than the image.

## 4. After you find something

1. Write the test that fails because of it, and see it fail.
2. Repair the code, and see the test pass.
3. Add the promise to `scripts/testing/faults.yml`, so that nobody can break it
   unnoticed.
4. If only an installed system shows it, add a scenario here and to `surface.yml`.

A mistake that concerns security is reported privately ([SECURITY.md](../../SECURITY.md)),
not in an issue or a pull request.

## Rules for changing these tests

- Say what a person needs, not how the code does it. Then a test survives a rewrite.
- You may change *how* a test finds something, such as a path or a field, when the
  platform changed on purpose. You may not change *what* it expects to make it
  pass. If the expectation is out of date, that is a decision about the product: ask.
- Never turn a failure into a skip.
- Use only the standard library and pytest, and never print a value of `.env`.
