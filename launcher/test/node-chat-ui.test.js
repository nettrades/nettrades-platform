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
    assert.match(local, /asWritten\(msg, \(id\) => window\.api\.nodeChatStream\(id, body\)\)/);
    assert.match(fnBody('async function asWritten(').slice(0, 900), /window\.api\.onChatText\(/);
    assert.doesNotMatch(html, /window\.api\.nodeChat\(/, 'the complete-answer call is gone');
    assert.match(fnBody('api.answer = async (msg, messages, talk, view) => {').slice(0, 1600), /asWritten\(msg, \(id\) => window\.api\.coordinatorChatStream\(id, body\)\)/);
    assert.match(fnBody('async function fromTheAgents('), /window\.api\.chatInvoke\(/, 'the agents of the Coordinator stay available');
    assert.match(fnBody('async function answer('), /if \(isLocal\(\)\) await fromThisComputer\(msg, messages\);/);
});

test('the chat model list comes from the Node, not a hard-coded model', () => {
    assert.doesNotMatch(html, /<option value="fanar-9b">/);
    assert.match(fnBody('async function listModels('), /nodeModelAdmission\(/);
});

test('the models on this computer come from the NODE, for every screen', () => {
    assert.match(fnBody('async function refreshModels() {', fs.readFileSync(path.join(__dirname, '..', 'models-store.js'), 'utf8')).slice(0, 300), /call\('nodeModelAdmission'\)/);
    // Asked for at the start of the Launcher; each screen follows the store.
    assert.match(html, /\n    modelStore\.refresh\(\);/);
    for (const file of ['home', 'connect', 'models', 'downloads']) {
        assert.match(fs.readFileSync(path.join(__dirname, '..', 'page', `${file}.js`), 'utf8'), /modelStore\.watch\(/, file);
    }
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

test('every element the formatter makes has its style (#416)', () => {
    const made = fs.readFileSync(path.join(__dirname, '..', 'markdown.js'), 'utf8');
    const classes = new Set([...made.matchAll(/class: '(md-[a-z-]+)'/g)].map((m) => m[1]));
    for (const c of ['md-left', 'md-right', 'md-center']) classes.add(c);
    assert.ok(classes.size >= 8, [...classes].join());
    const css = fs.readFileSync(path.join(__dirname, '..', 'styles', 'chat.css'), 'utf8');
    for (const c of classes) assert.ok(css.includes(`.${c}`), `no style for ${c}`);
});

test('Stop replaces Send while an answer is written, and opening another chat stops it first (#347)', () => {
    const draw = fnBody('function draw(', chatView).slice(0, 1600);
    assert.match(draw, /const stops = !!state\.chatStreamId;\s*ui\.stop\.style\.display = stops \? '' : 'none';\s*ui\.send\.style\.display = stops \? 'none' : '';/);
    assert.match(fnBody('async function stop(', chatView), /window\.api\.chatStop\(state\.chatStreamId\)/);
    assert.match(fnBody('function show(', chatView), /if \(state\.chatStreamId\) stop\(\);/);
});

test('the main process streams with the fit check, the update hold and a stream id check (#347)', () => {
    const main = require('./page-source').mainSource();
    const i = main.indexOf("registerSafe('node-chat-stream'");
    assert.ok(i > 0);
    const h = main.slice(i, main.indexOf('\n});', i));
    const streams = fs.readFileSync(path.join(__dirname, '..', 'main', 'chat-streams.js'), 'utf8');
    assert.match(h, /streamTo\(event\.sender, id, /);
    assert.match(streams, /async function streamTo\(sender, id, ask\) \{\s*if \(typeof id !== 'string' \|\| !STREAM_ID_RE\.test\(id\)\) return/);
    assert.ok(h.indexOf('nodeAdmissionGate(body.model)') < h.indexOf('chatStream(body'), 'fit check before the chat');
    assert.match(h, /chatBegan\(\);/);
    assert.match(h, /finally \{\s*chatEnded\(\);/);
    assert.match(streams, /sender\.send\('chat-text', \{ id, text, reasoning \}\)/);
    assert.match(main, /const chatBegan = \(\) => \{ nodeChatsInFlight \+= 1; \}|function chatBegan\(\) \{\s*nodeChatsInFlight \+= 1/);
    assert.doesNotMatch(h + streams, /\.token\b|readToken|Authorization/, 'the handler never handles the token');
    assert.doesNotMatch(main, /registerSafe\('node-chat',/, 'the complete-answer handler is gone');
});
