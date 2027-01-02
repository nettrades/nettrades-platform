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
| **Models** | Get a model. The one that suits your computer best comes first, and each says how well it runs here. On a computer of an organisation, models that its Coordinator has come from there |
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

### Tell a model how to answer

With **Instructions** above the chat you tell a model on this computer something that counts for the whole chat, such as “Answer in short sentences” or “You help me with letters to customers”.

1. Choose **New…**, give them a name, write what the model should know, and press **Save**.
2. In any other chat, choose them by their name. They count from your next question. **None** takes them away.

**Edit** changes or deletes them. A chat that has them already keeps what it had, and the menu then says *only in this chat*. They are saved on this computer, encrypted, and aren't used with your organisation's models.

## Chat with your organisation's models

Sign in to your organisation under **Settings, General**. Its models and agents are then in the **Model** menu of the chat, with 🏢 and 🤖 before their names, beside those on this computer (💻).

- **Without a graphics card** that models can use, a new chat begins with your organisation's model, which answers faster there. The line below the message box says so. When you choose a model on this computer (💻), new chats begin here from then on.
- **Your organisation keeps these chats,** not this computer. Go on with them here or in the browser, on any computer. The list beside the chat has them under **Organisation**; the field above it looks in everything that was said.
- **What you delete there** is gone in the browser too. Your organisation may keep it for a time; the Launcher says so before.
- **Going on with a chat at the other place:** choose another model and write on. When a chat that is only on this computer would go to your organisation, the Launcher asks first. The other way round, it goes on here, and a copy stays with your organisation.
- **Several workspaces?** Choose one beside the model. A chat stays in the workspace that it was begun in.
- **Formulas** in an answer are drawn as in a book. One that the model wrote wrongly is shown as it wrote it.

- **Files and pictures:** press 📎, drop them on the chat, or paste a picture. PDF, Word, Excel, PowerPoint, OpenDocument and text files work, up to 50 with one question. **With a model on this computer** the files stay here: their text is read on this computer and saved with the chat, encrypted. Very long files may be more than a model can hold; the chat then says so. Most of our models can look at pictures too: with the first one, the chat asks whether to download what the model needs for that, once. **With a model of your organisation** they go there with the question and are kept with it. A picture is made smaller first, and what a camera writes in it, such as the place, isn't sent. Whether a model can look at pictures depends on the model.

Answers from the documents of a workspace are only in the browser for now, as are your saved assistants.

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

## Ask your documents

A model on this computer can answer from your contracts, handbooks and notes, and shows you where it found the answer.

1. Choose a model that can use tools. For the others, the next step isn't there.
2. Above the chat, turn on **Use my documents**. The first time, choose the files.
3. Ask. Numbers such as [1] in the answer lead to the list under it. Press an entry to read what the document says there.

You can add PDF files, Word, Excel and PowerPoint (`.docx`, `.xlsx`, `.pptx`), OpenDocument (`.odt`, `.ods`, `.odp`), Markdown, text, CSV and JSON, up to 50 MB each. Hidden sheets, rows and slides are left out. A scan has to have text: if you can't mark a word in it, run text recognition (OCR) first. **Settings, Documents** shows what you added, and removes it.

- Nothing leaves this computer, and it works without the internet. The text is kept encrypted; your files stay where they are.
- When a file changes, add it again and remove the old one.
- A document is found by its words, also in another form. To ask in other words, or in another language than the document, turn on **Find by meaning too** in **Settings, Documents**. It downloads a small model once (310 MB), which then works on this computer.
- A model can be wrong. Check what matters in the passage itself.

In an organisation, this is possible only when your administrator allows it.

## Let a model calculate

A model is good with words and often wrong with numbers. It can write a small program for them instead, and answer with the result: "What is 3.4 % of 128,750 over seven years?"

1. Choose a model that can use tools. For the others, the next step isn't there.
2. Above the chat, turn on **Calculate with code**.
3. Ask. **Show the code** above the answer shows what was run.

The program runs in a closed place on this computer: it can't reach the internet, your files or other programs, and it is stopped after 30 seconds. There is nothing to install.

To work with a table, such as a CSV file, turn on **Look in my files** as well. The program then gets a copy of the file, and the original stays as it is.

A model can still write the wrong program. For a figure that matters, look at the code or calculate it a second way.

In an organisation, this is possible only when your administrator allows it.

## Let a model use other programs

Some programs offer tools that a model can use: to look into a calendar, ask a database, or add a line to a list. Such a program is called an **MCP server**. NETTRADES comes with none, and doesn't install any: the program, and what it needs, has to be on your computer already.

1. Open **Settings, Programs with tools**, and choose **Add a program…**.
2. Paste the command from its instructions, or the block that begins with `"mcpServers"`. Give a password or token there if it needs one; it is kept encrypted.
3. Choose **Allow it to run…**. A window shows which file would start, and with what. **A program runs as you, and can reach everything that you can**, so allow only one whose maker you trust.
4. Look at its tools, in the program's own words, and approve them.
5. In the chat, turn on **Use my programs**.

A model asks you before each use, and shows everything that it would send. In five minutes without an answer, nothing is done. For a tool that says it only reads, you can choose **Without asking**, and any tool can be turned off.

When the program or one of its tools changes, it isn't used until you approve it again. If the command names something on the internet, such as `npx some-package`, NETTRADES can't see when that changes. Choose an exact version, such as `some-package@1.2.3`.

In an organisation, you can add only the programs that your administrator allows.

## The memory of your computer

A model takes a lot of memory while it is loaded. It gives it back by itself:

- **When you don't use it:** an hour after your last question. Choose another time, or never, under **Settings, Models**.
- **When a game or another program needs the memory of the graphics card:** within about ten seconds. An answer that is being written has 15 seconds to end.

Your next question starts the model again, which can take up to a minute.

**To play a game or do other heavy work,** choose **Pause NETTRADES…** on **Home**: for an hour, until tomorrow, or until you continue. The model stops within some seconds. Other programs that use NETTRADES get no answers meanwhile, and a Coordinator sends no work. You can still ask in the chat; the model starts for that, and stops a minute after the answer. Downloads go on.

**When the graphics card gets too hot,** above 85 °C, the computer takes no new questions until the card is 10 °C cooler. Then it goes on by itself. An answer that is being written has about two minutes to end. Home says so while it lasts, and in an organisation another computer answers meanwhile. You can choose a lower limit, down to 60 °C, under **Settings, Models**. That makes the computer quieter, and answers pause more often. If it happens often, clean the fans and give the computer more air.

**While a model works, the computer stays awake.** It doesn't go to sleep by itself while an answer is written or a model is downloaded. The screen may still turn off. On battery the computer sleeps as you set it. To turn this off, use **Settings, Models**.

## Settings of a model

Every model works without them. To change something, open **Models**, then **Details** and **Settings** of a model on this computer:

- **Context length:** how much of a conversation and its documents the model sees at once. Shorter needs much less memory, so a large model may fit, or other programs have more room. Longer helps with long documents.
- **Graphics card:** choose *Don't use it* to keep its memory free, for example for a game. Answers are then much slower.
- **Temperature:** how freely the model writes. 0 is best for facts and code, 1 for ideas and stories.

The model starts again with them at your next question. They count for every program that uses this model on this computer. *Automatic* brings back what it was.

## Answer for your organisation

A computer that belongs to an organisation can answer questions of other people there, when your administrator turns that on for it. **You come first:** while you are at the computer it answers one question at a time, and none while you use the model or have paused it. It never takes the place of a model that you loaded.

When nobody is at the computer, because nobody is signed in, the screen is locked, or nobody touched keyboard or mouse for 15 minutes, a computer with a graphics card answers up to four people at the same time. A film or a video call that keeps the screen on counts as somebody. It is back to one as soon as you are back; answers that are being written go on to their end. On macOS it stays one at a time. Whether somebody is at a computer stays on that computer: NETTRADES doesn't send it, show it or write it down.

Choose another time than 15 minutes under **Settings, Models, Nobody is here after**. On Windows the Launcher has to be open for that; without it, only a locked screen counts.

To refuse, turn off **Settings, Models, Answer questions of my organisation**. The same line says what the computer does now and how many questions it answered. You don't see the questions.

**For administrators:** the switch for each computer is under *Nodes* in the web interface and under *Organisation* in the Launcher. Whoever manages a computer could read the questions that it answers, so choose computers that you trust with them. The model has to be one of [the Coordinator's](../developer/model-rules.md), and loaded. 

**A spare computer** can be ready with nobody at it: choose the **model that it keeps ready** beside its switch. It gets that model from the Coordinator, loads it, and does so again after a restart. When two computers keep the same model ready, one takes over when the other is switched off. Whoever sits down there still comes first: after they stopped a model, the computer waits ten minutes before it loads its own again.

**If a computer is switched off while it writes an answer,** another one with the same model writes the rest. You see a short pause. When no other computer has the model, the chat says so and keeps what was written; press **Try again**.

## Spelling

Wrong words in the chat box are underlined. Press the **right mouse button** on one to see corrections, or choose *Add to your words*. All of it happens on this computer; the dictionaries come with NETTRADES.

At first the language of your computer is checked, when there is a dictionary for it: English (UK, US, Australia, Canada), French or Dutch. Choose others, or none, under **Settings, Check spelling**. There you can also remove your own words. On a Mac, macOS checks spelling, in the languages of its own settings.

## Updates

New versions come by themselves, in the background, and are installed when you close NETTRADES. Your chats, models and settings stay.

A new **major** version, such as 2.0 after 1.9, can change how something works. NETTRADES tells you once, and gets it only when you press **Get version 2.0**. You find it on *Home* and in *Settings, Updates*.

If you leave the Launcher open for days, turn on **Settings, Updates, Restart by itself at night**, and choose the hours. It waits while you use the computer, and while an answer, a download or an installation is on its way.

## For a team

![The Library, with the setups to choose from](../screenshots/launcher-library.png)

The **Library** shows what a computer can be for, compares it with yours and shows the command before anything starts. After that you add and turn off modules there, update, check, back up and repair. **New password** is for the day when you forgot yours and nobody else can give you one. [More about modules](../developer/modules.md).

| Screen | What you do there |
|---|---|
| **Computers** | See which computers answer together, add one with a token, put several together into a cluster for a very large model, and see where the last answers came from |
| **Organisation** | Choose the mode and the models for everyone, invite people, make API keys, connect business systems, see how much is used, and choose when the Coordinator updates itself. A new major version waits there until you approve it |

To see the screens of your organisation from any computer, open **Settings, Your organisation**, type the address that you open in the browser, for example `https://ai.example.org`, and press **Sign in**. Your browser opens the sign-in page of your organisation; the Launcher never sees your password. You then have the panels that your role can use. You stay signed in for 14 days without use, and for 90 days at most. **Sign out** is in the same place.

On the Coordinator's own computer, a Launcher that runs from its source shows *Organisation* without a sign-in. The web interface of your Coordinator has the same panels under **Administration**.
