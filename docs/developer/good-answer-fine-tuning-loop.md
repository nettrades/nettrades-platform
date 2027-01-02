# The loop: from a question to a better model

NETTRADES gets better with the people who use it, and people stay in control of every
change ([ADR-039](architecture.md#10a-the-expert-loop-adr-039)). This page shows the
whole circle and what of it is there.

```mermaid
graph LR
    Ask[Somebody asks] --> AI[The AI answers]
    AI --> Expert[An expert approves<br/>or corrects it]
    Expert --> Know[Colleagues find<br/>the answer at once]
    Expert -->|who asked allows it| Set[Examples]
    Set --> Train[A model learns]
    Set -->|kept back| Compare
    Train --> Compare[It is asked what it<br/>has never seen]
    Compare --> Person{A person<br/>decides}
    Person -->|yes| Ask
    Person -->|no| Set
```

There are two ways to learn, and both begin with the same answer of an expert:

| | At once: knowledge | Later: a trained model |
|---|---|---|
| Good for | Facts, rules, prices | Tone, form, usual wording |
| When | With the next question | When somebody trains, with some hundreds of answers |
| Take it back | It is gone at once | The model has to be made again without it |
| Says where it is from | Yes | No |
| More | [Questions to experts](expert-review.md) | This page |

## What is there

| Step | State |
|---|---|
| Ask an expert, about an answer of the AI too; approve, correct, answer | There: [Questions to experts](expert-review.md) |
| Ratings (👍 👎) of the AI and of experts | There. They show which model helps people, and who is a good expert. **Nothing is trained with them**: a rating says that somebody was pleased, not that the answer was right |
| The approved answer is found with the next question | There, for the people of the workspace |
| Examples from the answers of experts | There: below |
| Training | There: [Training on the server](training-on-the-server.md) |
| Compare the new model with the one in use | By hand: [Testing strategy](testing-strategy.md). On the screen: [#239](https://github.com/nettrades/nettrades-platform/issues/239) |
| Tell the administrators that there is enough to learn from | [#239](https://github.com/nettrades/nettrades-platform/issues/239) |

## Examples from the answers of experts

It is turned off. An administrator turns on **A model of your own can learn from the
answers of your experts** in the settings. Then **Train a model → Examples → From the
answers of your experts** makes a set of one workspace. From there on it is a file of
examples as any other.

**What becomes an example.** The question, with the answer that an expert wrote, or
the answer of the AI that an expert approved, with what the expert added. All of this
has to be true:

- Who asked said yes to it for this question, and neither they nor the expert objects.
- It was asked after the setting was turned on.
- It isn't marked as sensitive personal data.
- Nothing in it looks like a key, a password, an e-mail address or a number of a
  person. Names aren't found by this check.
- It isn't longer than 20,000 characters, and no newer question is the same.
- There are not more than 100 of the same person, so that nobody steers a model by
  asking a lot.

A set has at least 10 answers and at most the 5,000 newest ones.

**Kept back.** About a fifth of the questions isn't learned. They are for asking the
new model what it has never seen. Which ones depends on the question alone. So the same
question is never on both sides, whoever asks it, in every set.

**One workspace.** A model can repeat what it has learned, to everybody who uses it.
So a set has the answers of one workspace, and the administrator confirms that its
people may know them. Nobody else can ask the model: the Coordinator checks that
before a question reaches it, in the chat, for applications and for agents, whatever
[the rules for the models](model-rules.md) say. No computer gets a copy of it. The
Coordinator knows the model by its name, so don't rename its file.

**Taken back.** A set holds which answers belong to it, not their texts. They are read
when a training starts. So an answer whose permission was taken back, that somebody
objects to, or that was deleted is out of every set at once. When a model has learned
from it already, the page says so, and that model can't be put among the models any
more. It can't forget one answer: train a new one without it, and delete the old one,
also among the models. The copy of the
texts on the server is deleted as soon as a training is complete.

**Who sees what.** Administrators see numbers, not questions. Who made a set of which
workspace is in the [record of changes](changes-and-audit.md).

Look at the legal basis before you turn it on, and tell people: see [Before you use
what people wrote](../user/train-a-model.md#before-you-use-what-people-wrote).

| Part | What it does |
|---|---|
| `src/core/learning.py` | Which answers may be learned from, and their texts when a training starts |
| `src/core/training.py` | The sets, the orders, and the refusal of a model that learned something taken back |
| `src/core/model_rules.py` | Who may ask a model that learned from experts |
| `src/core/training_examples.py` | What looks private, and which questions are kept back |
| `src/core/tests/test_learning.py` | The way from the question to the training, and everything that must not get there |
