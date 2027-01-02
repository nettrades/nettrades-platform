// =============================================================================
// FILE: launcher/test-e2e/deploy-tab-stub-preload.js
// PURPOSE:
//   Preload for deploy-tab.js. The Deploy tab gets the real deploy-control.js
//   and the real catalogue; only the computer is a stand-in. testComputer()
//   sets what it answers when it is looked at, and testSay() and testEnd()
//   are what a running installer says and how it ends. No program is started.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const { createDeploy, asFile, fromFile } = require('../deploy-control');

const CATALOGUE = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'deploy', 'docker', 'catalogue.json'), 'utf8'));
const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

let computer = { platform: 'linux', answer: '' };
let installer = null; // the "installer" that runs
let saved = '';
const started = [];
const asked = []; // what was asked for a new password
const opened = [];
const listeners = [];

function spawn(program, args) {
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    child.stdin = new EventEmitter();
    child.stdout.setEncoding = () => child.stdout;
    child.stderr.setEncoding = () => child.stderr;
    child.exitCode = null;
    child.kill = () => {};
    child.stdin.end = () => {};
    child.stdin.write = (text) => { if (text === '\u0003') child.emit('close', 130); };
    const answer = (code, out) => setImmediate(() => { child.stdout.emit('data', out); child.emit('close', code); });
    const words = [program, ...args];
    if (words.includes('--list')) answer(computer.wsl ? 0 : 1, computer.wsl || '');
    else if (words.includes('-s')) answer(0, computer.answer);
    else if (words.some((w) => w.includes('mktemp'))) answer(0, '/tmp/tmp.private');
    else if (words.includes('new-password')) {
        asked.push(words.slice(words.indexOf('new-password') + 1));
        if (computer.refuses) setImmediate(() => { child.stderr.emit('data', computer.refuses); child.emit('close', 1); });
        else answer(0, 'E-mail:    ada@example.org\nPassword:  Kd7-first-Pw\nYou choose your own password at the next sign-in. This one ends then.\n');
    } else if (words.includes('script')) { started.push(words[words.indexOf('-qefc') + 1]); installer = child; } else answer(0, '');
    return child;
}

let deploy;
const make = () => {
    deploy = createDeploy({ platform: computer.platform, spawn, home: '/', root: null, shipped: () => CATALOGUE, send: (e) => listeners.forEach((f) => f(e)) });
};
make();
let seen = null;
api.deployLook = async () => { seen = await deploy.look(); return seen; };
api.deployPlan = async (request) => deploy.plan(seen, request);
api.deployGo = (request) => deploy.go(request);
api.deployCancel = async () => deploy.cancel();
api.deployStatus = async () => deploy.status();
api.deploySaveChoice = async (modules) => { saved = asFile(modules); return { saved: true }; };
api.deployLoadChoice = async () => ({ modules: fromFile(saved, CATALOGUE) });
api.onDeployEvent = (f) => { listeners.push(f); };
api.coordinatorNewPassword = (request) => deploy.newPassword(request);
api.testAsked = () => asked;
api.testRefuses = (text) => { computer.refuses = text; };
api.openExternal = async (address) => { opened.push(address); };
api.testComputer = (next) => { computer = next; make(); };
api.testAnswer = (answer) => { computer.answer = answer; };
api.testSay = (text) => installer.stdout.emit('data', text);
api.testEnd = (code) => { installer.exitCode = code; installer.emit('close', code); };
api.testStarted = () => started;
api.testOpened = () => opened;
contextBridge.exposeInMainWorld('api', api);
