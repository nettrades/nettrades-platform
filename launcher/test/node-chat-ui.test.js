'use strict';
// Launcher retest A1/A3/A13 (16 Dec 2026): chat could not use the model on
// this computer (it always went to the Coordinator's LangGraph and offered a
// hard-coded "Fanar 1-9B"), and the Models page said "No models installed"
// next to a loaded Node model.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');
const fnBody = (name) => {
    const i = html.indexOf(name);
    assert.ok(i >= 0, `${name} not found`);
    return html.slice(i, i + 6000);
};

test('chat sends to this computer\'s Node when a local model is selected', () => {
    const send = fnBody('window.sendMessage = async function');
    assert.match(send, /window\.api\.nodeChat\(/);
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
