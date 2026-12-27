# Getting Started – User Guide

# Welcome to NETTRADES

NETTRADES gives you sovereign AI. Your data stays on your hardware.

1. **Download the App:** Get the Launcher for Windows, Mac, or Linux from our website.
2. **First Run:** Open the Launcher. The welcome shows your graphics card, your memory, and where your questions and files go.
3. **Pick a Model:** The welcome suggests the best of our recommended models for your computer, and says who made it and what it is good at. Press **Download and start**, or **Choose another model**. You can hide the welcome while the model downloads. If other programs are using much of the memory, it says so; close them before you start the model.
4. **Chat:** The chat opens as soon as the model is here. Ask a question. On a computer on its own, all processing happens on that computer. If your organisation connected it to its Coordinator, the administrator there sets the mode, and the welcome says what it means.

*Need help? See the [FAQ](faq.md).*

### Which model runs on which computer

These are the models the welcome suggests. All of them may be used for business (licence Apache-2.0), and once downloaded they work without the internet. **Models** in the Launcher lists them too, so you can try another one at any time.

| Your computer | Suggested model | Made by |
|---|---|---|
| Graphics card with 24 GB or more | Muse Glimmer 1.5 30B | Meta |
| Graphics card with 16 GB | Gemma 4 26B A4B | Google |
| Graphics card with 12 GB | Gemma 4 12B | Google |
| Graphics card with 8 GB | Qwen3.5 9B | Alibaba Cloud |
| Graphics card with 6 GB | Gemma 4 E4B | Google |
| Graphics card with 4 GB | Qwen3.5 2B | Alibaba Cloud |
| Mac with 48 GB of memory or more | Qwen4 35B A3B | Alibaba Cloud |
| Mac with 24 or 32 GB | Gemma 4 26B A4B | Google |
| Mac with 16 GB | Gemma 4 12B | Google |
| Mac with 8 GB | Gemma 4 E4B | Google |
| No graphics card, 128 GB of memory | Qwen4 35B A3B | Alibaba Cloud |
| No graphics card, 32 or 64 GB | Gemma 4 26B A4B | Google |
| No graphics card, 16 GB | Gemma 4 E4B | Google |
| No graphics card, 8 GB | Qwen3.5 4B | Alibaba Cloud |
| No graphics card, 6 GB | Qwen3.5 2B | Alibaba Cloud |
| No graphics card, 4 GB | Qwen3.5 0.8B | Alibaba Cloud |

Even the best model can be wrong. Check facts, sums and names that matter.

### Your models

**Models** shows what is on your computer and what you can get. Each model says how it runs on your computer, for example "Runs well on this computer" or "Too large for this computer".

- **Get one:** press **Download**. The bar at the bottom shows on every screen how far it is. You can pause it, and it goes on where it stopped, also after a restart. When the model is here, press **Chat**.
- **Look for another one:** type a word, such as "code", to filter our tested models. Press Enter to search Hugging Face too; only then are your words sent there. Of the versions of a model, the best one for your computer comes first.
- **If a download fails,** the Launcher says why and offers the other site. It is the same file, and the Launcher checks that it is.
- **Make room:** open **Details** and press **Delete from this computer**. You can download it again later.

### A Linux computer without a screen

A server needs no Launcher. Log in as the person who will use it, for example with `ssh`, and run this from a copy of the NETTRADES repository, without `sudo`:

```
./scripts/install-node.sh
nettrades-node get
nettrades-node ask "What can you do?"
```

The first command installs the NODE. It asks for your password only when a system package is missing. The second one downloads the best model for this computer, and the third asks it something. The NODE starts with the computer and goes on when you log out. If the command isn't found right after the installation, log in again.

| Command | What it does |
|---|---|
| `nettrades-node status` | Says whether the NODE runs, which graphics cards it has and which model is loaded |
| `nettrades-node models` | Lists the models on this computer, and those you can get |
| `nettrades-node get qwen3.5-4b` | Downloads this model. Press Ctrl+C to pause; the same command goes on. `--from modelscope` takes it from the other site |
| `nettrades-node ask --model qwen3.5-4b "..."` | Asks this model. Without a question, it reads one from a file or another program: `nettrades-node ask < question.txt` |
| `./scripts/install-node.sh` | Run it again to update the NODE |
| `./scripts/install-node.sh --uninstall` | Removes the program. Your models and settings stay, and it says where |

It works on Ubuntu 22.04, Ubuntu 24.04 and Debian 12, with an Intel or AMD processor. An NVIDIA card needs NVIDIA's driver.

### Using your models in other programs

A program that works with ChatGPT or Claude can use the models on your computer instead, for example a code editor. Nothing is sent to OpenAI or Anthropic. **Connect apps** has the three things the program asks for:

1. **Address** – copy the one for the program's format.
2. **Key** – give each program its own. You see it once, and you can revoke it at any time.
3. **Model** – the name of the model, to copy.

Only programs on your own computer can reach this address.

### Switching the operational mode

The Launcher needs no account and no sign-in. Three buttons on **Home**, and under **Settings, Privacy**, decide where your requests may go:

- **🔴 100% Sovereign AI** – everything stays on your own computers. A new installation starts in this mode.
- **🟡 Hybrid Mode** – your own computers first. When they are busy, requests can go to the GPU marketplace.
- **🟢 Cloud** – your own computers first, then the GPU marketplace, then the outside AI services that are allowed.

1. Press the mode you want. A stricter one applies at once.
2. Before a looser one, the Launcher says what may leave and where to. Press **Switch to …**, or keep the mode you have.

The change applies from your next message, also in conversations that are open.

**In an organisation,** the administrator sets the mode for everyone, on the Launcher's **Home** screen or in the Coordinator's admin console under **Operational mode**. You can make your own computer stricter, never looser: a button that is locked says "Set by your organisation".

The GPU marketplace and the choice of outside AI services are still being built. Until then no request leaves in any mode, unless somebody connected an engine outside your network; the Launcher names it before you switch.

### Chatting in the browser

An organisation that runs a Coordinator also has a chat in the browser. The menu at the top says who answers:

- **The model marked (default)** answers unless you choose another one. The administrator decides which one it is, and which others you can choose from.
- **⚡ Automatic** appears when the administrator lets the AI Router choose the best free model for each question.
- **🤖 Agents** work on your request instead of a model.

The line under an answer names the model that wrote it. You can attach pictures, PDF, Word, Excel, PowerPoint and OpenDocument files, and text. If a page has no text, for example a scan, the chat says which. Files you attach stay part of the conversation, so you can ask more about them. If there is no answer, the page says why; press **Try again** when it is solved.

**Your conversations** are on the Coordinator when you are signed in. So you can begin on one computer and go on at another.

- The field above the list finds a conversation by the words in it.
- **⋯** next to a conversation renames, downloads or deletes it. **⚙️** at the top downloads or deletes all of them.
- **↻** asks for another answer, and **✎** changes a question. What was there before stays: **‹ 1/2 ›** goes back to it.
- Other people can't open your conversations, and being an administrator isn't enough either. For an audit or a legal matter, your organisation can allow one named person to read them for a limited time. Each time they look is recorded.
- If you are that person, **👁 Reading for an audit** appears in the side bar.
- A conversation that you delete can't be brought back.
- Your organisation decides how long conversations are kept, and whether you may delete them. The line under the list says what counts for the one on the screen.
- **🕶 Chat without a record** appears if your organisation allows it. Nobody keeps what is said there, and it is gone when you close or reload the page.
- If this browser still has conversations from before, the chat offers to move them to your account. It moves nothing by itself.

Without signing in, a conversation is only in this browser.

---

## 1. Creating Your Account in the NETTRADES.AI Hub

This part walks you through creating your account on NETTRADES.AI, setting up your profile, and taking your first actions there.

1. Go to [NETTRADES.AI](https://nettrades.ai) and click **Sign Up**.
2. Choose your account type:
   - **Company** – If you're hiring or posting projects
   - **Freelancer** – If you're offering services
   - **Job Seeker** – If you're looking for employment
   - **Researcher** – If you're seeking research partners
3. Enter your email and password.
4. Verify your email address (check your inbox).
5. Complete your profile – we'll guide you through it.

> **💡 Tip:** You can also sign up using your **LinkedIn** or **GitHub** account for faster onboarding.

---

## 2. Completing Your Profile

Your profile determines how the AI matches you with opportunities. The more complete your profile, the better the matches.

### For Job Seekers

1. Upload your CV (PDF or DOCX). The AI will automatically extract:
   - Skills
   - Work experience
   - Education
   - Summary
2. Add your LinkedIn or GitHub profile.
3. Set your preferred job types (remote, hybrid, on-site).
4. Add your desired salary range.

### For Freelancers

1. Complete your skills and portfolio.
2. Set your hourly rate.
3. Add examples of your work.
4. Set your availability (Full-Time, Part-Time, Unavailable).

### For Companies

1. Add your company details (name, logo, website).
2. Set your hiring preferences.
3. Create your company profile.

> **💡 Tip:** Your profile completeness is shown as a percentage. Aim for 100% to get the best AI matches.

---

## 3. Posting a Job

As a company, you can post job openings to attract candidates.

1. Go to **Jobs** → **Post a Job**.
2. Fill in the job details:
   - **Job Title** – Clear, descriptive title
   - **Description** – Detailed role description
   - **Required Skills** – List the key skills needed
   - **Location** – Remote, hybrid, or office location
   - **Salary Range** – Budget for the role
3. Click **Post Job**.
4. The AI will immediately start matching candidates.

> **💡 Tip:** Use clear, specific language in your job description. The AI matches based on keywords and context.

---

## 4. Finding Candidates (AI Matching)

Once your job is posted, the AI automatically finds suitable candidates.

1. Go to your job posting.
2. Click the **Match Candidates** button.
3. The AI analyses all applicants and ranks them by relevance.
4. Review the ranked list – each candidate shows:
   - Match score (0-100%)
   - AI-generated reasoning for the match
   - Skills comparison
5. Shortlist candidates or invite them for an interview.

---

## 5. Asking an expert ("Ask Someone")

Need a second opinion? Ask a colleague who knows the subject:

1. Press **🙋 Ask an expert** under an answer in the chat.
2. Choose the subject, and add what the expert should know.
3. The answer appears in the same conversation.

The form says who sees your question. The [guide](ask-someone.md) has the rest.

---

## 6. Sharing or Renting GPUs

### Sharing Your GPU

If you have idle GPU capacity:

1. Go to **GPU Manager** → **Share GPU**.
2. Download the GPU agent installer.
3. Run the installer on your GPU machine.
4. The agent auto-detects your GPU and registers it with the network.
5. Set your sharing schedule (e.g., only at night).
6. Start earning tokens!

> **💡 Tip:** You can continue using your GPU while sharing – the agent runs in the background.

### Renting GPU Capacity

If you need GPU power for inference or fine-tuning:

1. Go to **GPU Manager** → **Rent GPU**.
2. Choose your requirements:
   - GPU type (NVIDIA, AMD, etc.)
   - Memory required
   - Duration
3. The AI finds the best available GPU in the network.
4. Pay with tokens or with your credit card.
5. Your job runs on the distributed network.

---

## 7. Did the answer help?

Press **👍** or **👎** under an answer of the AI or of an expert. After 👎 you can say why. It shows your organisation which model helps people, and helps to choose the expert who is asked next. Only the rating is sent, and nobody sees who gave it. See [Did it help?](ask-someone.md#did-it-help)

---

## 8. Finding your way in the Launcher

**Ctrl+K** finds every screen and setting by a word. [What each screen does](launcher.md) shows them all.

---

## What's Next?

| If you're... | Start here |
|--------------|------------|
| **A company** | [Job Matching Guide →](job-matching.md) |
| **A freelancer** | [Job Matching Guide →](job-matching.md) |
| **A job seeker** | [Job Matching Guide →](job-matching.md) |
| **An expert** | [Ask Someone Guide →](ask-someone.md) |
| **A GPU provider** | [GPU Marketplace Guide →](gpu-marketplace.md) |
| **A developer** | [Developer Documentation →](../developer/index.md) |

---

## Need Help?

- **Video tutorials**: Coming soon
- **FAQ**: Check the FAQ section (coming soon)
- **Support**: Contact us at [support@nettrades.ai](mailto:support@nettrades.ai)