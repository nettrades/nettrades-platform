# Security

This page is for people who install the platform, who look at it before they buy it, and who test it. It says what is true today, and which test proves it. To report a weakness, go to
[Reporting a weakness](#reporting-a-weakness).

## The idea in five sentences

- One Coordinator belongs to one organisation. What people do with it stays on the organisation's own computers unless an administrator allows something else.
- Nothing is allowed until somebody allows it. When a rule can't be read, the strictest one counts.
- When something fails, the platform says so. It doesn't answer with something less safe instead.
- What an administrator changes is recorded with who did it.
- A model is never the thing that decides whether something is allowed. Roles, rules and the database decide.

## What is true, and how it is tested

The tables come from [controls.yml](https://github.com/nettrades/nettrades-platform/blob/main/docs/governance/controls.yml). Each line that isn't
"planned" names its tests, they run on every pull request, and a line whose test is gone fails them. Some of the promises are also checked on a
[freshly installed Coordinator](https://github.com/nettrades/nettrades-platform/tree/main/tests/acceptance).

The numbers ASI01 to ASI10 are those of the
[OWASP Top 10 for Agentic Applications](https://genai.owasp.org/2025-12-09/owasp-top-10-for-agentic-applications-the-benchmark-for-agentic-security-in-the-age-of-autonomous-ai/).
They say which risk a line is about. They don't say that a risk is dealt with completely, and nobody outside has certified this list.

<!-- controls: written by scripts/docs/controls.py --write -->

### Who may do what

| What is true | Risks | Tests |
| --- | --- | --- |
| People sign in at one place, and a session ends when it is taken away there | ASI03 | [test_ui_sign_in.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_ui_sign_in.py), [test_identity_tokens.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_identity_tokens.py) |
| A role decides what somebody may do, and each route says which roles it is for | ASI03 | [test_identity_access.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_identity_access.py) |
| A key for a program has only its scopes, a quota and an end, and only its hash is stored | ASI03 | [test_application_keys.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_application_keys.py) |
| Without a strong service key the Coordinator answers nobody | ASI03 | [test_service_auth.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_service_auth.py) |
| An agent works with the rights of who asked, for that one run | ASI02, ASI03 | [test_agents.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_agents.py) |

### Whose data it is

| What is true | Risks | Tests |
| --- | --- | --- |
| The database itself keeps the workspaces apart | ASI03, ASI06 | [test_tenancy.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_tenancy.py), [test_files.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_files.py) |
| Uploaded files are encrypted, and a damaged one is never handed out | – | [test_files.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_files.py) |
| Conversations are for one person. Others read them only with a permission that ends, and each look is recorded | ASI03 | [test_conversation_access.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_conversation_access.py) |
| The organisation decides how long conversations are kept. A hold comes before every rule | – | [test_conversation_rules.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_conversation_rules.py) |
| The data of somebody who left can be deleted, and the report says what stays and why | – | [test_erasure.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_erasure.py) |
| Records of requests have no question, no answer and no key in them | – | [test_inference_api.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_inference_api.py) |

### Where requests may go

| What is true | Risks | Tests |
| --- | --- | --- |
| One switch decides whether anything may leave the organisation. When it can't be read, nothing may | ASI02 | [test_operational_mode.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_operational_mode.py) |
| Another model never answers in silence | ASI08, ASI09 | [test_model_rules.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_model_rules.py) |
| A request goes only to engines that are allowed its class of data. An unknown class counts as the strictest | – | [test_placement.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_placement.py) |
| A connected system is asked only for what the administrator ticked, for the workspaces they chose | ASI02, ASI07 | [test_connections.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_connections.py) |
| Every request that leaves the installation takes one way out, and is recorded | ASI02, ASI10 | [test_egress.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_egress.py), [test_what_left.py](https://github.com/nettrades/nettrades-platform/blob/main/tests/acceptance/test_what_left.py) |

### What models and agents get to read and do

| What is true | Risks | Tests |
| --- | --- | --- |
| Text from documents and systems is marked as data, and a document can't end its own quotation | ASI01, ASI06 | [test_grounding.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_grounding.py), [test_agents.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_agents.py) |
| Known phrases of attacks are found in a request. This is a help and not a boundary, so nothing depends on it alone | ASI01 | [test_prompt_injection.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_prompt_injection.py) |
| Documents are opened by a service that has no way to anything else, with limits | ASI05 | [test_document_reader.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_document_reader.py), [documents_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/documents/documents_test.go) |
| An answer from documents brings the passages it was given | ASI09 | [test_grounding.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_grounding.py), [documents_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/agent/documents_test.go) |
| An expert can approve or correct an answer, and nobody answers their own question | ASI09 | [test_reviews.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_reviews.py) |
| Before an agent changes something, a person sees exactly what, and no answer means no | ASI01, ASI02, ASI09, ASI10 | planned: [#293](https://github.com/nettrades/nettrades-platform/issues/293) |
| On a person's computer, a model changes a file only after they saw the change and said yes | ASI01, ASI02, ASI09 | [change_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/agent/change_test.go), [agent_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/api/agent_test.go), [text-changes.test.js](https://github.com/nettrades/nettrades-platform/blob/main/launcher/test/text-changes.test.js) |
| An agent has a budget, and one switch stops all of them | ASI08, ASI10 | planned: [#293](https://github.com/nettrades/nettrades-platform/issues/293) |
| A tool from outside is approved with its description and its program, and asks again when they change | ASI02, ASI04 | [servers_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/agent/servers_test.go) |
| Code that an agent writes runs in a sandbox | ASI05 | planned: [#284](https://github.com/nettrades/nettrades-platform/issues/284) |

### Computers and networks

| What is true | Risks | Tests |
| --- | --- | --- |
| Each NODE signs what it sends with a key of its own, and a message counts once | ASI03, ASI07 | [test_node_enrolment.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_node_enrolment.py) |
| A NODE knows its Coordinator's certificate authority and sends nothing to anybody else | ASI07 | [test_node_tls.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_node_tls.py), [pin_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/coordlink/pin_test.go) |
| The organisation's rules come before a person's settings on its NODEs. Before they are known, the strictest count | ASI10 | [policy_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/policy/policy_test.go) |
| On Linux, the inference engine reads its models and not the home folder | ASI05 | [landlock_linux_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/sandbox/landlock_linux_test.go) |
| The ports of a GPU worker are open for its Coordinator only, or the worker doesn't start | ASI07 | [firewall_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/firewall_test.go), [rpcfw_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/rpcfw/rpcfw_test.go) |
| Each port that a service publishes names the address it listens on, and the Coordinator has no way to Docker | – | [test_compose_hardening.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_compose_hardening.py) |
| The Launcher's window shows its own page only, and answers only that page | – | [window-guard.test.js](https://github.com/nettrades/nettrades-platform/blob/main/launcher/test/window-guard.test.js) |

### Records and recovery

| What is true | Risks | Tests |
| --- | --- | --- |
| Every change of the administration is recorded with who made it, and a record that was changed later is named | ASI10 | [test_audit_chain.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_audit_chain.py) |
| An encrypted backup opens on a new computer with the recovery kit | – | [test_backup_restore.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_backup_restore.py), [test_recovery_kit.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_recovery_kit.py) |
| An installation, an update or a repair never deletes people's data | – | [test_force_keeps_data.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_force_keeps_data.py) |

### What the platform is made of

| What is true | Risks | Tests |
| --- | --- | --- |
| Images have a version and a digest, and each action of the build a commit | ASI04 | [test_container_images.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_container_images.py), [test_workflow_actions_pinned.py](https://github.com/nettrades/nettrades-platform/blob/main/src/core/tests/test_workflow_actions_pinned.py) |
| A model is used only when its checksum is right | ASI04 | [download_test.go](https://github.com/nettrades/nettrades-platform/blob/main/nettrades-node/internal/models/download_test.go) |
| The Launcher installs an update only when its signature and its file are right | ASI04 | [update-signature.test.js](https://github.com/nettrades/nettrades-platform/blob/main/launcher/test/update-signature.test.js) |

### The risks

| | |
| --- | --- |
| ASI01 | Agent Goal Hijack |
| ASI02 | Tool Misuse and Exploitation |
| ASI03 | Identity and Privilege Abuse |
| ASI04 | Agentic Supply Chain |
| ASI05 | Unexpected Code Execution |
| ASI06 | Memory and Context Poisoning |
| ASI07 | Insecure Inter-Agent Communication |
| ASI08 | Cascading Failures |
| ASI09 | Human-Agent Trust Exploitation |
| ASI10 | Rogue Agents |

<!-- /controls -->

## What you do yourself

| | |
| --- | --- |
| **The disk of the server** | Encrypt it. The platform encrypts uploaded files and backups; the database lies on the server's disk. |
| **The recovery kit** | Make it after the installation and keep it apart from the server. Nobody can open an encrypted backup without it, not even we. See [Backup and restore](../developer/backup-and-restore.md). |
| **Updates** | Leave them on for the Launcher and the NODEs. The Coordinator asks an administrator before a new major version. |
| **Who is an administrator** | Few people, each with an account of their own. |
| **The record of changes** | Look at it now and then, and hand it over with its signature when somebody asks. |

## Reporting a weakness

Please don't open a public issue. Use one of these:

- [Report it on GitHub](https://github.com/nettrades/nettrades-platform/security/advisories/new). Only the maintainers can read it.
- Write to [security@nettrades.ai](mailto:security@nettrades.ai).

Say what you found, how to see it again, and what somebody could do with it. You get an answer within 48 hours and hear how it goes on.

- Look only at installations that are yours or whose owner agreed. Don't read, change or delete what belongs to others.
- Give us time to repair it before you tell anybody else, and agree on the day with us.
- We name you in the [advisory](https://github.com/nettrades/nettrades-platform/security/advisories) if you want that. There is no payment for reports.

Reports about people being tricked, and about traffic that is only large, aren't what this address is for.

## Which versions are looked after

There is no release yet. Until then, repairs are made on the branch `main`. With the
[first release](https://github.com/nettrades/nettrades-platform/issues/639), this page says how long each version gets them.

## Next steps

- [Privacy policy](privacy.md)
- [Testing strategy](../developer/testing-strategy.md)
- [Architecture decisions](https://github.com/nettrades/nettrades-platform/blob/main/DECISIONS.md)
