# Connect your ERP or CRM

The AI can look things up in the business system that your organisation already has, such as leads, contacts, open positions and projects. Today that is **Odoo 18, 19 or 20**.

You don't need one. Everything else in NETTRADES works without it.

**It only reads.** The AI changes nothing in your system.

## Before you start

In Odoo, make a user only for the AI:

1. Add a user, for example "NETTRADES". Give it the right to **read** only what the AI should see. What this user can't see, the AI can't see.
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

## Let everybody see only their own

At first, everybody in the chosen workspaces gets the same: what the user of your key may see. To give each person only what they may see in Odoo themselves:

1. Press **Change** on the connection, and choose **With whose rights: Those of each person**.
2. Tell people to connect themselves. They open **🔑 My API keys**, or **Connect apps** in the Launcher, press **Connect** beside the system and paste an API key of their own. In Odoo it's under **My Profile**, **Account Security**.

Until they have done that, the AI finds nothing for them there, and says so. An API key of NETTRADES that a program uses can't ask such a system.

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
| Doesn't answer | The reason is next to it. Press **Test** to try again |
| Its key ends in … days | Make a new key in that system, then press **New key** |

Administrators get a notification 🔔 when a system stops answering, and 14 days and 3 days before a key ends.

If something can't be ticked, the reason is under it. Usually the app isn't installed in Odoo, or the user may not read it.

## Privacy

- The key is kept in the platform's vault. Nobody can read it again, not even an administrator.
- In the mode **100% Sovereign AI**, only systems on your own computers are asked.
- Applicants come without their names, so that the AI can't be led by them.
- NETTRADES records who asked which system and when, but not what was asked or answered.

## Remove it

Press **Remove**. NETTRADES forgets the key at once. Then delete the key in Odoo too.
