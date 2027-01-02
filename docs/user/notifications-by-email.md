# Notifications by e-mail

You hear of what matters when you aren't signed in: an expert has answered you, a computer is offline, an API key ends soon.

It is off until an administrator sets up your organisation's own mail server.

## Choose what you get

1. Press the bell 🔔 at the top of any page.
2. Press **By e-mail…**. If it isn't there, your organisation has no mail server set up.
3. Tick what you want, and press **Save**.

A mail holds a title and a link. To read more, follow the link and sign in. You get no mail for something that you have read under the bell within a minute.

Mails go to the address that you were invited with.

## Set up the mail server

You need to be an administrator, and need an account on your mail server that may send mails.

1. Open **🔌 Connections** in the admin console, or **Organisation, Connections** in the Launcher.
2. Under **Notifications by e-mail**, press **Set up the mail server**.
3. Fill in the form:

    | Field | What to enter |
    |---|---|
    | Mail server | Its name, such as `mail.example.org` |
    | Port | 587 in most cases. Your provider says which |
    | User name, Password | The account that sends. Leave both empty if your server knows this computer without them |
    | Where it runs | On your own computers, or at a provider |
    | Mails come from | An address that this account may send from |

4. Press **Try it and switch on**. If something is wrong, it says what.
5. Press **Send me a test message**, and look whether it has come. Look in the spam folder too.

Does your mail server use a certificate from your own organisation? Paste the certificate of that authority under **More**.

## "Forgot password?" on the sign-in page

With a mail server, people who forgot their password help themselves:

1. They press **Forgot password?** on the sign-in page and enter their e-mail address.
2. They open the link in the mail. It works once, and for a few minutes only.
3. They choose a new password. Their other devices are signed out.

- Whoever has a second factor enters its code as well. Somebody who has lost it [asks an administrator](people-and-roles.md#when-somebody-forgot-their-password).
- Whoever signs in with the account of your organisation has no password in NETTRADES, and gets none this way. They change it where they have their account.
- The page says the same for every address, whether somebody has an account or not.

A line under your mail server says how this is. After a change it takes a minute or two. When you enter a mail server with a certificate of your own authority, or remove it, the sign-in page starts again once: nobody can sign in for about a minute, and whoever is signed in can go on working. To turn it off and keep the notifications, open **Settings**, **People who forgot their password can get a link by e-mail**.

## When it doesn't work

Under the mail server you see how far the connection came, from its name to the sign-in, and what to do.

| You see | What to do |
|---|---|
| The mail server refuses the user name or the password | Many providers need a password made only for programs. Look for "app password" there |
| The certificate of the mail server isn't trusted | Use the name that is in its certificate, or paste your authority's certificate under **More** |
| No encrypted connection to the mail server | Try another port |
| The mail server offers no encrypted connection | Switch on STARTTLS or TLS there. NETTRADES sends nothing without encryption |
| The mail server refuses the address of the sender | The account may not send from that address. Press **Change the sender** |
| "Forgot password?" couldn't be changed: the sign-in service didn't start with the certificate of your own authority | Check that it is the certificate of the authority, not the one of the mail server, and enter the mail server again. Notifications work meanwhile |
| The program on the server doesn't answer | On the server: `systemctl status nettrades-keycloak-mail-console.timer` |
| The mail server can't be reached | Check the name and the port, and whether a firewall is in between |

When the mail server is away, NETTRADES tries again for some time. Everything is also under the bell.

## Privacy

- The password is kept in the platform's vault. Nobody can read it again, not even an administrator.
- Mails hold nothing of a document or a conversation.
- In the mode **100% Sovereign AI**, only a mail server on your own computers is used.
