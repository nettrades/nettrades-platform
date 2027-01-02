// =============================================================================
// FILE: launcher/test-e2e/chat-stream-stub-preload.js
// PURPOSE:
//   Preload for the streamed chat test (chat-stream.js, #347). Like
//   tokens-stub-preload.js it exposes every method of the real preload as an
//   empty success. It replaces the chat's methods with fakes that answer
//   like the main process:
//     - nodeModelAdmission lists the models of NT_TEST_MODELS (names; one
//       small model if it is not set; NT_TEST_PROCESSOR_ONLY: without a
//       graphics card), and nodePolicyGet says whether this
//       computer belongs to a Coordinator (NT_TEST_ENROLLED);
//     - nodeConversation… keep the saved chats, as the NODE does, for as long
//       as the test runs: __chatSaved() gives them, and __chatRefuse(answer)
//       makes every one of them give that answer (null ends it). delete of a
//       chat says what the organisation allows, as the NODE does (#644);
//       __chatPolicy changes the policy, __chatLost removes a chat;
//     - coordinatorModels gives the models of NT_TEST_ORGANISATION, the
//       first as the default; without it, there is no Coordinator. With
//       NT_TEST_KEPT, chats as the Coordinator gives them with their
//       messages, somebody is signed in, with two workspaces, and
//       organisationChat… read and delete these. organisationFileText reads
//       every document but one whose name begins with "bad"; nodeFileText
//       does the same for this computer, and "long" is half of what fits;
//     - chatInvoke answers for the Coordinator's agents;
//     - nodeChatStream and coordinatorChatStream send 'chat-text' events and
//       resolves with the whole answer. Call n sends NT_TEST_STREAMS[n]; a
//       piece { r } is thinking, { step } what the model looked at (#645). Nothing goes out by itself: the test calls
//       __chatSend(k) for the next k pieces and __chatEnd() to finish the
//       answer, so it can look at the page at any point of an answer;
//     - chatStop ends the stream, which then resolves as stopped with
//       the text so far.
//   Every call is recorded, so the test can check what the page sent.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const { contextBridge } = require('electron');

const STREAMS = JSON.parse(process.env.NT_TEST_STREAMS || '[]');
const calls = [];
const record = (name, args) => calls.push({ name, args: JSON.parse(JSON.stringify(args)) });
const listeners = new Set();
let answers = 0;
let open = null; // the answer being written: { id, pieces, sent, thought, resolve }

const empty = () => Promise.resolve({ success: true, data: [], models: [], items: [], containers: [] });
const api = {};
for (const name of JSON.parse(process.env.NT_API_NAMES || '[]')) api[name] = empty;

// known.gguf thinks unless it is told not to; other.gguf can't be told.
const THINKING = { 'known.gguf': 'on' };
const MODELS = JSON.parse(process.env.NT_TEST_MODELS || '["small.gguf"]');
let staysHere = false;
api.newChatsHere = (here) => { record('newChatsHere', [here]); staysHere = here; return Promise.resolve({ success: true }); };
api.nodeModelAdmission = () => Promise.resolve({ success: true, loaded: MODELS[0] || null, processorOnly: process.env.NT_TEST_PROCESSOR_ONLY === '1', newChatsHere: staysHere,
    models: MODELS.map((id) => ({ id, badge: 'green', name: id === 'known.gguf' ? 'Known 4B' : undefined, thinking: THINKING[id], tools: id === 'known.gguf',
        vision: eyes === 'done', pictures: id === 'known.gguf' && eyes !== 'done' ? { entry: 'known:pictures', filename: 'mmproj-known.gguf', name: 'Known 4B, for pictures', repo: null, size: 672423616, sites: ['huggingface'] } : null })) });
// What known.gguf needs to look at pictures (#933): __chatEyes(state) says how far its download is, 'done' is the end.
let eyes = '';
api.nodeDownloads = () => Promise.resolve({ success: true, freeBytes: -1, downloads: eyes ? [{ id: '0000000000000001', filename: 'mmproj-known.gguf', name: 'Known 4B, for pictures', state: eyes, downloaded_bytes: 250, total_bytes: 1000, site: 'huggingface' }] : [] });
api.nodeCatalogDownload = (id, site) => { record('nodeCatalogDownload', [id, site]); eyes = 'running'; return Promise.resolve({ success: true, data: { id: '0000000000000001', filename: 'mmproj-known.gguf', downloaded_bytes: 0, total_bytes: 1000 } }); };
api.isPlatformSetup = () => Promise.resolve(false);
const policy = { enrolled: process.env.NT_TEST_ENROLLED === '1', unload_after_minutes: 60, temperature_limit: 85, away_after_minutes: 15, stay_awake: true, answer_others: true, chats: { delete_days: 0, set_by_organisation: false, unsaved_allowed: true } };
// The folders that the model may look into (#645). Adding takes the next of NT_TEST_FOLDERS, as if the person chose it; none left is Cancel.
const toChoose = JSON.parse(process.env.NT_TEST_FOLDERS || '[]');
const agent = { available: true, why: '', changes: { available: true, why: '' }, code: { available: true, why: '' }, folders: [] };
const agentNow = (more) => Promise.resolve({ success: true, data: JSON.parse(JSON.stringify(agent)), ...more });
api.nodeAgentGet = () => agentNow();
api.nodeAgentAdd = () => {
    record('nodeAgentAdd', []);
    if (!toChoose.length) return agentNow({ cancelled: true });
    const path = toChoose.shift();
    agent.folders.push({ name: path.split('/').pop(), path, changes: false });
    return agentNow();
};
api.nodeAgentRemove = (path) => { record('nodeAgentRemove', [path]); agent.folders = agent.folders.filter((f) => f.path !== path); return agentNow(); };
api.nodeAgentChanges = (path, on) => { record('nodeAgentChanges', [path, on]); agent.folders.find((f) => f.path === path).changes = on; return agentNow(); };
// The documents (#647). Adding takes the next of NT_TEST_DOCUMENTS: { add: [names], failed }; none left is Cancel. __chatDocuments({ ... }) changes what the NODE says.
const documentsToAdd = JSON.parse(process.env.NT_TEST_DOCUMENTS || '[]');
const documents = { available: true, why: '', kinds: ['.docx'], limits: {}, documents: [], meaning: { state: 'absent', bytes: 309855456, waiting_passages: 3 } };
const documentsNow = (more) => Promise.resolve({ success: true, data: JSON.parse(JSON.stringify(documents)), ...more });
api.nodeDocuments = () => documentsNow();
api.nodeDocumentsAdd = () => {
    record('nodeDocumentsAdd', []);
    const next = documentsToAdd.shift();
    if (!next) return documentsNow({ cancelled: true });
    for (const name of next.add) documents.documents.unshift({ id: String(documents.documents.length + 1).padStart(32, '0'), name, size: 41234, passages: 3, added_at: '2026-12-30T10:00:00Z' });
    return documentsNow({ added: next.add.length, failed: next.failed || [] });
};
api.nodeDocumentRemove = (id) => { record('nodeDocumentRemove', [id]); documents.documents = documents.documents.filter((d) => d.id !== id); return Promise.resolve({ success: true }); };
api.nodeMeaningGet = (site) => { record('nodeMeaningGet', [site]); documents.meaning.state = 'downloading'; documents.meaning.downloaded_bytes = 154927728; return documentsNow(); };
api.nodeMeaningRemove = () => { record('nodeMeaningRemove', []); documents.meaning.state = 'absent'; return documentsNow(); };
api.nodeDocumentPassage = (id, number) => {
    record('nodeDocumentPassage', [id, number]);
    const d = documents.documents.find((x) => x.id === id);
    return Promise.resolve(d ? { success: true, data: { document: id, name: d.name, passage: number, heading: 'Notice', text: process.env.NT_TEST_PASSAGE } } : { success: false, status: 404, error: 'there is no such document' });
};
// The programs with tools (#646): what the NODE would say. __chatPrograms(list) changes them.
let programs = [];
api.nodePrograms = () => Promise.resolve({ success: true, data: { servers: JSON.parse(JSON.stringify(programs)) } });
for (const name of ['Put', 'Remove', 'Check', 'Approve', 'Use']) {
    api[`nodeProgram${name}`] = (...args) => {
        record(`nodeProgram${name}`, args);
        const p = programs.find((x) => x.name === args[0]);
        if (name === 'Put') programs.push({ name: args[0], command: args[1].command, args: args[1].args, settings: Object.keys(args[1].settings), program: args[1].command, elsewhere: [], on: true, state: 'program', digest: 'program-1', running: false, tools: [] });
        if (name === 'Remove') programs = programs.filter((x) => x !== p);
        if (name === 'Approve' && p.state === 'program') Object.assign(p, { state: 'tools', digest: 'tools-1', running: true, tools: JSON.parse(process.env.NT_TEST_TOOLS || '[]') });
        else if (name === 'Approve') { p.state = 'ready'; for (const t of p.tools) t.use = 'ask'; }
        if (name === 'Use' && typeof args[1].on === 'boolean') Object.assign(p, { on: args[1].on, state: args[1].on ? 'ready' : 'off' });
        if (name === 'Use' && args[1].tools) for (const t of p.tools) t.use = args[1].tools[t.name] || t.use;
        return Promise.resolve({ success: true, data: p });
    };
}
// What the organisation connected (#829). __chatConnected(answer) changes it.
let connected = { success: true, tools: [] };
api.connectedTools = () => Promise.resolve(connected);
// The changes that wait for a yes or no (questions.js).
let askThem = () => {};
api.onNodeQuestions = (f) => { askThem = f; return () => {}; };
api.nodeQuestions = () => Promise.resolve({ success: true, questions: [] });
api.nodeQuestionAnswer = (id, allow) => { record('nodeQuestionAnswer', [id, allow]); return Promise.resolve(id.startsWith('f') ? { success: false, status: 404 } : { success: true }); };
api.nodeAgentCalls = () => Promise.resolve({ success: true, data: { calls: [{ at: '2026-12-30T10:00:00Z', caller: 'launcher', tool: 'read_file', decision: 'allowed' }, { at: '2026-12-30T09:00:00Z', caller: '0123456789abcdef', tool: 'search_files', decision: 'refused: x' }] } });
// What /health of the NODE says; only a computer that belongs to an organisation has answers_others (#611).
api.nodeStatus = () => Promise.resolve({ success: true, data: policy.enrolled ? { coordinator: { answers: true }, answers_others: { state: 'waiting', answered: 12 } } : {} });
api.nodePolicyGet = () => Promise.resolve({ success: true, data: policy });
api.nodePolicySet = (body) => { record('nodePolicySet', [body]); if ('chat_delete_days' in body) policy.chats.delete_days = body.chat_delete_days; else Object.assign(policy, body); return Promise.resolve({ success: true, data: policy }); };
// Which languages are checked, and a word that the person added (#411).
api.spellingGet = () => Promise.resolve({ success: true, bySystem: false, languages: [{ id: 'en-GB', name: 'English (UK)', on: true }, { id: 'nl', name: 'Nederlands', on: false }], words: ['Nettrades'] });
for (const name of ['spellingSet', 'spellingForget']) api[name] = (what) => { record(name, [what]); return Promise.resolve({ success: true }); };
api.chatInvoke = (body) => { record('chatInvoke', [body]); return Promise.resolve({ success: true, reply: 'From the **Coordinator**.', active_track: 'rpc', intent: 'general' }); };
api.onChatText = (cb) => { listeners.add(cb); return () => listeners.delete(cb); };
for (const name of ['nodeChatStream', 'coordinatorChatStream']) {
    api[name] = (id, body) => {
        record(name, [id, body]);
        return new Promise((resolve) => { open = { id, pieces: [...(STREAMS[answers++] || [])], sent: '', thought: '', resolve }; });
    };
}
const organisation = JSON.parse(process.env.NT_TEST_ORGANISATION || '[]');
const kept = process.env.NT_TEST_KEPT ? JSON.parse(process.env.NT_TEST_KEPT) : null;
const WORKSPACES = [{ id: 'wsp_home', name: 'Home' }, { id: 'wsp_lab', name: 'Lab <b>1</b>' }];
api.organisationFileText = (name, bytes) => { record('organisationFileText', [name, bytes.byteLength]); return Promise.resolve(name.startsWith('bad') ? { success: false, error: 'there is no text in it. Is it a scan?' } : { success: true, text: `[Page 1]\n${name}`, note: 'no text on page 2' }); };
api.nodeFileText = (name, bytes) => { record('nodeFileText', [name, bytes.byteLength]); return Promise.resolve(name.startsWith('bad') ? { success: false, error: 'only PDF, office documents and text files can be read' } : { success: true, text: name.startsWith('long') ? 'x'.repeat(600000) : `in ${name}` }); };
api.coordinatorModels = (workspace) => {
    record('coordinatorModels', [workspace]);
    if (!organisation.length) return Promise.resolve({ success: false, error: 'no Coordinator' });
    return Promise.resolve({ success: true, models: [...organisation], standard: organisation[0], signedIn: !!kept, workspaces: kept ? WORKSPACES : [], workspace: kept ? workspace || 'wsp_home' : '' });
};
if (kept) {
    const listed = ({ messages, ...c }) => c;
    const rule = (people_delete) => ({ people_delete, keep_days: 0, delete_days: 90 });
    api.organisationChats = (before) => { record('organisationChats', [before]); return Promise.resolve({ success: true, chats: before ? [] : kept.map(listed), next: '', rules: [{ workspace_id: 'wsp_home', models: rule('list'), agents: rule('no') }] }); };
    api.organisationChatsSearch = (text) => { record('organisationChatsSearch', [text]); return Promise.resolve({ success: true, chats: kept.filter((c) => JSON.stringify(c.messages).includes(text)).map((c) => ({ ...listed(c), excerpt: `… ${text} …` })) }); };
    api.organisationChat = (id) => { const c = kept.find((x) => x.id === id); return Promise.resolve(c ? { success: true, chat: listed(c), messages: c.messages, earlier: false } : { success: false, status: 404, error: 'no such conversation' }); };
    api.organisationChatFiles = (id, number) => { record('organisationChatFiles', [id, number]); const m = (kept.find((x) => x.id === id) || { messages: [] }).messages.find((x) => x.number === number); return Promise.resolve(m ? { success: true, files: m.inFiles } : { success: false, error: 'no such message' }); };
    api.organisationChatDelete = (id) => { record('organisationChatDelete', [id]); kept.splice(kept.findIndex((x) => x.id === id), 1); return Promise.resolve({ success: true }); };
}
function end(result) {
    const a = open;
    open = null;
    a.resolve({ ...result, content: a.sent, reasoning: a.thought });
}
api.chatStop = (id) => {
    record('chatStop', [id]);
    const found = !!open && open.id === id;
    if (found) end({ success: false, stopped: true, error: 'stopped' });
    return Promise.resolve({ success: found });
};

const saved = new Map(JSON.parse(process.env.NT_TEST_SAVED || '[]').map((c) => [c.id, c]));
let refusal = null;
const stored = (name, does) => {
    api[name] = async (...args) => {
        record(name, args);
        if (refusal) return refusal;
        return does(...args) || { success: false, status: 404, data: { error: { message: 'there is no such conversation' } } };
    };
};
const about = ({ messages, ...c }) => ({ delete: 'yes', ...c });
const kinds = { yes: 'deleted', kept: 'kept', no: 'refused' };
const drop = (c) => { const how = c.delete || 'yes'; if (how !== 'no') saved.delete(c.id); return kinds[how]; };
const ok = (data) => ({ success: true, status: 200, data });
stored('nodeConversations', ({ before, limit }) => ok({ conversations: [...saved.values()].filter((c) => !before || c.changed_at < before)
    .sort((a, b) => (a.changed_at < b.changed_at ? 1 : -1)).slice(0, limit).map(about) }));
stored('nodeConversation', (id) => saved.has(id) && ok({ conversation: about(saved.get(id)), messages: saved.get(id).messages }));
stored('nodeConversationSave', (id, { title, from, messages, instructions }) => {
    const c = saved.get(id) || (from === 0 && { id, title, own: true, created_at: new Date().toISOString(), messages: [] });
    if (!c) return null;
    Object.assign(c, { title: title || c.title, changed_at: new Date().toISOString(), messages: [...c.messages.slice(0, from), ...messages] });
    if (instructions) c.instructions = instructions.text ? instructions : undefined; // both empty: none any more
    saved.set(id, c);
    return ok({ conversation: about(c) });
});
stored('nodeConversationDelete', (id) => {
    if (!saved.has(id)) return null;
    const how = drop(saved.get(id));
    if (how === 'refused') return { success: false, status: 403, data: { error: { message: 'your organisation keeps this conversation' } } };
    return ok(how === 'kept' ? { kept: true } : null);
});
stored('nodeConversationsDelete', () => {
    const counts = { deleted: 0, kept: 0, refused: 0 };
    for (const c of [...saved.values()]) counts[drop(c)] += 1;
    return ok(counts);
});

// The instructions that a person saved (#296), as the NODE keeps them.
const presets = new Map();
const noText = { success: false, status: 422, data: { error: { message: 'instructions need a name and a text' } } };
stored('nodePresets', () => ok({ presets: [...presets.values()].sort((a, b) => a.name.localeCompare(b.name)) }));
stored('nodePresetSave', (id, { name, text }) => {
    if (!name.trim() || !text.trim()) return noText;
    presets.set(id, { id, name: name.trim(), text: text.trim(), changed_at: new Date().toISOString() });
    return ok({ preset: presets.get(id) });
});
stored('nodePresetDelete', (id) => presets.delete(id) && ok(null));

contextBridge.exposeInMainWorld('api', api);
contextBridge.exposeInMainWorld('__chatSaved', () => [...saved.values()]);
contextBridge.exposeInMainWorld('__questions', (all) => askThem(all));
contextBridge.exposeInMainWorld('__chatDocuments', (more) => { Object.assign(documents, more); });
contextBridge.exposeInMainWorld('__chatPrograms', (all) => { programs = all; });
contextBridge.exposeInMainWorld('__chatConnected', (answer) => { connected = answer; });
contextBridge.exposeInMainWorld('__chatAgent', (more) => { Object.assign(agent, more); });
contextBridge.exposeInMainWorld('__chatPolicy', (more) => { Object.assign(policy, more); });
contextBridge.exposeInMainWorld('__chatEyes', (state) => { eyes = state; });
contextBridge.exposeInMainWorld('__chatLost', (id) => saved.delete(id));
contextBridge.exposeInMainWorld('__chatRefuse', (answer) => { refusal = answer; });
contextBridge.exposeInMainWorld('__chatCalls', () => calls.slice());
contextBridge.exposeInMainWorld('__chatSend', (count) => {
    for (const p of open.pieces.splice(0, count)) {
        if (p.step) { for (const cb of listeners) cb({ id: open.id, step: p.step }); continue; }
        const text = typeof p === 'string' ? p : '';
        const reasoning = typeof p === 'string' ? '' : p.r;
        open.sent += text;
        open.thought += reasoning;
        for (const cb of listeners) cb({ id: open.id, text, reasoning });
    }
});
contextBridge.exposeInMainWorld('__chatEnd', (result) => end({ success: true, finishReason: 'stop', ...result }));
