# Your organisation's own sign-in

People sign in to NETTRADES with the account that they already have at work: Microsoft Entra ID, Google Workspace, or another provider that speaks OpenID Connect (Okta, Keycloak and many others). They have one password less, and the rules of your organisation count here too, such as a second factor.

At first it lets nobody in by itself: you [invite each person](people-and-roles.md#inviting-somebody). You can also [let people join by themselves](#let-people-join-by-themselves).

You need to be an administrator here, and to be allowed to add an application at your provider. It takes about ten minutes.

## Before you begin

- **Keep a way in.** One owner has to have a password here and to have signed in with it. The first owner of the platform has one. So you get in when your provider is away.
- **The address of the sign-in** (`https://id.<your address>`) has to be one that your people's browsers reach. Your provider doesn't need to reach it.
- Google takes only addresses with a public domain name.

## Connect it

1. Open **👥 People** in the admin console, or **Organisation, People** in the Launcher. Go to **Your organisation's own sign-in** and press **Connect your sign-in**.
2. Choose where your people have their accounts. You see a **redirect URI**: press **Copy**.
3. At your provider, make an application with this address, as below.
4. Enter what you find there, and press **Check and save**. NETTRADES asks your provider whether it fits together.

### Microsoft Entra ID

1. In the Microsoft Entra admin center, open **App registrations** and press **New registration**.
2. For the supported account types, choose **Single tenant only**.
3. As redirect URI choose **Web**, and paste the address.
4. On the **Overview** page of the application you find the **Application (client) ID** and the **Directory (tenant) ID**.
5. Under **Certificates & secrets**, press **New client secret**. Copy its **Value**: Microsoft shows it only once.

### Google Workspace

1. In the Google Cloud console, open **Google Auth Platform**.
2. As audience choose **Internal**, so that only accounts of your organisation count.
3. Under **Clients**, make one of the type **Web application**, and paste the address as authorised redirect URI.
4. Copy the **Client ID** and the **Client secret**. Google shows the secret only once.

### Another provider

1. Make a client for a web application that has a secret (a "confidential" client, with the authorisation code flow).
2. Paste the address as redirect URI.
3. Copy the client ID and the secret, and look up the **issuer**: an address such as `https://id.example.org`.

## Try it, then turn it on

1. You see an address for trying. Open it in a private window, and sign in with your account at work.
2. The page then says that you have no access yet. That is right: the sign-in works, and this account hasn't been invited.
3. Back in the administration, press **Turn it on**. From now on the sign-in page has a button for it.

## Let people in

Invite them under **People**, and tick **They use my organisation's own sign-in**. You get a personal link for each person. The e-mail address that your provider sends opens nothing, because anybody could enter any address elsewhere.

**People who have a password here already** need no invitation:

1. They press the button of your organisation's sign-in, and sign in there.
2. They are told that somebody with their e-mail address exists. They press **Add to existing account**.
3. They enter the password that they have here, once. From then on they use the account that they have at work, and stay the same person with everything that is theirs.

## Let people join by themselves

You don't have to invite everybody. Under the sign-in, choose **Who can join**:

- **Only whom you invite:** so it is at first.
- **Whoever signs in with it, after an administrator has approved them:** people press the button of your organisation, sign in, and read that an administrator lets them in. You get a notification 🔔 when the first one waits. Tick the people under **They would like to join** and press **Let them join** or **Refuse**.
- **Whoever signs in with it, at once:** nobody has to approve. Look first who can sign in there: guests and outside staff often can. At Microsoft you can limit it to chosen people and groups: open the application under **Enterprise applications**, **Properties**, and set **Assignment required** to **Yes**.

Everybody who joins is a member. Give other roles under **People** afterwards. Requests are deleted after 30 days, and somebody whom you refused can ask again then.

This isn't possible with a sign-in where anybody can make an account, such as personal Google or Microsoft accounts.

## Good to know

- **A client secret at Microsoft ends after two years at most.** From that day on nobody can sign in with it. Make a new one in time, press **Change**, and enter it. Nothing else changes.
- **At Microsoft and Google you can register the application anew.** Press **Change**, and enter the new client ID and its secret. Everybody stays who they are. The organisation stays the same.
- **When your provider is away,** nobody can sign in newly. Who is signed in goes on working. The owner with a password gets in.
- **When somebody leaves** and their account at work is closed, they lose their access here within a day, and their own API keys pause after 7 days. An administrator can choose other times under **Settings**. To end it at once, close their account under **People**. For an owner who leaves, always do that.
- **The Launcher asks once a day** to sign in again. Usually that is one press, because the browser knows you.
- **Programs that run by themselves** should use the key of a service account, not of a person. See [API keys](api-keys.md).
- **To pause it,** press **Turn it off**.
- **Remove** also forgets who is who at your provider. People then need a password here: press **New password** next to them under **People**. When you connect a sign-in again, they join it as above.
- Your provider learns who signs in and when, and nothing of what they do in NETTRADES.

## When it doesn't work

| You see | What to do |
|---|---|
| No description of a sign-in was found | The issuer or the tenant ID has a mistake, or the Coordinator can't reach your provider. Your firewall has to let it out to there |
| The provider calls itself … | Enter the issuer exactly as it says, also the `/` at the end |
| Your provider says that the redirect URI doesn't fit | Paste the address again, without a space or a `/` at the end |
| Unexpected error when signing in | In most cases the client secret: enter the value, not its ID, and look whether it has ended |
| First an owner needs a password here | Invite a second owner without the tick, or sign in once as the first one |
