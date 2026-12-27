# Notifications

The Coordinator tells people what concerns them: an expert has answered, a computer is offline, an API key ends soon. They see it on the bell 🔔 at the top of every web page.

## Who is told

A notification is for exactly one of:

| For | Who sees it |
|---|---|
| `principal_id` | One person |
| `workspace_id` | Every member of the workspace |
| `roles` | Everybody who holds one of the roles. An owner sees what is for any role |

Each person marks it as read for themselves. A closed account sees nothing.

| Kind | Told to | When |
|---|---|---|
| `review_asked`, `review_answered` | The expert, who asked | [Questions to experts](expert-review.md) |
| `review_unanswered` | Administrators | Nobody is left who could answer |
| `key_ending` | The owner of the key; administrators for a machine's key | [Before a key ends](application-keys.md#before-a-key-ends) |
| `connection` | Administrators | [A business system](connector-architecture.md) stopped answering, or its credential ends soon |
| `update` | Administrators | A new major version waits for them, or [an update](coordinator-updates.md) didn't work |
| `conversation_rules` | Administrators and auditors | A change of [the rules for conversations](conversation-rules.md) deletes more from a day on |
| `fairness_failed` | Administrators | [A model treats people differently](fairness.md) |
| `invitation_accepted` | Administrators | Somebody signed in for the first time |
| `node_offline`, `node_online` | Administrators, operators | A computer went away, or is back |
| `mode_changed`, `provider_failed`, `job_failed` | Administrators, operators | The operational mode, a provider's test, a background job |

## Add one

```python
await notifications.notify(
    cur,  # the cursor of the change that it is about: both are saved, or neither
    kind="job_failed",
    severity="warning",
    title=f"The background job {name} failed",
    link="/admin?tab=jobs",
    roles=notifications.OPERATORS,
)
```

- A new kind needs an entry in `notifications.KINDS` and a migration that widens the check on the table.
- `link` is a page of the Coordinator. In the admin console, `?tab=` opens a tab. `test_ui_bell.py` checks that every link leads somewhere.
- Titles and texts hold names and numbers, never a secret, a question to the AI or an answer.

## The API

| Route | |
|---|---|
| `GET /notifications?limit=30&unread_only=false` | The newest first, and how many are new |
| `GET /notifications/unread` | How many are new, up to 100, and in how many seconds to ask again |
| `POST /notifications/{id}/read`, `POST /notifications/read-all` | Mark one, or all, as read |

They need somebody who is signed in. The service key and application keys get 403.

## The bell

`static/bell.js` works on every page that has `<div class="bell" id="bell">`. The app passes its requests on (`app/bell.py`).

- While the page is in view, it asks how many are new every `notifications.check_seconds` (60). An administrator with very many people can make that longer.
- **A page that is left open keeps nobody signed in.** When nobody has used the page since it last asked, it says so (`idle=true`), and the web app doesn't renew the session for that request. The number then stands still until somebody uses the page again.
- Counting took 2 ms with 600,000 notifications, and one process answered 2,500 such questions a second.

Records are kept as long as `retention.notifications_days` says (90 days). See [Settings and retention](settings-and-retention.md).
