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
const fnBody = (name) => {
    const i = html.indexOf(name);
    assert.ok(i >= 0, `${name} not found`);
    return html.slice(i, i + 6000);
};

test('chat sends to this computer\'s Node when a local model is selected', () => {
    const send = fnBody('window.sendMessage = async function');
    // Streamed (#347): text as it is written, then the whole answer.
    assert.match(send, /window\.api\.nodeChatStream\(streamId,/);
    assert.match(send, /window\.api\.onNodeChatText\(/);
    assert.doesNotMatch(send, /window\.api\.nodeChat\(/, 'the complete-answer call is gone');
    assert.match(send, /window\.api\.chatInvoke\(/, 'the Coordinator agent stays available');
});

test('the chat model list comes from the Node, not a hard-coded model', () => {
    assert.doesNotMatch(html, /<option value="fanar-9b">/);
    assert.match(html, /function fillChatModels\(/);
    assert.match(fnBody('function fillChatModels('), /nodeModelAdmission\(/);
});

test('model counts include the Node\'s models', () => {
    assert.match(fnBody('async function refreshModels()'), /nodeModels\(/);
});

test('the Docker-folder list does not claim "No models installed" on its own', () => {
    assert.doesNotMatch(html, /<h3>No models installed<\/h3>/);
});

test('the streamed answer is set as text, never as HTML (#347)', () => {
    const show = fnBody('function showStreamText(');
    assert.match(show.slice(0, 600), /el\.textContent = text;/);
    assert.doesNotMatch(show.slice(0, 600), /innerHTML/);
});

test('Stop replaces Send while an answer is written, and is an allowed action (#347)', () => {
    const view = fnBody('views.chat = function()');
    assert.match(view, /state\.chatStreamId\s*\?\s*'<button data-action="stopMessage" id="chat-stop">Stop<\/button>'/);
    assert.match(fnBody('window.stopMessage = async function'), /window\.api\.nodeChatStop\(id\)/);
    const actions = require('../page-actions');
    assert.ok(actions.PAGE_ACTIONS.has('stopMessage'));
    assert.match(fnBody('window.clearChat = function'), /if \(state\.chatStreamId\) window\.stopMessage\(\);/);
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
