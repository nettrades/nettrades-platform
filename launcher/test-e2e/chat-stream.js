// =============================================================================
// FILE: launcher/test-e2e/chat-stream.js
// PURPOSE:
//   Streamed chat with the model on this computer (#347), in the real
//   Launcher page under its Content Security Policy, with fakes for the main
//   process (chat-stream-stub-preload.js), which send each piece of an
//   answer when this test says so. It checks that:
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
//     - the page sends only the model and the messages, and there is no
//       Content Security Policy violation.
//   Prints a JSON summary and exits 1 on any failure.
//
//   Run: npm run test:chat-stream   (needs a display). test/screens.test.js runs
//   it on a virtual one, also on CI.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const path = require('node:path');
const { clipboard } = require('electron');
const { app, open, finish, ROOT, PAGE } = require('./screen');
const { isPermissionAllowed } = require(path.join(ROOT, 'permission-policy.js'));
const { appPageUrl } = require(path.join(ROOT, 'window-guard.js'));

const PAGE_URL = appPageUrl(PAGE);
const PIECES = ['Hello', ', this ', 'is <b>not bold</b>', ' and ', 'more', ' text.'];
// The third answer comes from a reasoning model: thinking, then the answer.
const THINK = [{ r: 'Let me ' }, { r: 'think <i>hard</i>.' }, { r: ' Done.' }, 'Forty', '-two.'];
// The fourth has formatting, in pieces that end in the middle of things.
const CODE = 'if (a < b) {\n  run("<now>");\n}';
const RICH = ['# Pla', 'n\n\nFirst **do', 'ne**, then:\n\n', '1. one\n   - inner\n2. two\n\n', '```js\nif (a < b) {\n  run(', '"<now>");\n}\n``', '`\n\n| Item | Price |\n|',
    ':--|--:|\n| Tea | 2 |\n\n', 'See [the guide](https://docs.example.com/a).\n\n', '<img src=x onerror="window.__ran = true"> ![pic](https://pics.example.com/p.png)'];
process.env.NT_TEST_STREAMS = JSON.stringify([PIECES, PIECES, THINK, RICH]);

// The Launcher's own rules: which permissions the page has, and that a link
// never opens a window here (main.js hands it to the browser).
const opened = [];
function prepare(win) {
    const allowed = (permission, url) => isPermissionAllowed(permission, url, PAGE_URL);
    const ses = win.webContents.session;
    ses.setPermissionRequestHandler((wc, permission, answer, d) => answer(allowed(permission, d.requestingUrl)));
    ses.setPermissionCheckHandler((wc, permission, origin, d) => allowed(permission, d.requestingUrl || wc?.getURL()));
    win.webContents.setWindowOpenHandler(({ url }) => { opened.push(url); return { action: 'deny' }; });
}

app.whenReady().then(async () => {
    const { win, js, until, click, violations } = await open('chat-stream-stub-preload.js', { prepare });
    // The window is hidden: tell the page that it has the focus, as it has
    // when a person clicks in it. Without it the clipboard refuses.
    win.webContents.debugger.attach();
    await win.webContents.debugger.sendCommand('Emulation.setFocusEmulationEnabled', { enabled: true });
    const checks = {};
    const last = "[...document.querySelectorAll('.message-assistant')].pop()";
    const text = `(${last}?.querySelector('.message-text').textContent ?? '')`;
    const shown = (id) => `document.getElementById('${id}').style.display !== 'none'`;
    const writing = shown('chat-stop');
    const ready = `${shown('chat-send')} && !document.getElementById('chat-send').disabled`;

    await until('the model on this computer', "document.getElementById('chat-model').value === 'node:small.gguf'");

    /** Asks, and waits until the answer has begun. */
    const ask = async (question) => {
        await js(`(() => { const box = document.getElementById('chat-input'); box.value = ${JSON.stringify(question)};
            box.dispatchEvent(new Event('input')); document.getElementById('chat-send').click(); })()`);
        await until('Stop', writing);
    };
    const send = async (count, words) => {
        await js(`window.__chatSend(${count}); 0;`);
        await until(`the text so far: ${words}`, `${text}.includes(${JSON.stringify(words)})`);
    };
    const end = async () => {
        await js('window.__chatEnd(); 0;');
        await until('Send again', ready);
    };

    await ask('first question');
    await send(3, 'not bold');
    checks.textAppearsBeforeTheEnd = await js(`${text} === ${JSON.stringify(PIECES.slice(0, 3).join(''))}`);
    checks.stopShownWhileWriting = await js(`${writing} && !(${shown('chat-send')})`);
    await send(3, 'more text.');
    await end();
    checks.wholeAnswerShown = await js(`${text} === ${JSON.stringify(PIECES.join(''))}`);
    checks.htmlShownAsText = await js("!document.querySelector('.message-assistant .message-text b')");
    checks.sendBackAfterTheEnd = await js(`!(${writing})`);

    await ask('second question');
    await send(3, 'not bold');
    await js("document.getElementById('chat-stop').click(); 0;");
    await until('that it stopped', `${last}.querySelector('.message-note').textContent`);
    checks.stoppedAnswerKeepsItsText = await js(`${text} === ${JSON.stringify(PIECES.slice(0, 3).join(''))} && ${last}.querySelector('.message-note').textContent === 'Stopped'`);

    await ask('third question');
    await js('window.__chatSend(2); 0;');
    const thinking = `${last}.querySelector('.message-thinking')`;
    await until('the thinking', `${thinking}?.querySelector('.message-thinking-text').textContent.includes('hard')`);
    checks.thinkingOpenWhileThinking = await js(`${thinking}.open === true`);
    await send(3, 'Forty-two.');
    await end();
    checks.thinkingFoldedWithTheAnswer = await js(`${thinking}.open === false
        && ${thinking}.querySelector('.message-thinking-text').textContent === 'Let me think <i>hard</i>. Done.'
        && !${thinking}.querySelector('i') && ${text} === 'Forty-two.'`);

    // An answer with formatting.
    await ask('fourth question');
    await send(3, 'then:');
    await js(`window.__first = ${last}.querySelector('.message-text h1'); 0;`);
    checks.formattedWhileWriting = await js("!!window.__first && window.__first.textContent === 'Plan'");
    await send(3, 'run("<now>")');
    checks.finishedPartsStayInPlace = await js(`${last}.querySelector('.message-text h1') === window.__first && window.__first.isConnected`);
    await send(RICH.length, 'pic');
    await end();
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

    const copy = async (button) => {
        clipboard.clear();
        await click(`${last}.querySelector('${button}')`);
        await until('that it is copied', `${last}.querySelector('${button}').textContent === 'Copied'`);
    };
    await copy('.md-copy');
    checks.codeCopied = await clipboard.readText() === CODE;
    await copy('.message-copy');
    const [item] = await clipboard.read();
    const html = await (await item.getType('text/html')).text();
    checks.answerCopiedAsWritten = await clipboard.readText() === RICH.join('');
    checks.answerCopiedWithFormatting = /<h1[^>]*>Plan<\/h1>/.test(html) && /<table[^>]*>/.test(html) && !/<button|<img/.test(html);

    await click(`${last}.querySelector('a')`);
    for (let k = 0; k < 400 && !opened.length; k++) await js('new Promise((r) => setTimeout(r, 25))');
    checks.linkOpensOutside = JSON.stringify(opened) === '["https://docs.example.com/a"]' && win.webContents.getURL() === PAGE_URL;
    checks.chatFillsTheWindow = await js(`(() => {
        const list = document.getElementById('chat-messages').getBoundingClientRect();
        const box = document.getElementById('chat-input').getBoundingClientRect();
        return box.bottom <= innerHeight && box.top >= list.bottom - 1 && innerHeight - box.bottom < 80;
    })()`);

    const calls = await js('window.__chatCalls()');
    const streams = calls.filter((c) => c.name === 'nodeChatStream');
    const stops = calls.filter((c) => c.name === 'nodeChatStop');
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
    checks.streamsWithUuids = streams.length === 4 && streams.every((c) => uuid.test(c.args[0]))
        && new Set(streams.map((c) => c.args[0])).size === 4;
    checks.pageSendsOnlyTheChat = streams.every((c) => JSON.stringify(Object.keys(c.args[1]).sort()) === '["messages","model"]'
        && c.args[1].model === 'small.gguf');
    checks.historyGoesWithTheSecond = JSON.stringify(streams[1].args[1].messages.map((m) => m.role)) === '["user","assistant","user"]'
        && streams[1].args[1].messages[1].content === PIECES.join('');
    checks.stopNamesTheStream = stops.length === 1 && stops[0].args[0] === streams[1].args[0];
    checks.noCspViolation = violations.length === 0;
    finish(checks, { violations });
});
