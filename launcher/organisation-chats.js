// =============================================================================
// FILE: launcher/organisation-chats.js
// PURPOSE:
//   Chats of the person who is signed in, with their organisation's models and
//   agents (#620). The Coordinator keeps them (src/core/conversations.py), so
//   the person goes on with them here or in a browser, on any computer.
//
//   ASKING. A question says which conversation it belongs to and which message
//   it follows, and holds only what is new: the Coordinator has the rest, and
//   the model is asked exactly what is kept there.
//
//     - a chat that isn't there yet is made with its first question;
//     - one that began on this computer is brought there first, as it is. The
//       page asks the person before that (page/organisation-chats.js);
//     - the same question again, or another one in its place, is one more
//       version beside it. Nothing at the Coordinator is replaced.
//
//   Every answer comes back with the numbers of the question and the answer,
//   also one that broke off, so the next question follows the right one.
//
//   It has no Electron imports. deps is what coordinator-api.js takes, with
//   the session of the person who is signed in.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const http = require('node:http');
const https = require('node:https');
const coordinatorApi = require('./coordinator-api');
const { readChat } = require('./chat-stream');
const questionFiles = require('./question-files');

// The Coordinator itself gives up on a model that writes nothing for two
// minutes, and says so. The agents ask several times before they answer.
const PATIENCE_MS = 150_000;
const AGENTS_MS = 600_000;
const PAGE = 50;
const MOST_PAGES = 20; // of a hundred messages each, when a chat is opened
const MOST_BROUGHT = 2000; // the Coordinator takes this many at once

const isChat = (id) => typeof id === 'string' && /^cnv_[0-9A-Z]{26}$/.test(id);
const isWorkspace = (id) => typeof id === 'string' && /^wsp_[0-9A-Z]{26}$/.test(id);
const failed = (r) => ({ success: false, status: r.status, error: r.error });
const NO_CHAT = { success: false, error: 'this is not one of your chats' };

/** The same, asked for one of the person's workspaces. */
const inWorkspace = (deps, workspace) => (isWorkspace(workspace) ? { ...deps, headers: { 'X-NETTRADES-Workspace': workspace } } : deps);

const about = (c) => ({ id: c.conversation_id, workspace: c.workspace_id, title: String(c.title || ''), changed_at: c.changed_at, agents: !!c.agents });

/** The person's workspaces, and the one that counts when they choose none. */
async function workspaces(deps) {
    const r = await coordinatorApi.call(deps, 'GET', '/identity/me');
    if (!r.ok) return failed(r);
    const { workspace_names: names = {}, default_workspace_id: standard } = r.data || {};
    const list = Object.entries(names).filter(([id]) => isWorkspace(id)).map(([id, name]) => ({ id, name: String(name) }));
    return { success: true, workspaces: list, workspace: list.some((w) => w.id === standard) ? standard : (list[0] || {}).id || '' };
}

/** A page of the person's chats, the last one first. The first page brings the organisation's rules for them. */
async function list(deps, before) {
    const place = typeof before === 'string' && before ? `&before=${encodeURIComponent(before)}` : '';
    const [r, rules] = await Promise.all([
        coordinatorApi.call(deps, 'GET', `/conversations?limit=${PAGE}${place}`),
        place ? null : coordinatorApi.call(deps, 'GET', '/conversations/rules'),
    ]);
    if (!r.ok) return failed(r);
    if (rules && !rules.ok) return failed(rules);
    return { success: true, chats: r.data.conversations.map(about), next: r.data.next || '', ...(rules && { rules: rules.data.workspaces }) };
}

/** The person's chats that have all these words. */
async function search(deps, text) {
    const r = await coordinatorApi.call(deps, 'GET', `/conversations/search?text=${encodeURIComponent(String(text).slice(0, 1000))}`);
    return r.ok ? { success: true, chats: r.data.found.map((c) => ({ ...about(c), excerpt: String(c.excerpt || '') })) } : failed(r);
}

/** A whole chat, as the person sees it. earlier: it has still older messages than these. */
async function read(deps, id) {
    if (!isChat(id)) return NO_CHAT;
    let messages = [];
    let last;
    for (let n = 0; n < MOST_PAGES; n += 1) {
        const before = messages.length ? `?before=${messages[0].number}` : '';
        const r = await coordinatorApi.call(deps, 'GET', `/conversations/${id}${before}`);
        if (!r.ok) return failed(r);
        last = r.data;
        messages = [...last.messages, ...messages];
        if (!last.earlier || !last.messages.length) break;
    }
    return { success: true, chat: about(last), messages, earlier: !!last.earlier };
}

async function remove(deps, id) {
    if (!isChat(id)) return NO_CHAT;
    const r = await coordinatorApi.call(deps, 'DELETE', `/conversations/${id}`);
    return r.ok ? { success: true } : failed(r);
}

/**
 * What to send for the last message, a question. messages: the chat up to it,
 * each { role, content, files, number }; those without a number aren't at the
 * Coordinator. { parent, question: '' when it is answered again }.
 */
function follows(messages) {
    const last = messages[messages.length - 1];
    if (last.number) return { parent: last.number, question: '' };
    const before = messages.slice(0, -1).filter((m) => m.number).pop();
    return { parent: before ? before.number : 0, question: last.content };
}

/**
 * A chat that nobody keeps, as a model takes it. A question that got no answer
 * is joined with the next one, because many models refuse two messages in a
 * row from the same side.
 */
function joined(messages) {
    const partsOf = (content) => (typeof content === 'string' ? [{ type: 'text', text: content }] : content);
    const out = [];
    for (const m of messages) {
        const content = questionFiles.contentOf(m);
        const last = out[out.length - 1];
        if (!last || last.role !== m.role) out.push({ role: m.role, content });
        else if (typeof last.content === 'string' && typeof content === 'string') last.content += `\n\n${content}`;
        else last.content = [...partsOf(last.content), ...partsOf(content)];
    }
    return out;
}

/** Makes the chat at the Coordinator, with what was said in it before. The messages get their numbers. */
async function begin(deps, chat, messages) {
    const earlier = messages.slice(0, -1);
    if (earlier.length > MOST_BROUGHT) return { ok: false, error: `This chat has more than ${MOST_BROUGHT} messages, too many to go on with it at your organisation.` };
    const r = earlier.length
        ? await coordinatorApi.call(deps, 'POST', '/conversations/upload', {
            title: chat.title || 'New chat', created_at: chat.begun || new Date().toISOString(),
            // An uploaded chat has only text. A question that got no answer yet can have files.
            messages: earlier.map((m) => ({ role: m.role, content: questionFiles.asText(m) })),
        })
        : await coordinatorApi.call(deps, 'POST', '/conversations', {});
    if (!r.ok) return r;
    earlier.forEach((m, i) => { m.number = i + 1; });
    return { ok: true, id: r.data.conversation_id, workspace: r.data.workspace_id };
}

/** What is in the files of a question of this chat, to ask it again in other words. */
const files = (deps, id, number) => (isChat(id) && Number.isInteger(number) ? questionFiles.ofQuestion(deps, id, number) : NO_CHAT);

/** The numbers of the last question and answer, when a failure came without them. question: its words, or null for one that is answered again. */
async function numbers(deps, id, question) {
    const r = await coordinatorApi.call(deps, 'GET', `/conversations/${id}?limit=2`);
    const [asked, answered] = (r.ok && r.data.messages) || [];
    return answered && answered.role === 'assistant' && asked.role === 'user' && (question === null || asked.content === question)
        ? { question: asked.number, answer: answered.number } : null;
}

/** One question to a model, whose answer comes as it is written. */
async function fromAModel(deps, { model, temperature, messages, nettrades }, how) {
    const url = new URL(`${deps.baseUrl}/v1/chat/completions`);
    const body = { messages, ...(model && { model }), ...(Number.isFinite(temperature) && { temperature }), nettrades: { answered_by: true, ...nettrades } };
    const send = async (again) => {
        let who;
        try { who = await coordinatorApi.whoHeaders(deps, again); } catch (e) { return { success: false, error: e.message, content: '', reasoning: '' }; }
        return readChat({
            ...how, who: 'the Coordinator', needsEnd: true, firstMs: PATIENCE_MS, idleMs: PATIENCE_MS,
            impl: url.protocol === 'https:' ? https : http,
            to: { host: url.hostname.replace(/^\[|\]$/g, ''), port: url.port || undefined, path: url.pathname },
            headers: { ...who, ...deps.headers }, body,
        });
    };
    const r = await send(false);
    // A token that was refused: nothing was asked yet, so once more with a new one.
    return deps.session && r.status === 401 ? send(true) : r;
}

/** One question to the agents, who give their answer as a whole. */
async function fromTheAgents(deps, { messages, nettrades }, how) {
    const r = await coordinatorApi.call({ ...deps, waitMs: AGENTS_MS, signal: how.signal }, 'POST', '/runs', { messages, ...(nettrades && { nettrades }) });
    if (how.signal && how.signal.aborted) return { success: false, stopped: true, error: 'stopped', content: '', reasoning: '' };
    // The agents take much less at once than a model does.
    const error = r.status === 413 ? 'this is too long for the agents. Choose a model, or ask with less in the files' : r.error;
    if (!r.ok) return { success: false, status: r.status, error, content: '', reasoning: '' };
    const [said] = r.data.messages || [];
    return { success: true, finishReason: 'stop', content: String((said && said.content) || ''), reasoning: '', by: { agents: true }, conversation: (r.data.nettrades || {}).conversation };
}

/**
 * Asks the last message of a chat.
 *
 *   asked  { model, agents, temperature, messages, chat }. chat is { id,
 *          workspace, title, begun }, without an id for one that isn't at the
 *          Coordinator yet; null for a chat that nobody keeps
 *   how    { signal, onText, onReasoning }, as readChat takes them
 *
 * Resolves with what readChat gives, and chat: { id, workspace, question,
 * answer, kept, brought }. brought: how many earlier messages went there now;
 * they have the numbers 1, 2 and so on.
 */
async function ask(deps, { model, agents, temperature, messages, chat }, how = {}) {
    const from = agents ? fromTheAgents : fromAModel;
    const said = (Array.isArray(messages) ? messages : [])
        .filter((m) => m && ['user', 'assistant'].includes(m.role) && typeof m.content === 'string')
        .map(({ role, content, files, number }) => {
            const added = role === 'user' ? questionFiles.usable(files) : [];
            return { role, content, ...(added.length && { files: added }), ...(Number.isInteger(number) && number > 0 && { number }) };
        })
        // Of one that the Coordinator has, its number is enough: what is in its files is there.
        .filter((m) => m.content || m.files || m.number);
    const no = (error, more) => ({ success: false, error, content: '', reasoning: '', ...more });
    if (!said.length || said[said.length - 1].role !== 'user') return no('there is no question');
    const at = inWorkspace(deps, chat ? chat.workspace : '');
    if (!chat) return from(at, { model, temperature, messages: joined(said) }, how);

    let place = { id: chat.id, workspace: chat.workspace };
    let brought = 0;
    if (!chat.id) {
        const made = await begin(at, chat, said);
        if (!made.ok) return no(made.error, { status: made.status });
        place = { id: made.id, workspace: made.workspace };
        brought = said.length - 1;
    } else if (!isChat(chat.id)) return no(NO_CHAT.error);
    if (how.signal && how.signal.aborted) return no('stopped', { stopped: true, chat: { ...place, brought } });

    const { parent, question } = follows(said);
    const last = said[said.length - 1];
    const names = last.number ? [] : (last.files || []).map((f) => f.name);
    const there = inWorkspace(deps, place.workspace);
    const { conversation, ...r } = await from(there, {
        model, temperature, messages: last.number ? [] : [{ role: 'user', content: questionFiles.contentOf(last) }],
        nettrades: { conversation: { id: place.id, parent, ...(names.length && { files: names }) } },
    }, how);
    const found = conversation || await numbers(there, place.id, last.number ? null : question);
    return { ...r, chat: { ...place, brought, ...(found && { question: found.question, answer: found.answer, kept: found.kept }) } };
}

module.exports = { workspaces, list, search, read, remove, files, ask, follows, inWorkspace };
