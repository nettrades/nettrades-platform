# The Launcher

The Launcher is the NETTRADES program on your computer. You chat in it, it brings the models, and it keeps itself up to date. If you look after a Coordinator, you do that here too.

![The Home screen: your AI is ready, the operational mode, this computer, its models and updates](../screenshots/launcher-home.png)

**Ctrl+K** finds every screen and setting: type a word, such as "backup" or "dark".

At first you see what you need on your own computer. **Show all screens**, at the bottom of the menu, adds *Computers* and *Organisation*.

## On your own computer

| Screen | What you do there |
|---|---|
| **Home** | See whether your AI is ready, what needs your attention, and choose the [operational mode](getting-started.md) |
| **Chat** | Ask. Your questions and the answers stay on this computer. **Chats** shows the ones from before: open one to go on, or delete it for good. *Think first*, for a model that can: better at hard questions, and slower |
| **Models** | Get a model. The one that suits your computer best comes first, and each says how well it runs here |
| **Connect apps** | Use your models from other programs: the address, a key and the name of the model |
| **Library** | Install NETTRADES for a team, add modules, and look after its services, backups and private network |
| **Downloads** | Everything that is on its way. You can pause it, close the window and go on working |
| **Settings** | Colours, spelling, updates, where models come from, privacy |

![The Models screen, with the model that suits this computer first](../screenshots/launcher-models.png)

## Your chats

They are saved on this computer only, encrypted, so that you can go on later.

- **Delete one** with ✕, **some** with *Choose some…*, or all of them. Deleted chats can't be brought back.
- **Delete them automatically:** choose a time under **Settings, Privacy**, such as 90 days after the last message. At first nothing is deleted by itself.
- **New chat without saving** is kept nowhere. It's gone when you open another one or close the Launcher.

**In an organisation,** its administrator can decide how long chats are kept, and whether you can delete them. The choice in Settings is then grey, and the rule stands beside it. It counts for chats that you begin after the computer joined; older ones stay yours. Before you delete a chat, the Launcher says whether the organisation keeps it for a time.

## Ask about your own files

A model can look things up in folders that you choose, and answer from them: "What did we plan to spend on training?"

1. Open **Chat** and choose a model. The switch is there for models that can do this, such as Qwen3.5.
2. Turn on **Look in my files**. The first time, choose one or more folders.
3. Ask. Above the answer you see what the model searched for and read.

It can list, read and search text files. It can't move, delete or send anything, and nothing leaves your computer. It doesn't read PDF or Word files yet. Files whose name begins with a dot, and links, are left out. Your whole home folder can't be chosen; choose a folder in it.

A small model can miss something or read it wrong. The answer says which file it used, so you can look yourself.

### Let it change files, too

This is off until you allow it for a folder: **Settings, Privacy**, then **May change files, asks first**. You can then ask, for example, "Change the training budget to 1,500 euro".

The model never changes a file by itself. Each time, the Launcher shows you the file and every line that would go or come. Choose **Allow this change** or **Don't allow**. Without an answer in five minutes, nothing is changed. Read the lines before you allow them, as you would with a change by a colleague: a model can be wrong, and there is no undo.

### Your folders, and what was done

Under **Settings, Privacy** you add or remove folders, and see what was looked at in the last 90 days. In an organisation, its administrator has to allow this first.

It isn't possible while NETTRADES runs as a service of the whole computer on Windows.

## The memory of your computer

A model takes a lot of memory while it is loaded. It gives it back by itself:

- **When you don't use it:** an hour after your last question. Choose another time, or never, under **Settings, Models**.
- **When a game or another program needs the memory of the graphics card:** within about ten seconds. An answer that is being written has 15 seconds to end.

Your next question starts the model again, which can take up to a minute.

**While a model works, the computer stays awake.** It doesn't go to sleep by itself while an answer is written or a model is downloaded. The screen may still turn off. On battery the computer sleeps as you set it. To turn this off, use **Settings, Models**.

## Spelling

Wrong words in the chat box are underlined. Press the **right mouse button** on one to see corrections, or choose *Add to your words*. All of it happens on this computer; the dictionaries come with NETTRADES.

At first the language of your computer is checked, when there is a dictionary for it: English (UK, US, Australia, Canada), French or Dutch. Choose others, or none, under **Settings, Check spelling**. There you can also remove your own words. On a Mac, macOS checks spelling, in the languages of its own settings.

## Updates

New versions come by themselves, in the background, and are installed when you close NETTRADES. Your chats, models and settings stay.

A new **major** version, such as 2.0 after 1.9, can change how something works. NETTRADES tells you once, and gets it only when you press **Get version 2.0**. You find it on *Home* and in *Settings, Updates*.

If you leave the Launcher open for days, turn on **Settings, Updates, Restart by itself at night**, and choose the hours. It waits while you use the computer, and while an answer, a download or an installation is on its way.

## For a team

![The Library, with the setups to choose from](../screenshots/launcher-library.png)

The **Library** shows what a computer can be for, compares it with yours and shows the command before anything starts. After that you add and turn off modules there, update, check, back up and repair. [More about modules](../developer/modules.md).

| Screen | What you do there |
|---|---|
| **Computers** | See which computers answer together, add one with a token, put several together into a cluster for a very large model, and see where the last answers came from |
| **Organisation** | Choose the mode and the models for everyone, invite people, make API keys, connect business systems, see how much is used, and choose when the Coordinator updates itself. A new major version waits there until you approve it |

To see the screens of your organisation from any computer, open **Settings, Your organisation**, type the address that you open in the browser, for example `https://ai.example.org`, and press **Sign in**. Your browser opens the sign-in page of your organisation; the Launcher never sees your password. You then have the panels that your role can use. You stay signed in for 14 days without use, and for 90 days at most. **Sign out** is in the same place.

On the Coordinator's own computer, a Launcher that runs from its source shows *Organisation* without a sign-in. The web interface of your Coordinator has the same panels under **Administration**.
