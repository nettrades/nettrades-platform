'use strict';
// Launcher retest A1/A3/A13 (16 Dec 2026): chat could not use the model on
// this computer (it always went to the Coordinator's LangGraph and offered a
// hard-coded "Fanar 1-9B"), and the Models page said "No models installed"
// next to a loaded Node model.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const html = require('./page-source').pageSource();
const chatView = fs.readFileSync(path.join(__dirname, '..', 'chat-view.js'), 'utf8');
const fnBody = (name, source = html) => {
    const i = source.indexOf(name);
    assert.ok(i >= 0, `${name} not found`);
    return source.slice(i, i + 6000);
};

test('chat sends to this computer\'s Node when a local model is selected', () => {
    // Streamed (#347): text as it is written, then the whole answer.
    const local = fnBody('async function fromThisComputer(').slice(0, 1600);
    assert.match(local, /window\.api\.nodeChatStream\(id, body\)/);
    assert.match(local, /window\.api\.onNodeChatText\(/);
    assert.doesNotMatch(html, /window\.api\.nodeChat\(/, 'the complete-answer call is gone');
    assert.match(fnBody('async function fromTheCoordinator('), /window\.api\.chatInvoke\(/, 'the Coordinator agent stays available');
    assert.match(fnBody('async function answer('), /if \(isLocal\(\)\) await fromThisComputer\(msg, messages\);/);
});

test('the chat model list comes from the Node, not a hard-coded model', () => {
    assert.doesNotMatch(html, /<option value="fanar-9b">/);
    assert.match(fnBody('async function listModels('), /nodeModelAdmission\(/);
});

test('model counts include the Node\'s models', () => {
    // Asked for at the start of the Launcher and with every refresh.
    assert.match(fnBody('async function refreshModels()').slice(0, 900), /modelStore\.refreshModels\(\)/);
    assert.match(fnBody('async function refreshModels() {', fs.readFileSync(path.join(__dirname, '..', 'models-store.js'), 'utf8')).slice(0, 300), /call\('nodeModelAdmission'\)/);
    // The number in the sidebar follows the store.
    const count = fnBody('function showModelCounts()').slice(0, 500);
    assert.match(count, /state\.models\.length \+ \(modelStore\.state\.models \? modelStore\.state\.models\.length : 0\)/);
    assert.match(html, /modelStore\.watch\([\s\S]{0,400}showModelCounts\(\)/);
});

test('the Docker-folder list does not claim "No models installed" on its own', () => {
    assert.doesNotMatch(html, /<h3>No models installed<\/h3>/);
});

test('an answer is shown by the formatter, as it streams and after; nothing of it is set as HTML (#347, #416)', () => {
    const chat = fs.readFileSync(path.join(__dirname, '..', 'chat-view.js'), 'utf8');
    assert.doesNotMatch(chat, /innerHTML\s*=|insertAdjacentHTML|outerHTML/, 'nothing on the chat screen is set as HTML');
    // Only the model's answers are formatted: the person's own words and
    // error messages are shown exactly as they are.
    assert.match(chat, /p\.formatted = msg\.role === 'assistant' && !msg\.isError;/);
    assert.match(chat, /if \(p\.formatted\) Markdown\.show\(p\.text, msg\.content, \{ onCopy: copyText \}\);\s*else p\.text\.textContent = msg\.content;/);
});

test('the formatter is loaded before the page script, and is packaged (#416)', () => {
    const a = html.indexOf('<script src="markdown.js"></script>');
    const b = html.indexOf('<script src="page.js"></script>');
    assert.ok(a > 0 && a < b, 'markdown.js is loaded before page.js');
    assert.ok(JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8')).build.files.includes('markdown.js'));
});

test('every element the formatter makes has its style (#416)', () => {
    const made = fs.readFileSync(path.join(__dirname, '..', 'markdown.js'), 'utf8');
    const classes = new Set([...made.matchAll(/class: '(md-[a-z-]+)'/g)].map((m) => m[1]));
    for (const c of ['md-left', 'md-right', 'md-center']) classes.add(c);
    assert.ok(classes.size >= 8, [...classes].join());
    for (const c of classes) assert.ok(html.includes(`.${c}`), `no style for ${c}`);
});

test('Stop replaces Send while an answer is written, and Clear stops it first (#347)', () => {
    const draw = fnBody('function draw(', chatView).slice(0, 1600);
    assert.match(draw, /const stops = !!state\.chatStreamId;\s*ui\.stop\.style\.display = stops \? '' : 'none';\s*ui\.send\.style\.display = stops \? 'none' : '';/);
    assert.match(fnBody('async function stop('), /window\.api\.nodeChatStop\(state\.chatStreamId\)/);
    assert.match(fnBody('function clear('), /if \(state\.chatStreamId\) stop\(\);/);
});

test('the main process streams with the fit check, the update hold and a stream id check (#347)', () => {
    const main = fs.readFileSync(path.join(__dirname, '..', 'main.js'), 'utf8');
    const i = main.indexOf("registerSafe('node-chat-stream'");
    assert.ok(i > 0);
    const h = main.slice(i, main.indexOf("registerSafe('node-chat-stop'", i));
    assert.match(h, /CHAT_STREAM_ID_RE\.test\(id\)/);
    assert.ok(h.indexOf('nodeAdmissionGate(body.model)') < h.indexOf('chatStream(body'), 'fit check before the chat');
    assert.match(h, /nodeChatsInFlight \+= 1/);
    assert.match(h, /nodeChatsInFlight -= 1/);
    assert.match(h, /sender\.send\('node-chat-text', \{ id, text: pending, reasoning: pendingThink \}\)/);
    assert.doesNotMatch(h, /\.token\b|readToken|Authorization/, 'the handler never handles the token');
    assert.doesNotMatch(main, /registerSafe\('node-chat',/, 'the complete-answer handler is gone');
});
