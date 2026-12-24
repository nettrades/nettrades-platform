// =============================================================================
// FILE: launcher/test-e2e/chat-stream.js
// PURPOSE:
//   Streamed chat with the model on this computer (#347), in the real
//   Launcher page under its Content Security Policy, with fakes for the main
//   process (chat-stream-stub-preload.js). It checks that:
//     - the answer appears in the chat before it is finished, and Stop
//       replaces Send while it is written;
//     - the finished answer is the whole text, and Send comes back;
//     - Stop ends a second answer, keeps its text so far and marks it
//       Stopped;
//     - text that looks like HTML is shown as text;
//     - an answer is shown with its formatting while it is written, and
//       what is finished stays in place;
//     - the code in an answer, and a whole answer, can be copied under the
//       Launcher's own permission policy (permission-policy.js);
//     - a link opens outside the Launcher, never in it;
//     - the chat fills the window and the message box stays in view;
//     - a reasoning model's thinking is open while it thinks, and folded
//       with its text kept once the answer starts;
//     - the page sends only the model, the temperature and the messages,
//       and there is no Content Security Policy violation.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:chat-stream   (needs a display; under xvfb-run on CI).
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { app, BrowserWindow, clipboard } = require('electron');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.join(__dirname, '..');
const { isPermissionAllowed } = require(path.join(ROOT, 'permission-policy.js'));
const { appPageUrl } = require(path.join(ROOT, 'window-guard.js'));
const PAGE_URL = appPageUrl(path.join(ROOT, 'index.html'));
const preloadSrc = fs.readFileSync(path.join(ROOT, 'preload.js'), 'utf8');
process.env.NT_API_NAMES = JSON.stringify([...new Set([...preloadSrc.matchAll(/^\s{4}(\w+)\s*:/gm)].map((m) => m[1]))]);
const PIECES = ['Hello', ', this ', 'is <b>not bold</b>', ' and ', 'more', ' text.'];
process.env.NT_TEST_PIECES = JSON.stringify(PIECES);
// The third answer comes from a reasoning model: thinking, then the answer.
const THINK = [{ r: 'Let me ' }, { r: 'think <i>hard</i>.' }, { r: ' Done.' }, 'Forty', '-two.'];
// The fourth has formatting, in pieces that end in the middle of things.
const CODE = 'if (a < b) {\n  run("<now>");\n}';
const RICH = ['# Pla', 'n\n\nFirst **do', 'ne**, then:\n\n', '1. one\n   - inner\n2. two\n\n', '```js\nif (a < b) {\n  run(', '"<now>");\n}\n``', '`\n\n| Item | Price |\n|',
    ':--|--:|\n| Tea | 2 |\n\n', 'See [the guide](https://docs.example.com/a).\n\n', '<img src=x onerror="window.__ran = true"> ![pic](https://pics.example.com/p.png)'];
process.env.NT_TEST_STREAMS = JSON.stringify([PIECES, PIECES, THINK, RICH]);

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
process.on('unhandledRejection', (e) => { console.error(e); app.exit(1); });

app.whenReady().then(async () => {
    const win = new BrowserWindow({
        show: false,
        webPreferences: { preload: path.join(__dirname, 'chat-stream-stub-preload.js'), contextIsolation: true, sandbox: false },
    });
    const csp = [];
    win.webContents.on('console-message', (event) => {
        if (/Content Security Policy/i.test(event.message)) csp.push(event.message);
    });
    // The Launcher's own rules: which permissions the page has, and that a
    // link never opens a window here (main.js hands it to the browser).
    const allowed = (permission, url) => isPermissionAllowed(permission, url, PAGE_URL);
    const ses = win.webContents.session;
    ses.setPermissionRequestHandler((wc, permission, answer, d) => answer(allowed(permission, d.requestingUrl)));
    ses.setPermissionCheckHandler((wc, permission, origin, d) => allowed(permission, d.requestingUrl || wc?.getURL()));
    const opened = [];
    win.webContents.setWindowOpenHandler(({ url }) => { opened.push(url); return { action: 'deny' }; });
    await win.loadFile(path.join(ROOT, 'index.html'));
    // The window is hidden: tell the page that it has the focus, as it has
    // when a person clicks in it. Without it the clipboard refuses.
    win.webContents.debugger.attach();
    await win.webContents.debugger.sendCommand('Emulation.setFocusEmulationEnabled', { enabled: true });
    await wait(1500);
    const js = (code) => win.webContents.executeJavaScript(code);
    // A click by a person: the page may use the clipboard only after one.
    const click = (what) => win.webContents.executeJavaScript(`${what}.click(); 0;`, true);
    const checks = {};
    const send = (text) => js(`(() => {
        const i = document.getElementById('chat-input'); i.value = ${JSON.stringify(text)};
        document.querySelector('[data-action="sendMessage"]').click(); return 0; })()`);
    const streamText = () => js("(document.getElementById('chat-stream-text') || {}).textContent || ''");

    await js("switchTab('chat'); 0;");
    await wait(600);
    checks.localModelChosen = await js("document.getElementById('chat-model').value === 'node:small.gguf'");

    await send('first question');
    await wait(400);
    const partial = await streamText();
    checks.textAppearsBeforeTheEnd = partial.length > 0 && partial.length < PIECES.join('').length;
    checks.stopShownWhileWriting = await js("!!document.getElementById('chat-stop') && !document.querySelector('[data-action=\"sendMessage\"]')");
    await wait(1400);
    checks.wholeAnswerShown = await js(`(() => {
        const t = [...document.querySelectorAll('.message-assistant .message-text')].map((e) => e.textContent);
        return t[t.length - 1] === ${JSON.stringify(PIECES.join(''))};
    })()`);
    checks.htmlShownAsText = await js("!document.querySelector('.message-assistant .message-text b')");
    checks.sendBackAfterTheEnd = await js("!!document.querySelector('[data-action=\"sendMessage\"]') && !document.getElementById('chat-stop')");

    await send('second question');
    await wait(400);
    await js("document.getElementById('chat-stop').click(); 0;");
    await wait(400);
    checks.stoppedAnswerKeepsItsText = await js(`(() => {
        const msgs = [...document.querySelectorAll('.message-assistant')];
        const last = msgs[msgs.length - 1];
        const t = last.querySelector('.message-text').textContent;
        const note = last.querySelector('.message-note');
        return t.length > 0 && t.length < ${PIECES.join('').length} && !!note && note.textContent === 'Stopped';
    })()`);

    await send('third question');
    await wait(400);
    checks.thinkingOpenWhileThinking = await js(`(() => {
        const d = document.querySelector('.message-assistant:last-child .message-thinking');
        return !!d && d.open === true && d.querySelector('.message-thinking-text').textContent.startsWith('Let me');
    })()`);
    await wait(900);
    checks.thinkingFoldedWithTheAnswer = await js(`(() => {
        const last = [...document.querySelectorAll('.message-assistant')].pop();
        const d = last.querySelector('.message-thinking');
        return !!d && d.open === false
            && d.querySelector('.message-thinking-text').textContent === 'Let me think <i>hard</i>. Done.'
            && !d.querySelector('i')
            && last.querySelector('.message-text').textContent === 'Forty-two.';
    })()`);

    // An answer with formatting.
    await send('fourth question');
    await wait(700);
    await js("window.__first = document.querySelector('#chat-stream-text h1'); 0;");
    checks.formattedWhileWriting = await js("!!window.__first && window.__first.textContent === 'Plan'");
    await wait(600);
    checks.finishedPartsStayInPlace = await js("document.querySelector('#chat-stream-text h1') === window.__first && window.__first.isConnected");
    await wait(1200);
    const last = "[...document.querySelectorAll('.message-assistant')].pop()";
    checks.formattingShown = await js(`(() => {
        const t = ${last}.querySelector('.message-text');
        const td = [...t.querySelectorAll('td')];
        return t.querySelector('h1').textContent === 'Plan' && t.querySelector('strong').textContent === 'done'
            && t.querySelectorAll('ol > li').length === 2 && !!t.querySelector('ol ul li')
            && t.querySelector('pre code').textContent === ${JSON.stringify(CODE)}
            && td.map((c) => c.textContent).join() === 'Tea,2' && getComputedStyle(td[1]).textAlign === 'right';
    })()`);
    checks.nothingFromTheAnswerRuns = await js(`!${last}.querySelector('.message-text img') && window.__ran === undefined`);
    checks.textCanBeSelected = await js(`getComputedStyle(${last}.querySelector('.message-text')).userSelect === 'text'`);
    clipboard.clear();
    await click(`${last}.querySelector('.md-copy')`);
    await wait(300);
    checks.codeCopied = await clipboard.readText() === CODE;
    checks.copySaysSo = await js(`${last}.querySelector('.md-copy').textContent === 'Copied'`);
    clipboard.clear();
    await click(`${last}.querySelector('.message-copy')`);
    await wait(300);
    const [item] = await clipboard.read();
    const html = await (await item.getType('text/html')).text();
    checks.answerCopiedAsWritten = await clipboard.readText() === RICH.join('');
    checks.answerCopiedWithFormatting = /<h1[^>]*>Plan<\/h1>/.test(html) && /<table[^>]*>/.test(html) && !/<button|<img/.test(html);
    await click(`${last}.querySelector('a')`);
    await wait(200);
    checks.linkOpensOutside = JSON.stringify(opened) === '["https://docs.example.com/a"]' && win.webContents.getURL() === PAGE_URL;
    checks.chatFillsTheWindow = await js(`(() => {
        const list = document.getElementById('chat-messages').getBoundingClientRect();
        const box = document.getElementById('chat-input').getBoundingClientRect();
        return box.bottom <= innerHeight && box.top >= list.bottom - 1 && innerHeight - box.bottom < 60;
    })()`);

    const calls = await js('window.__chatCalls()');
    const streams = calls.filter((c) => c.name === 'nodeChatStream');
    const stops = calls.filter((c) => c.name === 'nodeChatStop');
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
    checks.streamsWithUuids = streams.length === 4 && streams.every((c) => uuid.test(c.args[0]))
        && new Set(streams.map((c) => c.args[0])).size === 4;
    checks.pageSendsOnlyTheChat = streams.every((c) => JSON.stringify(Object.keys(c.args[1]).sort()) === '["messages","model","temperature"]'
        && c.args[1].model === 'small.gguf');
    checks.historyGoesWithTheSecond = JSON.stringify(streams[1].args[1].messages.map((m) => m.role)) === '["user","assistant","user"]'
        && streams[1].args[1].messages[1].content === PIECES.join('');
    checks.stopNamesTheStream = stops.length === 1 && stops[0].args[0] === streams[1].args[0];
    checks.noCspViolation = csp.length === 0;

    const ok = Object.values(checks).every(Boolean);
    console.log(JSON.stringify({ ok, checks, csp }, null, 2));
    app.exit(ok ? 0 : 1);
});
