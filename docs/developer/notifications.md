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
| `security` | The person, administrators, auditors | Somebody may read other people's [conversations](conversation-rules.md); there is no good [recovery kit](backup-and-restore.md#recovery-kit) |
| `connection` | Administrators | [A business system](connector-architecture.md) stopped answering, or its credential ends soon |
| `connection` | One person | Their own credential for a business system ends soon, or nobody knows whether [a change they approved](connector-architecture.md#changes) was made |
| `update` | Administrators | A new major version waits for them, or [an update](coordinator-updates.md) didn't work |
| `conversation_rules` | Administrators and auditors | A change of [the rules for conversations](conversation-rules.md) deletes more from a day on |
| `fairness_failed` | Administrators | [A model treats people differently](fairness.md) |
| `join_asked` | Administrators | The first of those who wait asks to [join](identity.md#joining-without-an-invitation) |
| `invitation_accepted` | Administrators | Somebody signed in for the first time |
| `node_offline`, `node_online` | Administrators, operators | A computer went away, or is back |
| `alert`, `alert_over` | Administrators, operators | [The monitoring](monitoring.md#the-alerts) found something wrong, or it is over |
| `mode_changed`, `provider_failed`, `job_failed` | Administrators, operators | The operational mode, a provider's test, a background job |

## By e-mail

Off at first. An administrator enters the organisation's mail server on the screen ([how](../user/notifications-by-email.md)), and from then on notifications also go out by e-mail. The code is `src/core/mail.py`.

```mermaid
flowchart LR
    N["notify()"] -->|same transaction| J[(job mail.send<br/>due in 60 seconds)]
    J --> C[Coordinator<br/>who gets it?]
    C -->|title and link| G[Connector Gateway<br/>adapters/smtp.py]
    G -->|SMTP, always encrypted| M[Mail server]
```

- **Who gets one:** whoever sees the notification, wants its kind by e-mail, and hasn't read it on a page in the minute before. `KINDS` in `mail.py` names the kinds, who gets them, and which ones go out until a person chooses. The address is that of the person's invitation.
- **What is in it:** the title and a link. Never the text of the notification.
- **Never twice.** A row in `nettrades_mail_sent` is written before the mail leaves:

| The mail server | The row | Then |
|---|---|---|
| Took it | `sent` | Done |
| Will never take it, for example an unknown address | `refused` | Not tried again |
| Has certainly not taken it, or was away | Deleted | Tried again, up to 8 times, later each time |
| Got the text, and the connection broke | Stays `sending` | Not tried again. The person still sees it under the bell |

- **The password** goes one way, as [the credentials of business systems](connector-architecture.md#security-and-privacy) do: the Coordinator writes it to OpenBao, and only the gateway can read it. The gateway sends only from the address that the administrator entered.
- **100% Sovereign AI:** only a mail server on the organisation's own computers is used.
- Agents can't use the mail server. It is no business system, and its name can't be given to one.
- Every portion of up to 50 mails is one row in `nettrades_egress_audit`: when, which server and how many. Not to whom.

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

- A new kind needs an entry in `notifications.KINDS`, one in `mail.KINDS`, and a migration that widens the check on the table.
- `link` is a page of the Coordinator. In the admin console, `?tab=` opens a tab. `test_ui_bell.py` checks that every link leads somewhere.
- Titles and texts hold names and numbers, never a secret, a question to the AI or an answer.

## The API

| Route | |
|---|---|
| `GET /notifications?limit=30&unread_only=false` | The newest first, and how many are new |
| `GET /notifications/unread` | How many are new, up to 100, and in how many seconds to ask again |
| `POST /notifications/{id}/read`, `POST /notifications/read-all` | Mark one, or all, as read |
| `GET /notifications/mail`, `PUT /notifications/mail` | Which kinds also come by e-mail |

They need somebody who is signed in. The service key and application keys get 403.

## The bell

`static/bell.js` works on every page that has `<div class="bell" id="bell">`. The app passes its requests on (`app/bell.py`).

- While the page is in view, it asks how many are new every `notifications.check_seconds` (60). An administrator with very many people can make that longer.
- **A page that is left open keeps nobody signed in.** When nobody has used the page since it last asked, it says so (`idle=true`), and the web app doesn't renew the session for that request. The number then stands still until somebody uses the page again.
- Counting took 2 ms with 600,000 notifications, and one process answered 2,500 such questions a second.

Records are kept as long as `retention.notifications_days` says (90 days). See [Settings and retention](settings-and-retention.md).
