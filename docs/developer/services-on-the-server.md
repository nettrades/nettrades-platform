# Services on the server

The Coordinator is made of about twenty programs, its services: the entrance,
the database, the AI Router, the engine that runs a model, and so on. An
administrator sees how each one is, and starts, stops or restarts one, on the
page **Services** of the admin console.

On the Coordinator's own computer, the Launcher shows the same services under
**Library** → **Services**, with their logs, and changes them at once.

## On the screen

- **What needs you is first:** a service that doesn't answer, fails again and
  again, or was stopped. Each one says what it is for, how long it has been running
  or stopped, and which version it is.
- **Restart** and **Stop** ask first. **Start** doesn't.
- **What can't be stopped:** the entrance, the web interface, the AI Router, the
  sign-in, the database, the short-term memory and the safe. Without them nobody
  could reach the page to start them again. They can be restarted. The page may be
  away for a moment then, and comes back by itself.
- **What runs once,** such as the changes of the database at an update, has no
  buttons.

The server comes for an order once a minute. Until then you can take it back. One
order at a time.

Operators and auditors see the page without the buttons. Who asked for what is in
the [record of changes](changes-and-audit.md).

| The page says | What to do |
|---|---|
| An installation or an update is running | Wait until it is done, and ask again |
| A backup is being made | The same. A backup reads the database, so nothing stops meanwhile |
| Docker couldn't do it | On the server: `journalctl -u nettrades-service-console` |
| It started, but didn't answer within two minutes | A large model can need longer. Otherwise read the service's log on the server: `./scripts/compose.sh logs --tail 100 <service>` |
| The server doesn't say anything any more | On the server: `systemctl status nettrades-service-console.timer` |

A service of a module that is turned off isn't in the list. On the server,
`./scripts/nettrades modules` turns modules on and off.

## How it works

Who can speak to Docker can do everything on the server. So neither the web
interface nor the Coordinator has a way to it.

`scripts/service-console.py` runs on the server once a minute
(`nettrades-service-console.timer`, or cron without systemd), tells the
Coordinator how the services are, and takes at most one order with it.

- It also runs the [checks of the installation](diagnosis.md) every six hours, or
  when somebody asked for them, and brings what they found. When an administrator
  ordered a [support file](diagnosis.md#a-file-for-somebody-who-helps), it makes and
  brings that.
- An order names one of three things to do and one service. The program looks up
  both again, and refuses what isn't possible at that moment. Nothing of an order
  becomes a command.
- **Start** uses what is on the server: it downloads nothing, builds nothing, and
  starts nothing else.
- After a start or a restart it waits until the service answers, for two minutes
  at most. Only then is the order done.
- When the Coordinator is away at the end, because it was the one that started
  again, the server keeps the result and brings it with its next visit. The order
  isn't done a second time.

To turn this off, run `sudo systemctl disable --now nettrades-service-console.timer`.
To see what the server reports, run `./scripts/service-console.py --show`.

## Routes

| Route | What it does | Role (signed in) |
|---|---|---|
| `GET /service-desk` | How each service is, what can be asked for it (`may`), and what the last order did | admin, operator or auditor |
| `POST /service-desk/orders` | An order for the server's next visit: `{"what": "restart", "service": "grafana"}`, or `start`, `stop`. `check` can name the check of the [diagnosis](diagnosis.md) that it is for; it is only kept in the record of changes, with how the order went. `202`; `409` with the reason when it can't be done now | admin |
| `DELETE /service-desk/orders` | Take back an order that the server hasn't come for | admin |
