# People and roles

For the administrator of a Coordinator: who may use NETTRADES in your organisation, and what for. Nobody can sign up alone.

Open **👥 People** in the administration (`https://<your address>/admin`), or **Settings** in a Launcher that administers the Coordinator.

## Inviting somebody

1. Type their e-mail address, choose a role and press **Invite**.
2. You see where they sign in and their **first password**. Give it to them in person, or by a way you trust. It is shown only now, and NETTRADES keeps it nowhere.
3. When they sign in, they choose their own password. The first one stops working then.

**By e-mail:** when your organisation has [a mail server](notifications-by-email.md#set-up-the-mail-server), **Send the invitation by e-mail** is ticked. The person then gets a link and chooses their password themselves, so you have none to pass on.

- The link works once, and for three days at most. They choose a password and enter their name. **Send again** in the list makes a new one.
- If your mail server doesn't take the mail, you see a first password instead, and go on as above.
- The line isn't there without a mail server, or when **People who forgot their password can get a link by e-mail** is off in **Settings**: both use the same way.

The invitation lasts 7 days. Until it is used, it is in the list **Invited, not signed in yet**. There you can make a new first password, or withdraw the invitation. Without an invitation the account opens nothing.

If your organisation has [its own sign-in connected](own-sign-in.md) (Microsoft Entra ID, Google Workspace, a directory), tick **They use my organisation's own sign-in**. Instead of a password you then get a **personal link**:

- Give it to the person in the same careful way: whoever opens it first and signs in has the access. It is shown only now.
- They open it, press **Sign in** and use the account that they have at work. Its e-mail address may be another one than you typed.
- It works once, and for 7 days. **New link** in the list makes another one, and the one before stops working.

## Roles

A person has one or more.

| Role | What it is for |
|---|---|
| Member | Chats with the AI and asks experts |
| Reviewer | Like a member. For people who check the work of others; experts get it by themselves |
| Developer | Like a member. For people who build agents |
| Operator | Keeps the computers, clusters and background jobs running |
| Auditor | Sees the people, the settings and every change, and changes nothing |
| Administrator | Changes everything, except what concerns owners |
| Owner | Changes everything, and makes other owners |

Press **Roles** next to a person to change them. The new roles count for their next request; on the web within five minutes.

There is always an owner who can sign in, so the last one can't be removed. Make a second person owner, so that your organisation doesn't depend on one.

## Workspaces

A workspace is for a team or a project. Its files, conversations and API keys are for its members only. A small organisation needs just the one that is there: everybody who is invited is in it.

Below the people you can **add**, **rename** and **archive** workspaces, and choose who is in each:

- Press **People** next to a workspace, type a name and choose the person. Somebody can be in several workspaces, and then has a menu for them in the chat.
- **Let them manage it** makes a person the administrator of that workspace. They add and remove people there, on the page **👥 My workspaces** in the chat's sidebar, and can do nothing outside it.
- **Remove** takes a person out of a workspace. Their API keys for it are revoked. What they wrote there stays.
- **Archive** puts a workspace away: nobody gets into it, and its API keys stop. Tick **Archived** to find it and bring it back, with everybody who was in it.

## Groups for departments

A group is a department or another circle of people, and opens workspaces for everybody in it. Put somebody into *Accounts* once, and they are a member of every workspace that *Accounts* opens. When they change the department, one change takes the old workspaces and gives the new ones.

- **Rights add up.** Somebody in two groups can open what either of them opens. No group takes away what another one, or you directly, gave.
- **A group never makes an administrator,** neither of a workspace nor of the organisation. Roles are given to each person by name.
- **When a workspace closes for somebody,** their API keys for it are revoked. What they wrote there stays.

**Make one** under **Groups for departments**, below the people:

1. Type its name and press **Make a group**.
2. Press **Workspaces**, and choose what it opens.
3. Press **People**, and add everybody who belongs to it.

**Somebody changes department:** find them under **People** and press **Access**. Take them out of the old group, add the new one and press **Save the groups**. Both happen in the same moment.

**What can somebody open, and why?** Press **Access** beside their name. An auditor can look there too.

**Delete** removes a group. Its people lose what only this group opened. The workspaces stay.

## When somebody leaves

Press **Close account**. At once:

- they are signed out everywhere and can't sign in;
- their API keys are revoked for good.

Their files and conversations stay. Tick **Closed accounts** to see who was closed, by whom, when and why, and to open an account again. They then have the roles and workspaces from before, but need new API keys.

You can't close your own account. Another administrator does that.

## When somebody asks you to delete their data

In many countries people have this right, also after they left, and often an answer is due within a month.

1. Close their account, tick **Closed accounts** and press **Delete their data** beside their name.
2. Read what goes, what is kept for now and what stays, with the reasons. Nothing has been deleted yet. You can use the reasons in your answer.
3. Choose the day they asked, type their name and press **Delete their data**. This can't be undone.

| What | What happens |
|---|---|
| Their conversations and questions to experts | Deleted. What a rule makes you [keep for a time](../developer/conversation-rules.md), or a hold covers, is deleted later, as soon as nothing keeps it |
| Their account for signing in, roles, ratings and notifications | Deleted |
| Their name and e-mail address | Deleted last, because you have to know whose the conversations are that you still keep |
| Files in workspaces, and answers they gave as an expert | Stay: they belong to the workspace and to who asked. The name is gone |
| The records of changes, sign-ins and requests | Stay for [as long as you chose](../developer/settings-and-retention.md), without the name and without what was said |
| Backups | Keep the data until they are deleted themselves. If you restore one, the data are deleted again |

Press **What is kept** to see how far it is. Somebody whose data are all gone isn't in the list any more.

NETTRADES tells you what it keeps and why. Whether that is right in your country is a question for your lawyer. Ask them too before you tell anybody that a hold exists.

## When somebody forgot their password

With a [mail server](notifications-by-email.md#forgot-password-on-the-sign-in-page) they press **Forgot password?** on the sign-in page and do it themselves. Whoever has lost their second factor can't, and neither can anybody when there is no mail server.

Then press **New password** and give them the new first password, as with an invitation. They are signed out everywhere, and choose their own again. With your organisation's own sign-in, the password is changed there.

**You are the only owner, and nobody can press that for you?** Then run this on the computer where the Coordinator is installed:

```bash
./scripts/nettrades new-password
```

It asks first, and shows a new password once. You choose your own at the next sign-in. It needs no mail server and no second person. For somebody else, add their address. Is your phone with the codes lost too? Add `--second-factor`.

With the Launcher on that computer you need no terminal: open **Library**, and press **New password** beside the Coordinator. Without a mail server the sign-in page says both ways.

## What you are told

The bell 🔔 at the top of every page shows what is new for you: an expert has answered your question, or an API key of yours ends soon. Administrators and operators also hear when a computer goes offline or a background job fails, and administrators when somebody signs in for the first time. Press an entry to go to the page that it is about.

## Who changed what

Every invitation, role, closing, deletion and new password is under **📜 Changes**, with the name of who did it. The password itself is never recorded.
