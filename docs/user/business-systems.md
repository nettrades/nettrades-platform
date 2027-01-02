# Connect your ERP, your CRM or a database

The AI can look things up in the business system that your organisation already has, such as leads, contacts, open positions and projects. Today that is **Odoo 18, 19 or 20**. It can also answer from chosen views of a [**PostgreSQL database**](#a-database-with-your-figures).

You don't need one. Everything else in NETTRADES works without it.

**At first it only reads.** You can also let it propose changes, such as a new lead. Then a person sees each change and says yes or no before anything happens.

## Before you start

In Odoo, make a user only for the AI:

1. Add a user, for example "NETTRADES". Give it the right to **read** only what the AI should see. What this user can't see, the AI can't see. If the AI should also propose [changes](#let-the-ai-propose-changes), give it the right to write there, and nowhere else.
2. Sign in to Odoo as that user. Open **My Profile**, **Account Security**, and make an **API key**. Odoo lets a key last three months at most, so note the day it ends.

## Connect it

You need to be an administrator.

1. Open **🔌 Connections** in the admin console, or **Organisation, Connections** in the Launcher.
2. Press **Connect a system**.
3. Give it a name, the address (it begins with `https://`) and the API key. Say where it runs, and when the key ends.
    - Odoo 18 and older also needs the database and the user name. They are under **More**.
    - Does your Odoo use a certificate from your own organisation? Paste the certificate of that authority under **More**.
4. Press **Connect**. NETTRADES tries it first. If something is wrong, it says what.
5. Tick what the AI may ask, choose for which workspaces, and press **Save**.

Until you have ticked something, the AI can ask nothing.

## A database with your figures

Many organisations keep their figures in a PostgreSQL database. You open chosen **views** of it, and people ask in their own words: "Which three shops sold most in March?"

**Before you start,** ask the administrator of the database for:

- An **account that can only read**, and only the views that the AI may see. NETTRADES refuses an account that could change anything, and says which right to take away. The [commands for it](../developer/connector-architecture.md#postgresql-views) are in the developer pages.
- An **encrypted connection** with a certificate. If the certificate comes from your own organisation, you need the one of its authority too.

Then:

1. Press **Connect a system** and choose **PostgreSQL database**.
2. Give the address (`postgresql://db.example.org`), the database, the user name and the password. Press **Connect**.
3. Under **The views that the AI may ask**, find a view and tick it. Then tick the columns that may be used. No column is open until you tick it.
4. Say in a few words **what it holds**. The AI reads this to choose the right view.
5. Choose for which workspaces, and press **Save**.

The AI never writes a command for the database. It names a view, columns and filters, and NETTRADES checks each of them. Anything that you didn't open is refused, and the refusal is recorded. An answer has up to 100 rows, and a question ends after 10 seconds.

People ask with the model on their own computer, [as described below](#with-the-model-on-your-own-computer). You can close a view at any time, also while the database is away.

## Let everybody see only their own

At first, everybody in the chosen workspaces gets the same: what the user of your key may see. To give each person only what they may see in Odoo themselves:

1. Press **Change** on the connection, and choose **With whose rights: Those of each person**.
2. Tell people to connect themselves. They open **🔑 My API keys**, or **Connect apps** in the Launcher, press **Connect** beside the system and paste an API key of their own. In Odoo it's under **My Profile**, **Account Security**.

Until they have done that, the AI finds nothing for them there, and says so. An API key of NETTRADES that a program uses can't ask such a system.

## Let the AI propose changes

A model in the Launcher can propose to add a lead, change a lead, or add a task to a project. It can't delete anything.

**For the administrator:**

1. Press **Change** on the connection. Under **What the AI may change**, tick what is allowed, and press **Save**.
2. Choose **With whose rights: Those of each person**, as above. With one key for everybody, people could change through the AI what they may not change in Odoo.
3. In the Launcher or the admin console, open **Settings** and turn on **Connected systems** for people's computers.

**For everybody:**

1. Ask in the Launcher, for example "Set the deadline of the lead Office Design to 31 March."
2. A question opens. It shows the system, the record, and each field before and after. Read it.
3. Press **Allow this change** or **Don't allow**. After 15 minutes without an answer, nothing happens.

| You are told | What to do |
|---|---|
| Somebody has changed it meanwhile | Nothing was done. Ask again |
| No answer came back | It may have been made or not. Look in Odoo before you try again |

**To look at them later,** open **🔑 My API keys** in the browser, or **Connect apps** in the Launcher. **Changes proposed to you** lists each one, what became of it, and its values. Only you can see it. The list is there once something has been proposed to you.

## Ask

Open the chat in the browser and choose **🤖 Agents** at the top. For example:

| You ask | You get |
|---|---|
| Which leads should I call first? | The five most promising open leads, why, and the next step for each |
| Who fits best for the position Consultant? | A comparison of the applicants, and what to ask them. A person has to decide |
| Who do we need for the project Office Design? | The skills to look for, questions for a first talk, and a text to publish |

Every answer is a proposal. If you don't name the position or the project, the answer lists them.

### With the model on your own computer

A model in the Launcher can look things up in these systems too, once an administrator has allowed it: **Settings**, **Connected systems**.

1. Sign in to your organisation in the Launcher: **Settings, General**.
2. Open **Chat** and choose a model on this computer that can use tools.
3. Above the chat, turn on **Ask my organisation's systems**. The switch is there when a system is connected for you.
4. Ask. Above the answer you see which system was asked.

What the model looks up goes to your organisation, and the answer stays in the chat on your computer. When your organisation can't be reached, the page says so.

## What you see

| You see | It means |
|---|---|
| On | The AI can ask it |
| Switched off | It stays connected, and nothing is asked |
| Nothing may be asked yet | Press **Change** and tick something |
| Doesn't answer | The reason is below it: how far the connection came, from the name of the system to the rights of the account, and what to do. Press **Test** to try again |
| Nothing may be asked yet, for a database | Press **Change** and open a view |
| Its key ends in … days | Make a new key in that system, then press **New key** |

Administrators get a notification 🔔 when a system stops answering, and 14 days and 3 days before a key ends.

If something can't be ticked, the reason is under it. Usually the app isn't installed in Odoo, or the user may not read it.

## Privacy

- The key is kept in the platform's vault. Nobody can read it again, not even an administrator.
- In the mode **100% Sovereign AI**, only systems on your own computers are asked.
- Applicants come without their names, so that the AI can't be led by them.
- NETTRADES records who asked which system and when, but not what was asked or answered.
- For a change, it also records which record and which fields, and who said yes. Only that person can see the values, for a year unless your administrator chose another time.

## Remove it

Press **Remove**. NETTRADES forgets the key at once. Then delete the key in Odoo too.
