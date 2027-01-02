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
| Compare the new model with the one in use | There: [below](#compared-before-people-get-it). For models that learned from a file of your own: [Testing strategy](testing-strategy.md) |
| Look whether a model repeats private texts that it learned | [#239](https://github.com/nettrades/nettrades-platform/issues/239) |
| Tell the administrators that there is enough to learn from, or train and compare by itself | There: [below](#by-itself) |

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
- It was answered at least 7 days ago. So both have time to think again, as the
  [European data protection board](https://www.edpb.europa.eu/system/files/2024-12/edpb_opinion_202428_ai-models_en.pdf)
  recommends (paragraph 102). The number of days is a setting.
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

## Compared before people get it

A model that learned from experts can't be put among the models, nor made for a data
centre, before it was compared with the one in use. **Compare it with the model in use**
on the page **Train a model** does that:

1. The server asks the new model the questions that were kept back: on the processor,
   so the model that answers people goes on.
2. The Coordinator asks the model in use the same questions, in the background.
3. Each expert sees the questions that they answered themselves, with their own answer
   and the two new ones, under **Questions to experts → Which is better?** They choose
   **A is better**, **B is better**, **Both are good** or **Both are wrong**. Which
   model wrote which isn't said, and the order changes by chance.

The new model is better when all of this is true:

- At least 20 questions are judged. So a set needs about 100 answers, of which a fifth
  is kept back. A comparison asks 60 at most.
- More of its answers are better than worse, and chance alone would do that less than
  once in 20 times. While some questions are still open it has to be clearer, once in
  200 times: who looks after every answer would see chance win too often.
- It hasn't lost what it knew. Both models get ten easy questions about other things,
  and the new one may fail one more of them than the one in use.

If it isn't better, the page says so and the model in use stays. There is no second
comparison of the same model, only when the first one failed on the way: who repeats it
until it ends well learns nothing. Train a new one, with more answers.

Nobody reads a question for this who hasn't read it before. The administrator sees
numbers only. The two new answers are deleted as soon as the expert has judged them.

## By itself

The Coordinator looks every five minutes whether the experts of a workspace have
written enough new answers: 100 since a model last learned from them, or the number in
**Tell administrators when the experts of a workspace have written so many new
answers** in the settings. Then the administrators get a notification.

If **the server trains the next model and has it compared by itself** is turned on, the
platform goes round the circle as far as it can without a person:

1. It makes a set of the answers and starts a training, with the model and the settings
   that an administrator used for this workspace the last time. It never does the first
   training of a workspace: only a person can say that its people may know these
   answers.
2. It works only outside the [working hours](settings-and-retention.md#working-hours), and not at all while
   none are set. 20 minutes before they begin it stops, so that the model that answers
   people is back. In the next free time of two hours or more it goes on from its last
   checkpoint, for 14 days at most.
3. The new model is asked what was kept back, and the experts get the pairs of answers.

There it ends. Experts say whether the new model is better, and an administrator puts
it among the models. Who stops such a training is right: it isn't begun again until
there are enough new answers once more. Everything that was done by itself is in the
[record of changes](changes-and-audit.md), as done by `system`.

## The record of a model

**Record** beside a training on the page **Train a model** shows one page to copy and
keep: what the model was made from and its licence, the examples by number, what was
kept out, how it compares with the one before, who did what and when, how much
computing it took, and six questions that only the organisation can answer, such as
the purpose and the legal basis. It is put together from what was recorded while it
happened, also after the training was deleted, and has no texts of people. Auditors
and operators can read it too.

Why there is one:

- The [European data protection board](https://www.edpb.europa.eu/system/files/2024-12/edpb_opinion_202428_ai-models_en.pdf)
  says what the records of a model should hold (paragraph 58), and recommends such
  pages (103).
- Under the AI Act of the European Union, who changes a general-purpose model becomes
  its provider only if the change takes more than a third of the computing of the
  original training ([the Commission's answers](https://digital-strategy.ec.europa.eu/en/faqs/guidelines-obligations-gpai-providers)).
  A training here takes far less. The record has the number to show it.

This isn't legal advice. What an AI system is used for can bring other duties.

**Who sees what.** Administrators see numbers, not questions. Who made a set of which
workspace is in the [record of changes](changes-and-audit.md).

Look at the legal basis before you turn it on, and tell people: see [Before you use
what people wrote](../user/train-a-model.md#before-you-use-what-people-wrote).

| Part | What it does |
|---|---|
| `src/core/learning.py` | Which answers may be learned from, and their texts when a training starts |
| `src/core/training.py` | The sets, the orders, and the refusal of a model that learned something taken back |
| `src/core/model_rules.py` | Who may ask a model that learned from experts |
| `src/core/comparison.py` | The comparison, and the rule for "better" |
| `deploy/training/ask.py` | Asks the new model |
| `src/core/learning_rounds.py` | The next step when it is time: tell, train, stop before people come, go on, compare |
| `src/core/model_record.py` | The record of a model |
| `src/core/private_text.py` | What looks private in a text, by its form |
| `src/core/training_examples.py` | The file of examples, and which questions are kept back |
| `src/core/tests/test_learning.py` | The way from the question to the training, and everything that must not get there |
| `src/core/tests/test_comparison.py` | The whole circle, from the question to the new model that people can ask; and how often chance wins |
| `src/core/tests/test_learning_rounds.py` | A round by itself over two nights, and everything that stops it |
