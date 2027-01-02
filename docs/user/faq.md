# User FAQ – Frequently Asked Questions

This page answers common questions from end-users (companies, freelancers, job-seekers, and experts).

---

## General

### What is NETTRADES.AI?

NETTRADES.AI is an autonomous enterprise platform that connects companies, freelancers, job-seekers, researchers, partners, and customers. It uses AI to match talent to opportunities, manages a distributed GPU marketplace, and provides expert help through "Ask Someone".

### Is my data safe?

Yes. Your data is stored securely. For companies running the platform on their own infrastructure, data never leaves their control. For public users, we use industry-standard encryption and access controls. Read our [Privacy Policy](../governance/privacy.md) for more details.

### How do I create an account?

Click **Sign Up** on the homepage, choose your role (Company, Freelancer, Job Seeker, Researcher, or Expert), fill in your details, and verify your email. You can also sign up using your LinkedIn or GitHub account.

---

## Chat in the Launcher

### How do I copy an answer?

**Copy** under an answer copies all of it. Pasted into a document or an e-mail, it keeps its headings, lists and tables. Each piece of code in an answer has its own **Copy**, and you can also select any part of the text.

### Can I change a question, or get another answer?

Yes. **Edit** under one of your messages puts it back in the message box; what came after it is replaced when you send. **Try again** under the last answer asks for another one. To compare two models, choose the other one first.

**Enter** sends your message, and **Shift+Enter** starts a new line. You can already write the next message while an answer is being written.

### Where do my messages go?

The line under the message box says it. With a model on this computer (💻 in the list), your messages stay on this computer. A Launcher that has the key of a Coordinator also offers your organisation's models (🏢) and its agents (🤖). Messages to them go to the Coordinator, and each answer says which model wrote it and whether it ran on your organisation's own computers. The Launcher never changes from a model on this computer to one of the organisation by itself.

### Can I trust the links in an answer?

A model can invent an address or get one wrong. A link shows the site it goes to, and opens in your browser. Look at the site before you open it. Pictures in an answer are never loaded by themselves: you see their description and address.

---

## Jobs & Matching

### How does AI job matching work?

Our LangGraph agents analyse job descriptions and candidate profiles (CVs, skills, experience) to compute a match score. The algorithm considers skills, experience, location, availability, and reputation. You can see the reasoning behind each match.

### Can I post a job for free?

Yes, posting jobs is free for registered companies. You only pay when you hire through our platform (success fee applies for external hires via the global network).

### How do I apply for a job?

Browse jobs, click **Apply Now**, review the AI-generated cover letter, edit if needed, and submit. Your application is sent instantly.

### What happens after I apply?

The employer receives your application. They may shortlist you, invite you for an interview, or reject your application. You'll receive notifications on your dashboard.

### How do I find freelancers?

Post a project with a description, required skills, and budget. The AI will recommend suitable freelancers. You can also browse the freelancer directory.

---

## Ask Someone (Expert Help)

### What is "Ask Someone"?

You ask a colleague who knows the subject, to check an answer of the AI or to answer instead. Paid experts from outside your organisation come later, through the nettrades.ai HUB.

### How do I become an expert?

Your administrator chooses who answers for which subject.

### Are my questions private?

Only the experts for the subject can see your question, one at a time unless none has room. Administrators can't read it. It is used to train your organisation's AI only if you agree, and you can delete it. See [Ask Someone](ask-someone.md#who-sees-your-question).

---

## GPU Marketplace

### How do I share my GPU?

Download the GPU agent installer from the GPU Manager, run it on your GPU machine, and follow the instructions. The agent auto-detects your GPU, registers with the network, and you can start sharing. You earn tokens for every inference request processed on your GPU.

### Can I use my GPU while sharing?

Yes. The agent runs in the background. You can continue using your GPU for your own work; the sharing only uses idle capacity.

### How do I rent GPU capacity?

Go to the GPU Marketplace, choose your requirements (GPU type, memory, duration), and pay with tokens or credit card. Your job runs on the distributed network.

### What are tokens?

Tokens are the platform's currency. You earn tokens by sharing GPUs or contributing "Good Answers". You spend tokens to access AI features, rent GPUs, or post jobs to the global network.

### How do I earn tokens?

- Share idle GPUs
- Receive "Good Answer" votes on your contributions
- Refer new users
- Complete expert sessions (as an expert)

### How do I check my token balance?

Go to your dashboard → **Token Balance**. You'll see your current balance and transaction history.

---

## Account & Profile

### How do I update my profile?

Log in, go to **My Account** → **Profile**. You can edit your details, upload a CV, add skills, and link your LinkedIn/GitHub.

### How do I change my password?

Go to **My Account** → **Security** → **Change Password**.

### I forgot my password. What do I do?

Press **Forgot password?** on the sign-in page, enter your e-mail address, and open the link in the mail. If you have a second factor, you enter its code too. If the sign-in page doesn't have it, ask an administrator of your organisation for a new password.

Are you the only owner of a Coordinator without a mail server, for example at home? Then press **New password** in the **Library** of the Launcher on its computer, or run `./scripts/nettrades new-password` there ([how](people-and-roles.md#when-somebody-forgot-their-password)). On a computer that only has a NODE there is no password.

### How do I delete my account?

Contact support at [support@nettrades.ai](mailto:support@nettrades.ai) to request account deletion.

---

## Ratings

### What do 👍 and 👎 do?

They say whether an answer helped you. Ratings of the AI show your administrator which model works well for people. Ratings of experts help to choose who is asked next. Nothing is trained with them. See [Did it help?](ask-someone.md#did-it-help)

### Can somebody read an answer that I rated?

Only if you tick **Administrators may read this question and answer** beside your rating. The tick is off for every answer until you set it. They don't see your name, but they do see what you wrote, so don't tick it if that says who you are. Take the tick away, or delete the conversation, and they can't read it any more. A copy that they downloaded before stays with them.

### Who sees my ratings?

Nobody sees who gave a rating. Experts see how many people their answers helped, once at least 5 have rated. Administrators see that only if your organisation has turned it on.

### How do I become an expert?

Your administrator chooses who answers for a subject. Ratings don't make anybody an expert by themselves.

---

## Billing & Payments

### How do I pay for services?

For "Ask Someone", payment is held in escrow via Stripe. For GPU rentals, you pay with tokens or credit card. You can top up your token balance via the **Billing** section.

### What payment methods are accepted?

We accept credit/debit cards (Visa, Mastercard, Amex) via Stripe. Token purchases also support these methods.

### How do I get paid as an expert?

After a session, the client captures the payment. The platform deducts its fee and transfers the remaining amount to your connected Stripe account. Payouts are processed according to the schedule (daily, weekly, or monthly).

---

## Support

### How do I get help?

- Check the [User Documentation](index.md)
- Browse the [FAQ](faq.md) (this page)
- Contact support at [support@nettrades.ai](mailto:support@nettrades.ai)
- Join our community on [Discord](https://discord.gg/nettrades)

---

## Next Steps

- [Getting Started](getting-started.md)
- [Job Matching](job-matching.md)
- [Ask Someone](ask-someone.md)
- [GPU Marketplace](gpu-marketplace.md)