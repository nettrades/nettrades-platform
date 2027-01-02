# NETTRADES launcher

This is the Electron-based desktop installer for the NETTRADES Platform – a sovereign AI control centre for autonomous enterprises.

## Prerequisites

- **Docker** and **Docker Compose** must be installed on the target machine.
- The launcher will check for these and guide you if they are missing.

## Building the launcher

Once phase-system.sh has run (It runs npm install), a developer (or CI) can build the installer without any extra setup:
bash

# Clone the repository (already done)
cd nettrades-platform
cd launcher

# Install Node.js dependencies (npm is now installed)
npm install

# Build the launcher
npm run build:all   
## Simple and Advanced views

The Launcher opens in the **Simple** view: AI Chat, Models, Connect apps, Settings and About, starting on AI Chat. **Show advanced screens** at the foot of the sidebar, or **Settings → Screens**, shows every screen (Coordinator, network, operations and tools). Simple only hides screens and turns nothing off. The choice is saved as `viewLevel` in the Launcher's `config.json` and applies at once (#300).

## The chat

`chat-view.js` is the AI Chat screen: the model list, the messages and the message box (#420). Its functions that decide what is sent (`toSend`) and what is said about an answer (`finish`) don't touch the page, so they are tested without one. A message is drawn once and then brought up to date, so a selection in it survives while the next answer is written.

## The models

- `models-store.js` is what the page knows about models: those on this computer, our catalogue and the downloads. It asks the NODE every second while something downloads, and goes on from the other site after a failure. It doesn't touch the page, so it is tested without one.
- `models-view.js` and `models-view.css` show it: the Models screen, the bar at the bottom of the window, and the progress in the welcome. Rows are changed in place, so the focus and what a person opened stay while a download goes on.
- `model-fit.js` says how well a model runs on this computer, and which of its versions to offer first. The welcome, the catalogue and the search use the same answer.
- `model-catalog.json` holds the models we have tested, each with its SHA-256; the NODE program reads it too. `model-catalog.js` gives them to the Launcher, and `download-sites.js` the sites they come from.

The page never sends an address: it names a model of the catalogue or a file of a repository, and the main process has the rest.

## How an answer is shown

Models write their answers in Markdown. `markdown.js` reads it and builds the page's elements (#416): headings, lists, tables, quotes, code and links. It is our own file because the page it runs in can reach `window.api`:

- Every word of an answer is set as text. HTML in an answer is shown, never used.
- Only `http` and `https` addresses become links. They open in the browser, and a link shows the site it goes to when its words don't.
- Pictures are never fetched. Their description and address are shown.
- While an answer is being written, only the part that changes is drawn again, so finished parts can be selected and copied.

- Formulas in LaTeX are drawn by `formulas.js` (#296), which is the one place that uses a library: [Temml](https://github.com/ronkok/Temml), MIT, an exact version, kept here as `temml.js`. It makes MathML elements and never reads text as HTML. Links, pictures and styles aren't possible in a formula. When a new version comes, a test says which file to copy.

`Markdown.show(element, text, options)` draws an answer, and `Markdown.parse(text)` gives its parts as plain data. The file's header lists where it differs from CommonMark, and why.

## Tests

`npm test` runs everything. Most tests need nothing installed. Two kinds start Electron, on a virtual display (`xvfb-run`), so no window opens on your screen; without `xvfb-run` they are skipped on your computer, and fail on CI:

- **The screen tests** (`test-e2e/`, #418) open the real page with a stand-in for the main process, click, and look at what it shows. Run one on your own screen with its script, for example `npm run test:chat-stream`. A new one uses `test-e2e/screen.js` and gets a script `test:<name>`; `test/screens.test.js` and CI then run it too.
- **The first start** (`npm run test:first-start`) starts the real Launcher and checks that it contacts nothing outside the computer.
