# Growth paths: from one computer to many sites

**Date:** 2026-12-26. **Companions:** [capabilities and use cases](capabilities-and-use-cases.md), [a large organisation](use-case-large-organisation.md). **Decisions:** ADR-024, 036, 040, 041, 044, 045 in `DECISIONS.md`.

An installation starts small and grows. This page says which steps there are, what each one adds, what works today, and what we learned from other systems about growing and upgrading.

## 1. The rule

**Growing adds something. It never means installing again, moving to another edition or changing how people work.**

- A person's NODE stays as it is when it joins a Coordinator.
- A Coordinator keeps its address, accounts, keys and data when servers are added.
- Every stage uses the same images from the same signed release (ADR-041), so there is one update process to learn and to test.
- Each step can be taken back.

## 2. The stages

| Stage | What is added | Decision | Today |
|---|---|---|---|
| 1. One computer | the Launcher with its NODE | ADR-033 | works |
| 2. A team | a Coordinator: sign-in, rules, web chat, API keys | ADR-034, 044 | works |
| 3. More computing | more NODEs and GPU workers | ADR-024, 047 | works, one token for each computer; whole rooms at once: ADR-048 |
| 4. A data centre | vLLM, SGLang or Dynamo there, registered as an engine; it takes over when the local computers are busy | ADR-045 | works for engines that already run |
| 5. A bigger server | the Coordinator moves to it | ADR-014 | by backup, recovery kit and restore, by hand |
| 6. More servers | the Coordinator goes on when one server fails, and updates without a pause | ADR-036 | missing |
| 7. Kubernetes | the same services in a cluster the organisation already runs | ADR-036 | missing; the files in `deploy/kubernetes` are an old prototype |
| 8. More sites | one Coordinator for each site, which lend each other capacity under rules | ADR-040 | missing |
| 9. The HUB | experts, capacity and agents from outside | ADR-037 | missing |

Nobody has to go through all of them, and the order can differ: an organisation with a data centre starts at stage 4.

## 3. Five journeys

"Works" means that it is on `main` or ready in a pull request, in December 2026.

**A. A public AI website.** Starts on one rented or own server with a domain name. Then GPU servers, then a second server.

- Works: domain, certificate, sign-in, web chat, own name and first page, API keys with limits, backups.
- Missing: people who sign up by themselves and confirm their e-mail address; limits for each person; a way to connect a payment provider; stages 6 and 7.

**B. A small office with confidential documents.** One computer in the office, mode 100% Sovereign AI. Then a NODE on each desk.

- Works: everything on one computer, access to documents by workspace, a backup every night.
- Missing: nothing to start. For the long run: the update policy on a screen, because nobody there looks after servers.

**C. An organisation with a high bill for AI.** One address for all requests. Its own computers answer first, then its data centre, and an outside service only where the rules allow it.

- Works: one address with NETTRADES keys, own computers first, overflow to registered engines, usage by workspace.
- Missing: outside AI services in Cloud mode, with a budget; prices beside the usage, so that the saving can be seen.

**D. A campus.** Hundreds of computers that are idle at night, a data centre, and parts with very different rules: research, confidential work, young companies with public websites.

- Works: workspaces with their own members, rules for models, and keys; the data centre as an engine.
- Missing: adding a room of computers at once (ADR-048); a mode for each workspace. Confidential work and a public website should have **Coordinators of their own**, not only workspaces: separate administration, keys and backups. They share capacity through stage 8.

**E. A group with sites in several countries.** A Coordinator at each site, so that work goes on when the line is down and data stays in its country. Rules for all come from one place and can only be made stricter.

- Missing: stage 8.

## 4. What to add first

Most installations run out of GPU time long before the Coordinator is busy: an answer takes seconds of a graphics card and milliseconds of the router. So:

1. **Another NODE, GPU worker or engine.** It is the cheapest step, needs no pause and can be undone.
2. **A bigger server**, when the database or the memory is the limit.
3. **More servers**, when a pause of some hours after a failure isn't acceptable. That is a reason of its own: the number of people isn't.
4. **Kubernetes**, when the organisation already runs it.

How many people each size serves has to be measured, not guessed. GitLab publishes [sizes tested with a load](https://docs.gitlab.com/administration/reference_architectures); NETTRADES will do the same.

### Is Kubernetes a good idea?

As an option, yes. As the base, no.

- **It fits the design.** The services keep their state in PostgreSQL, Valkey, OpenBao and the file store, so a cluster can run several copies. A Helm chart would use the same images and the same signed release.
- **It would make small installations worse:** more memory, more parts that can fail, more knowledge needed. GitLab advises Kubernetes [only to people with experience in it](https://docs.gitlab.com/administration/reference_architectures), and uses one machine below 2,000 users.
- **Hiding a cluster in the installer doesn't remove the difficulty.** Replicated does this for software makers. Its documentation says that a cluster needs [three controllers to survive a failure](https://docs.replicated.com/embedded-cluster/v2/embedded-manage-nodes).
- **What runs where:** the Coordinator's services and data-centre engines can run in the cluster. People's computers never join it. They are NODEs, as everywhere else.
- **The database** stays outside the chart, or runs under an operator made for it (CloudNativePG).

The stage before it, several servers without Kubernetes, comes first. It needs **three** computers, of which the third can be small: two alone can't tell a failed partner from a broken line.

## 5. What other systems teach

| What happens elsewhere | The rule here |
|---|---|
| **SAP:** companies changed the core, and upgrades became projects. SAP now asks for a [clean core](https://learning.sap.com/courses/sap-enterprise-architects/exploring-how-to-make-extensions-clean-core-compliant_d285a299-b152-452f-9cb4-ed3f6e382b10): extensions stay outside and use public interfaces | Own code never lives in the platform's files (section 6) |
| **Odoo:** modules change the core's models and views, so they [have to be made to work again](https://www.odoo.com/documentation/20.0/developer/howtos/upgrade_custom_db.html) for each version | No code of others runs in the platform's processes, and nobody else writes to its tables (ADR-023, 032) |
| **Salesforce:** three releases a year for everybody, with a [preview to try them first](https://admin.salesforce.com/blog/2025/admin-winter-26-release-dates-countdown) | Updates come by themselves, and an organisation can try one on a copy first |
| **GitLab:** a pause-free upgrade goes [one minor release at a time](https://docs.gitlab.com/update/zero_downtime), in a fixed order of parts | From any supported release directly to the newest (ADR-041) |
| **Open WebUI:** with several copies, [only one may run during an update](https://docs.openwebui.com/enterprise/deployment/kubernetes-helm.md) | Two neighbouring versions work side by side, so copies are replaced one after the other |
| **Dify:** a release needed a newer database version, and people had to [step through its versions by hand](https://docs.dify.ai/en/self-host/deploy/troubleshooting/weaviate-server-migration-path) | The updater does the major upgrades of the parts too |
| **Home Assistant:** add-ons made by others [aren't reviewed](https://www.home-assistant.io/blog/2026/11/04/release-202611/) and can break the system | Agents and modules are signed, limited to what they declare, and checked against the next version before it is installed |

The common mistake is the same each time: the system lets people change it in places that the next version replaces.

## 6. Own code, agents and modules

From the easiest to maintain to the hardest:

1. **Settings.** Name, logo, first page, models, rules, limits. They stay with every update.
2. **Agents and assistants** as signed packages: instructions, knowledge, tools and tests, no program ([agent standards](agent-standards-and-marketplace.md), #288, #430). They run on the buyer's own hardware and with its own models.
3. **Own services beside the platform.** A container of the organisation that uses the public interfaces: the inference API with a NETTRADES key, connectors, later MCP and events. The files are in a folder that updates never touch. Before an update, the updater checks that the services still fit, and says so if not.
4. **A changed copy of the platform.** The licence says who may. An update replaces changed files, so such a copy has to build its own images, sign its own releases and take over every correction itself. Whoever needs this should ask for an interface first.

Today 1 works. 2 is designed. For 3 the interface is there, but not the folder, the network and the check.

## 7. Patches, updates and upgrades

| Kind | How often | Who does what |
|---|---|---|
| Security patch | when needed | by itself in the next night; an organisation can wait at most 7 days |
| Release | when there is one | by itself in the maintenance window, after a backup, with a check and a way back |
| Major version of a part (PostgreSQL, OpenBao) | every few years | by the updater, like a release (planned) |
| Operating system | all the time | by the system's own security updates |
| NODEs | after their Coordinator | the Coordinator decides, a few first and then the rest |

What the updater does today is in [coordinator updates](coordinator-updates.md); what is left is in #11. With several servers, one after the other is updated while the others answer.

**Recovery.** A backup every night can lose a day. With several servers the aim is 15 minutes (ADR-036), which needs the database's log to be saved all the time. The tools for this change hands: pgBackRest was archived in April 2026 and taken up again in May; it [publishes releases again](https://pgbackrest.org/release.html). So the platform hides the tool behind its own commands, and a restore is tested every week.

## 8. The order of work

1. **Install, add, remove and update from one place:** modules and the Launcher's Library (#589, #590), releases (#11).
2. **One command moves a Coordinator to another computer**, with its address, accounts and keys.
3. **A place for own services** that updates leave alone.
4. **A public website:** sign-up, limits for each person, a connection for payments.
5. **More servers:** files in a shared place (#554), several copies of each service, the database with a second computer, the log saved all the time. Then a measurement for each size.
6. **More sites:** two Coordinators linked by an invitation (ADR-040), whole requests only.
7. **A Helm chart** from the same release, which replaces the prototype.

The tracking issue is [#591](https://github.com/nettrades/nettrades-platform/issues/591).
