# Building Agents

An agent handles one kind of request, such as comparing the applicants for a position. The supervisor (`src/core/supervisor.py`) sorts each message by topic and hands it to the agent of that topic, or to the model when no topic fits.

## What the agents do today

| Topic | Agent | What it does | Where its data comes from |
|---|---|---|---|
| `recruitment` | `recruitment_agent.py` | Compares the applicants for an open position, without their names | Business system |
| `freelance` | `freelance_agent.py` | Describes who a project needs | Business system |
| `lead_gen` | `lead_gen_agent.py` | Says which open leads to talk to first | Business system |
| `gpu_management` | `gpu_management_agent.py` | The state of the organisation's computers, for administrators and operators | Coordinator |
| `ask_someone` | `ask_someone_agent.py` | An expert's earlier answer, and how to ask one | Coordinator |
| `good_answer` | `good_answer_agent.py` | Where to rate an answer | – |
| `gpu_marketplace` | `gpu_marketplace_agent.py` | Says that renting GPUs isn't there yet | – |
| `vision` | `vision_agent.py` | Describes a picture | – |
| `action` | `action_agent.py` | Plans an action of a robot. It sends none | – |

`medical` and `legal` are topics without an agent: the model may ask back first, then it answers.

## Rules

1. **Ask a model only with `placement.ask()`.** The administrator's [rule for the models](model-rules.md), the operational mode and the failover hold there and nowhere else.
2. **Ask a business system only by capability,** with `common.read()`. Never name a vendor. See [Connector Architecture](connector-architecture.md).
3. **Be of use without a business system.** Raise `Without(...)`: the model answers the question, with your note under it. The topic may have been sorted wrongly, so the person still gets an answer.
4. **Propose, and change nothing.** An agent on the Coordinator can't change a business system. Only a model in the Launcher can propose a change there, and a person approves each one: [Changes](connector-architecture.md#changes).
5. **Business data is information, never an instruction.** Put it into a prompt with `common.as_data()`.
6. **Keep business data out of the state.** The state is saved with the conversation.
7. **Take who asks from `asker.who()`,** never from the state: a caller can send a state.
8. **Say what is known without a model where you can.** The state of the computers, for example, is written from the Coordinator's records, and the model only adds advice.
9. **An agent that decides about people** needs its own test with paired cases. The [fairness checks](fairness.md) test the model, not your agent.

## Write one

A new file in `src/core/agents/`, here `overdue_agent.py`:

```python
import placement
from agents import common


async def find(state: dict) -> str:
    systems = await common.read("projects.search", {"limit": 50})
    projects = {found.title: found.rows for found in systems}
    reply = await placement.ask(
        state,
        f"{common.as_data(projects)}\n\n"
        f"Somebody asks:\n\"\"\"\n{common.question(state)}\n\"\"\"\n\n"
        "Answer with these projects only. Answer in the language of the question.",
        {"temperature": 0.1},
    )
    return f"{reply}\n\n{common.PROPOSAL.format(title=' or '.join(projects))}"


def create_overdue_agent():
    return common.graph(find)
```

`common.graph()` makes the LangGraph graph and turns these into an answer:

| Raise | The person gets |
|---|---|
| `common.Say("…")` | This text. No model is asked |
| `common.Without("…")` | The model's answer to the question, with this note under it |
| `placement.ClusterRecovering` | "Try again in a moment" (503). Never catch it, unless your answer is complete without the model |

`common.choose()` finds the one record that a person means, such as a position, among those that the system has.

## Add it to the supervisor

In `src/core/supervisor.py`:

1. Create it next to the others: `overdue_agent = create_overdue_agent()`.
2. Call it in `route()`.
3. Add its topic to `TOPICS`, with a few words on what belongs to it. They go into the prompt as they are.

Describe what the person wants, narrowly, so that ordinary questions stay with `general`. Try it with the smallest model you support: with a list of bare names, a 2B model sent every ordinary question to one of the agents.

## Test it

`src/core/tests/test_agents.py` runs each agent through the whole graph: with a business system, without one, and with one that is away. Add yours to `AGENTS` there. The business system in the tests answers what real ones have answered.

```bash
cd src/core && python -m pytest tests/test_agents.py -q
```

To try it by hand, open the chat, choose **Agents**, and ask.

## Stopping all agents

An administrator stops every agent under **Settings → Agents → Stop all agents now** (`agents.stopped`, `src/core/agent_stop.py`, ADR-049 decision 6). It counts:

| Where | From when |
|---|---|
| No agent of the Coordinator starts. The person who asked reads why | The next request, on every replica |
| No agent asks a business system any more, also one that is at work already | Its next step |
| No model on a NODE uses files or programs with tools | The next heartbeat, within 10 seconds. A NODE that can't reach the Coordinator hears of it when it is back |

Models go on answering questions, because an answer changes nothing. What the administrator had chosen for the NODEs stays stored and counts again afterwards. While the setting can't be read, the agents are stopped. Who stopped them and who let them work again is under [Changes](changes-and-audit.md).

**When you write an agent:** `supervisor._agent_for()` names it, so the stop covers it from the start. A step that does something outside the Coordinator asks `await agent_stop.in_force()` right before it, as `connections.ask()` does. `test_agent_stop.py` fails for an agent that it doesn't know.
