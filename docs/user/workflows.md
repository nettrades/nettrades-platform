# Workflows: work that the AI does in steps

A workflow does several things one after the other: look something up, decide, write a letter for each entry of a list, sum it up. You build it once, in a picture, and run it as often as you need it. You need no code.

![A workflow as a picture: open leads are looked up, and for each of them a letter is written](../screenshots/workflow-editor.png)

You find it in the web chat under **🔀 Workflows** in the menu on the left. Administrators also have it as a tab in the admin console, and in the Launcher under **Organisation**.

## Build one

1. Press **New workflow**, or begin with one of the examples under **Ready to begin with**.
2. Press a **+** in the picture and choose what happens there:

    | Step | What it does |
    |---|---|
    | **Ask a model** | Reads, writes, sums up or decides, as you tell it |
    | **Look in documents** | Finds the passages of the [workspace's documents](documents.md) that fit |
    | **Ask a system** | Gets entries from a [business system](business-systems.md) that an administrator has connected |
    | **If** | Goes one way or the other |
    | **For each** | Does its steps for every entry of a list |

3. Say on the right what the step should do. **Put in a value** offers what the steps before it found.
4. Press the green circle at the beginning to ask for something first, such as a name or a question.
5. Give it a name, press **Try it**, and watch the steps at work. Choose a step to see what it gave.
6. Press **Publish** when it is right.

The lines draw themselves. What isn't complete yet is marked in red on its step, with the reason.

**With the mouse:** drag a step to another **+** to move it. Drag the background to look around. Ctrl and the wheel make the picture larger or smaller.

**With the keyboard:** the arrows go from step to step, and Alt with an arrow moves a step. **+** adds one, Delete removes it. Ctrl+Z takes a change back, Ctrl+C and Ctrl+V copy a step, and Ctrl+S saves.

## Save, try and publish

- **Save** keeps a new version, which only you can run.
- **Publish** makes it the version that runs for everybody. What has begun before goes on as it was.
- **Earlier versions** are all there. Publish an earlier one to go back to it.

## Share it

Tick **Everybody in the workspace may run it**. Your colleagues can look at it and run it, and only you can change it. Write no passwords in it: whoever can run it can read it.

## What a run may do

- **It has the rights of the person who runs it.** A colleague who runs your workflow gets only what they may see themselves.
- **Only that person sees the run** and what came out.
- **It changes nothing.** It reads and writes texts; it can't send, change or delete anything in another system.
- **It goes on without you.** You can close the page, and find the run later under **Your last runs**. Runs are deleted 30 days after their end, unless your administrator chose otherwise.

Read what a model wrote before you use it: models make mistakes.

## If something doesn't work

| What you see | What to do |
|---|---|
| A step is marked in red | Choose it. The reason is above its settings |
| "You are in no workspace yet" | Ask an administrator to add you to one |
| "Waits: an administrator has stopped the agents" | It goes on by itself when they may work again |
| A run failed | It says at which step and why. Nothing that was done is lost: look at each step, change the workflow, and run it again |
| The Launcher says that this belongs to a person | Sign in to your organisation there first: **Settings**, **General** |

How it works inside: [Workflows for developers](../developer/workflows.md).
