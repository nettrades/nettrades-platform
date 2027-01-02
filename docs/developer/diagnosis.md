# Diagnosis

An administrator sees what doesn't work, why, and what to do about it, without
a terminal and without the internet: on the page **🩺 Diagnosis** of the admin
console, and in the Launcher under **Organisation**.

## On the screen

- **What needs you is first,** each with what it means for people and what to do.
  What works and what isn't used here are folded away below it.
- **One cause, one line.** When the database is away, the page says that, and not
  every part that needs it.
- **Not known** is neither good nor bad: nobody could look. Each line says when it
  was looked at.
- **Check now** tests the connected systems and the installation on the server again.
  The server comes for it within a minute and needs some time for it. The rest is as of this moment
  each time the page opens.
- **A button beside a result** does what helps most often, without a way to another
  page: **Start** or **Restart** a service, **Test again** for a connected system,
  **Run now** for a background job. A restart asks first and says who notices it.
  Afterwards the page says how it went. When nobody knows that, it says so, and
  does nothing a second time by itself.
- **More detail** is for developers: how long each check took, the versions, and
  the technical answers. It ends by itself after an hour, and who switched it on is
  in the [record of changes](changes-and-audit.md). It changes no right and no
  protection.

| Who | What they can do |
|---|---|
| Owners and administrators | read, **Check now**, **More detail**, the buttons beside a result, [the support file](#a-file-for-somebody-who-helps) |
| Operators and auditors | read |
| Everybody else | nothing here. When a system doesn't answer a question, they read that, and that their administrator can find out why |

Is the Coordinator itself away, so that this page doesn't open? Then run
`./scripts/nettrades doctor` on the server ([Troubleshooting](troubleshooting.md)).

## The checks

The IDs never change. Other programs name a check by them.

| ID | What it looks at | Where that comes from |
|---|---|---|
| `coordinator.database` | The Coordinator's database answers within two seconds | asked at that moment |
| `coordinator.conversations` | So does the one of the conversations | asked at that moment |
| `models` | At least one engine can answer | the [AI Router](ai-router.md); this computer's own engine is asked at that moment |
| `server.programs` | The programs of the server come once a minute | their last visit |
| `server.services` | Every [service](services-on-the-server.md) runs | the server's last report |
| `server.installation` | The checks of `nettrades doctor`: databases and their rights, the safe for keys, ports, what is left of older versions. A service that is away has its line under Services only | the server runs them every six hours and after **Check now** |
| `server.backups` | There is a [backup](backup-and-restore.md) of the last 36 hours, and a timer for the next one | the server's last report |
| `server.updates` | The [updater](coordinator-updates.md) comes, and the last update worked | its last report |
| `coordinator.jobs` | The [background jobs](background-jobs.md) start in time and work | their last runs |
| `nodes` | How many [NODEs](node-agent.md) answer. One that is switched off isn't a fault | their signs of life |
| `connections` | The [connected systems](connector-architecture.md) answer, and where a connection ends | the job `connections.check`, once a day and with **Check now** |
| `mail` | The [mail server](notifications.md#by-e-mail) takes mails | the last mail |
| `mail.forgot_password` | People can get a link for a new password | the last hand-over to Keycloak |
| `monitoring.alerts` | The [monitoring](monitoring.md) has found something | the alerts that people were told of |

| Outcome | In the API |
|---|---|
| Works | `works` |
| Works, with a limit | `limited` |
| Doesn't work | `fails` |
| Not known | `not_known`. `because` names the check that is the cause, if there is one |
| Not used here | `not_used` |

## A file for somebody who helps

When somebody outside has to help, make one file with what they need (#893). An
administrator does it at the end of the page Diagnosis:

1. Press **Make the file**. The server comes for the order within a minute and needs
   some minutes. Tick the box first if the faults in the logs should be in it too.
2. Read it. The page shows all of it.
3. Press **Save it on this computer**, and give it to whom you want. Or press
   **Delete it**.

The Coordinator keeps the last file for 14 days. Under Settings, **Help from outside**
you can choose 1 to 365. Who had one made or deleted it is in the
[record of changes](changes-and-audit.md).

Does the page not open? Then make the same file on the server:

```bash
./scripts/nettrades support-file          # add --logs for the faults in the logs
```

It shows the whole file first and asks whether to save it. NETTRADES sends it
nowhere: you decide who gets it. It also works when the Coordinator or the database
doesn't start, and says what is missing.

| In it | Never in it |
|---|---|
| Versions, the system, memory, free space and the graphics card | Names and addresses of this server, its domain and its people |
| How each service is, since when, and how often it was restarted | Settings, and anything of `.env` |
| The checks of `nettrades doctor` that didn't pass | Words in them that aren't from our own script (an address, for example): they become `…` |
| The ID, the outcome and the time of each check above, and the last ten migrations | Titles of connections, texts of other systems, conversations, documents |
| With `--logs`: the faults of the last 24 hours, each with its level, the part of the program, the kind of the error, the status code, how often and when | The messages themselves. A log can repeat what a person wrote, and nothing can tell that from another sentence. Read them on the server with `./scripts/compose.sh logs <service>` |

- **Only what is on a list goes in,** so something new is left out until somebody
  adds it in `scripts/support-file.py` or `src/core/support_facts.py`. Known forms of
  credentials and addresses are then taken out of the whole file too. This can't be
  switched off.
- **Where it is:** from the page, in the Coordinator's database, for administrators
  only. From the command, in `~/.nettrades/support`, for the server's account only. It
  is deleted after 14 days; choose 1 to 365 with `--days`.
- **Its size** is 500 KB at most.
- **Look at it before you give it away.** It says how your server is made and which
  part doesn't work.

## How it works

`src/core/diagnosis.py` holds the list, and `launcher/diagnosis-admin.js` the page
for both the admin console and the Launcher.

- **Fixed checks, never a model.** The page is needed most when no model runs.
- **It only reads,** from where each thing is kept already. So opening the page asks
  no connected system and no NODE, and nothing leaves the installation.
- **Time:** three seconds for a check, eight for all of them. After that a check
  isn't known, and the page still opens.
- **The buttons are no operations of their own.** An item has `button`:
  `{"do": "restart", "name": "grafana"}`, and the page asks for it where the pages
  Services, Connections and Background jobs do, with the same rights. `do` is
  `start`, `restart`, `test` or `run`, and never something that stops or deletes.
  For a service there is only what the server offers. An order for a service says
  for which check it was, and the [record of changes](changes-and-audit.md) has that
  and how it went.
- **The installation on the server** is looked at there, because the Coordinator
  has no way to it. `scripts/verify-deployment.sh` is the one place for these
  checks. With `RESULTS_TO=<file>` it also writes each result as a line for a
  program; what it prints and its exit code stay the same.
  `scripts/service-console.py` runs it and brings what didn't pass with its
  [report](services-on-the-server.md). It takes five minutes at most, never runs
  during an installation or an update, and an order for a service goes first.
- **The support file** is made on the server too: `service-console.py` hears of the
  order, calls `scripts/support-file.py` and brings the text through
  `server_console.py support`. There is one at a time
  (`src/core/support_files.py`), and a new order takes the place of the old file.
- **Any number of replicas.** **Check now** puts one run into the queue of the
  background jobs, however often it is pressed.
- **Nothing that another system wrote** is on the page, and no password or key. The
  texts are ours.

| Call | Who |
|---|---|
| `GET /diagnosis` | administrators, operators, auditors, the service key |
| `POST /diagnosis/checks` | administrators, the service key |
| `PUT /diagnosis/details` with `{"on": true}` | administrators, the service key |
| `GET`, `DELETE /diagnosis/support-file` | administrators, the service key |
| `POST /diagnosis/support-file` with `{"logs": true}` | administrators, the service key. `409` while one is being made, or when the server doesn't come |

**A new check:** write its function in `diagnosis.py`, add it to `CHECKS` with what
it needs, and add a line to the table above. `test_diagnosis.py` compares the two.
Read what is stored. Something that has to be asked elsewhere belongs into a
background job.

**Measured** with 1,000 connected systems and 1,000 NODEs (`test_diagnosis.py`):
the page takes 19 ms in the middle and 30 ms at most, and its answer has 6.5 KB.
