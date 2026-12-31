# API keys: use the AI from your own programs

With an API key, a program on your computer uses the AI of your organisation: a code editor, a script, or any tool that works with the API of OpenAI or of Anthropic (Claude). What you send stays on your organisation's own computers, and there is no bill per request from an AI company.

## Make a key

1. Open the chat and press **🔑 My API keys** in the sidebar.
2. Press **New key** and give it a name that says where you use it, for example "Editor on my laptop".
3. Leave **Use the AI models** ticked. Tick **Run agents** only for a program that starts agents, and **Connect an AI program (MCP)** only for [a program that speaks MCP](connect-ai-programs.md).
4. Choose how long the key lasts, and press **Make the key**.
5. Copy the key and the address into your program.

In the **Launcher** it is the same under **Connect apps**, **Models of your organisation**, once you are signed in to your organisation.

The key is shown only once. If you lose it, revoke it and make a new one.

Make one key for each program. You can then revoke one and the others go on working.

## Put it into a program

| The program asks for | Give it |
|---|---|
| API key | The key, which begins with `ntk_c_` |
| Base URL, API base or endpoint | The address below the key. There are two: programs made for ChatGPT need the one for the OpenAI format, such as `https://ai.example.org/api/v1`. Programs made for Claude need the one for the Anthropic format, which has no `/v1` at its end |
| Model | A model from the list that the program offers, or the name that your administrator tells you. A name such as `gpt-…` or `claude-…` isn't one of your organisation's models: the answer then says which names there are |

Developers find examples and every detail in the [inference API](../developer/inference-api.md).

## Before a key ends

The bell 🔔 tells you 14 days before, and the page shows in yellow which keys end soon. Make a new key, put it into the program, and revoke the old one.

## If somebody else may have seen a key

Press **Revoke** next to it at once, and make a new one. Revoking counts from the next request and can't be undone.

## For administrators

Under **🔑 API keys** in the admin console you see every key: whose it is, what it may do, when it was last used and how often. You never see the key itself.

- **Find a key** by its name, its owner or its last four characters, for example when one turns up in a place where it shouldn't be. Then **Revoke** it.
- **Accounts for machines** are for programs that belong to nobody in particular, such as a server that writes a report every night. Add an account, then press **New key** next to it. The account can't sign in and can use nothing but its keys. Administrators are told before such a key ends.
- **Limits**: a key can be held to a number of requests a minute and a day.
- **A website for your customers**: give its key a limit for each visitor as well, so that one of them can't use up what is there for all. Your web developer finds [how the website names its visitors](../developer/application-keys.md#a-website-with-visitors-of-its-own).
- Under **Settings** you choose how long a new key can last (a year unless you change it) and whether people can make keys for themselves.

Keys stop by themselves when their owner's account is closed, or when the owner leaves the workspace that the key is for. Every key that is made or revoked is under **Changes**.
