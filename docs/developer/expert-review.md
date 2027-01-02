# Questions to the organisation's experts

A person can ask a colleague who knows the subject: to check an answer of the AI, or to answer the question instead (#238, stage A of the expert loop, [ADR-039](architecture.md#10a-the-expert-loop-adr-039)). The Coordinator does it all: nothing leaves the organisation. The code is `src/core/reviews.py`, on migration 0027.

For people there is a [guide](../user/ask-someone.md). In the web interface (`deploy/docker/nettrades-ui`) the form and its result are `static/ask-expert.js`, the page `/experts` is `static/experts.js`, and `app/experts.py` passes their requests on as the person. The administrator's panel is `launcher/experts-admin.js`, which the Launcher shows too. What experts answered can be found again: `src/core/knowledge.py`, on migration 0029. Whether an answer helped is `src/core/ratings.py`, on migration 0030.

## Setting it up

An administrator makes the subjects and says who answers for each:

```bash
curl -X POST "$COORDINATOR/api/review-fields" -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" -d '{"name": "Contracts", "about": "Not taxes"}'
curl -X PUT "$COORDINATOR/api/review-fields/$FIELD/reviewers/$PERSON" -H "Authorization: Bearer $TOKEN"
```

`GET /identity/people?q=ada` finds a person by the start of a word of their name, or of the address they were invited with (administrator, auditor). The person gets the role `reviewer` with it. Each reviewer sets with `PUT /reviews/me` how many questions they take at a time (`capacity`, 5 at first) and until when they are away (`away_until`).

`reviews.answer_minutes` under [Settings](settings-and-retention.md) is the time a reviewer has: 4 hours at first.

## The API

| Request | What it does |
|---|---|
| `GET /review-fields` | The subjects that people can ask about |
| `GET /review-fields/overview` | Also how many people answer and how many questions wait (administrator) |
| `POST`, `PUT`, `DELETE /review-fields…` | Make, change or close a subject (administrator). Open questions of a closed one are still answered. |
| `GET`, `PUT`, `DELETE /review-fields/{id}/reviewers…` | Who answers for a subject (administrator) |
| `POST /reviews` | Ask. With `ai_answer` and `model`, that answer is judged; without, the question goes to a person. |
| `GET /reviews?list=` | `asked` and `answered`: the newest first. `assigned` (what I have to do) and `waiting` (what I can take): the oldest first. `after=` for the next page |
| `POST /reviews/{id}/claim` | Take one that waits |
| `POST /reviews/{id}/answer` | `verdict` is `approve`, `correct` or `answer` |
| `POST /reviews/{id}/pass` | Somebody else should answer |
| `POST /reviews/{id}/withdraw` | No answer is needed any more |
| `PUT /reviews/{id}/training` | Consent to training, and objection to every further use |
| `PUT /reviews/{id}/sharing` | Whether colleagues may find it (who asked) |
| `DELETE /reviews/{id}` | Remove its texts for good |
| `PUT /ratings/answers/{request_id}`, `PUT /ratings/reviews/{id}` | Whether an answer of a model or of an expert helped: `helpful` is true, false or `null` to take it back |
| `GET /ratings/models?days=30` | How often the answers of each model helped, and why not (administrator) |
| `POST /knowledge/search` | Earlier answers to a similar question, for a signed-in person in one of their workspaces |

Only a signed-in person can ask and answer. A service with the service key and application keys can't.

## Who is asked

Of the reviewers of the subject who are not away and have room, the one with the most room for their size. Among equals, who was asked longest ago. Never who asked, and nobody twice for one question.

When the time is over, or the reviewer passes it on, the next one is asked. When everybody is full or away, it is tried again every 5 minutes, and any reviewer of the subject can take the question from the list meanwhile. The administrators are told once when nobody is left to ask, or when it has waited longer than the time a reviewer has. A new reviewer of the subject is asked at once.

The job `reviews.route` ([Background jobs](background-jobs.md)) does what is due, every 30 seconds, on any replica. A question has one holder: who answers too late is told that it is no longer theirs.

## Who sees what

| | Sees the question and the answer |
|---|---|
| Who asked | Always |
| The reviewer who is asked now | Until they answer, pass it on or run out of time |
| Who answered | Afterwards too |
| The other reviewers of the subject | Only while it waits for somebody |
| Administrators | How many wait for each subject, not what they say |

The table is about the question itself. Once it is answered, the members of its workspace can find the question, the answer and the expert's name (next section), if who asked agreed.

For everybody else it is "not found". The answer to `POST /reviews` has `seen_by`, for a screen to say who sees the question.

The change history has who asked, who was asked and what was decided, but never the texts. Notifications don't have them either.

## Finding an answer again

An answered question is found by the members of its workspace when all of this is true: who asked shares it (`share`), it has no personal data of a special category, and neither who asked nor who answered objects. It is added and removed in the same transaction as the change that decides it. `share` is off in the API unless the request says otherwise; the form in the web interface has it ticked.

The search needs no model. It compares the words of a question, and their stems in the language it seems to be in, with the earlier question and its answer; for Chinese, Japanese and Thai, pairs of characters. A passage must have 60% of the new question's words, and the new question half of the earlier one's. Of 20 questions asked again in other words it finds 18 (`test_knowledge.py`). Of 23 that share words but ask something else, 6 show a related question, so the chat shows the earlier question first and the answer when a person opens it. Search by meaning, with an embedding model, is #281.

The answer from before is shown next to the model's, never mixed into it. The browser doesn't keep it.

The search gives IDs only. The texts are read in `tenancy.workspace_scope()`, where Row-Level Security shows no other workspace.

## Ratings

**An answer of a model** is rated with the ID in its header `X-Request-Id`, by the person who got it. The record of that request says who asked and which model answered, so nobody can rate for somebody else. A rating is deleted with the record of its request.

**An answer of an expert** is rated by who asked, and by colleagues who may find it. The ratings in a subject add up to a reputation from 0 to 1. Everybody starts at 0.75, as if they had 8 ratings, so a single one changes little. A rating counts half after a year. When a question is given out, the room that a reviewer has is multiplied by it. `reviews.use_ratings` turns that off.

Who gave a rating is shown to nobody. Reviewers see their own numbers, from 5 ratings on. Administrators see those of experts only with `reviews.show_ratings`, which is off at first (ADR-039).

Few people rate, and rather those who are unhappy. So the numbers compare models with many ratings; they don't measure how good one is.

### Examples

Numbers say that something is wrong, not what. So whoever rates an answer can let administrators read it with its question. It is a tick of its own, off for every answer until the person sets it.

- `PUT /ratings/answers/{request_id}` takes `example: {conversation_id, number}`. The Coordinator checks that this message is the rated answer, in a conversation of the same person. A rating sent without `example` ends the permission.
- **There is no copy.** The rating only says where the answer is. The texts stay encrypted in the person's conversation and are read from there each time. So the permission ends when the person takes the tick or the rating away, deletes the conversation, or leaves the workspace, and with the record of the request.
- `GET /ratings/examples?days=90&workspace_id=&limit=100&before=` gives them to administrators, the newest first. It needs a recent sign-in. Each page is on record as `read_examples`, before anything is shown.
- A line has the question, the answer, the rating, the reason, the model and the workspace. It has no person; the IDs are hashed. `files` is how many files the question had, and `follows` says that something was said before it: neither is included, so such an example may make no sense alone.
- Answers in a conversation that only the browser keeps have no tick.
- `feedback.examples` turns it off for everybody.

A backup has the permissions as they were when it was made. After a restore, a tick that was taken away since then is there again.

**AI models** in the admin console saves the lines as a file for [`scripts/evals/feedback.py`](testing-strategy.md), which proposes test cases. A person accepts or refuses each one. `allows.training` is always false.

### How a session went

In the chat, people are asked now and then: **How is this session going? Bad, Fine, Good.** The question stands above the box for the next message, covers nothing, and nobody has to answer.

- It comes after the third answer in a conversation at the earliest, and at most once in 14 days for each person. `feedback.ask_days` changes that for everybody; 0 turns it off.
- **Don't ask me** turns it off for that person. The menu ⚙️ of the chat turns it on again.
- Kept are the word, the workspace, the models that answered, and the version of the platform, which contains its prompts and agents. Not kept is which conversation it was, or anything from it. It stays on the organisation's Coordinator, and is deleted with the records of the requests.

Under **AI models**, administrators see each model and version beside the version before it. For fewer than 5 people there are no numbers, so nobody can tell who said what. `GET /ratings/sessions` also gives them for one workspace.

A session rating is a signal where to look. No model is trained on it (ADR-039).

## Training

An administrator can let a model of your own [learn from these answers](good-answer-fine-tuning-loop.md). That is turned off at first. A question keeps what is needed to decide it: the consent of who asked (`null` until they say), an objection of theirs and one of who answered (each can take back only their own), the data class, and whether it has personal data of a special category. A data class that isn't known counts as `network`, the strictest.

Before people get such a model, experts compare it with the one in use, in the list **Which is better?** on this page. `GET /reviews/comparisons` gives the person's next pairs, and `POST /reviews/comparisons/{name}/{item_id}` takes `{"better": "a"}`, `b`, `both` or `neither`. Each expert gets only questions that they answered.

## Size

With 200,000 questions and 20,000 reviewers, of which 2,000 for the same subject, asking and finding the reviewer takes about 30 ms, and a page of a list 2 ms (`test_reviews.py`, on a desktop computer). Questions are given out one at a time, so that nobody gets more than they take. A person can have 50 questions without an answer.

A search takes about 80 ms among 300,000 answers, 100,000 of them in the same workspace.
