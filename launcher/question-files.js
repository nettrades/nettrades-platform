// =============================================================================
// FILE: launcher/question-files.js
// PURPOSE:
//   The files that go with a question to the organisation (#620): how the
//   Coordinator takes them, what is in a document, and the files of a question
//   that it kept.
//
//   A file is { name, dataUrl } for a picture, { name, text } for anything
//   else, and { name } alone when only the Coordinator has what is in it.
//
//   A document is opened by the Coordinator's document reader, which is shut
//   off from everything else, never by the Launcher: a document from somewhere
//   else can be made to harm the program that opens it. Reading one keeps
//   nothing there; it is kept with the question that it is sent with.
//
//   It has no Electron imports. deps is what coordinator-api.js takes.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const coordinatorApi = require('./coordinator-api');

const MOST = 50; // files with one question, as the Coordinator takes them
const READING_MS = 310_000; // the document reader itself gives up after five minutes
const PICTURE = /^data:image\/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/;

/** The files of a message that have something in them, and nothing else that the page sent. */
function usable(files) {
    return (Array.isArray(files) ? files : [])
        .filter((f) => f && typeof f.name === 'string' && f.name)
        .map(({ name, dataUrl, text }) => ({
            name: name.slice(0, 255),
            ...(typeof dataUrl === 'string' && PICTURE.test(dataUrl) ? { dataUrl } : typeof text === 'string' && text && { text }),
        }))
        .filter((f) => f.dataUrl || f.text)
        .slice(0, MOST);
}

const intro = (name) => `File: ${name}\n`;

/** What a message says, with its files, as the inference API takes it: text, or a list of parts with the files last. */
function contentOf({ content, files = [] }) {
    if (!files.length) return content;
    return [
        ...(content ? [{ type: 'text', text: content }] : []),
        ...files.map((f) => (f.dataUrl ? { type: 'image_url', image_url: { url: f.dataUrl } } : { type: 'text', text: intro(f.name) + f.text })),
    ];
}

/** The same as text only, for a place that takes no files. Of a picture its name is left. */
const asText = ({ content, files = [] }) => [content, ...files.map((f) => (f.text ? intro(f.name) + f.text : `(picture: ${f.name})`))].filter(Boolean).join('\n\n');

const pages = (numbers) => numbers.slice(0, 10).join(', ') + (numbers.length > 10 ? ' and others' : '');

/**
 * The text of a document, with its pages and headings, so that an answer can
 * say where something is. { success, text, note }; note says what isn't in it.
 */
async function read(deps, name, bytes) {
    if (typeof name !== 'string' || !name || !(bytes instanceof Uint8Array || bytes instanceof ArrayBuffer)) return { success: false, error: 'this is not a file' };
    const r = await coordinatorApi.call({ ...deps, waitMs: READING_MS }, 'POST', `/documents/read?name=${encodeURIComponent(name.slice(-255))}`, new Uint8Array(bytes));
    if (!r.ok) return { success: false, status: r.status, error: r.error };
    const { media_type: kind = '', parts = [], without_text: empty = [], cut } = r.data || {};
    const where = kind === 'application/pdf' ? 'Page' : kind.includes('presentation') ? 'Slide' : '';
    const text = parts.map((p) => {
        const above = [where && p.page ? `${where} ${p.page}` : '', p.heading].filter(Boolean).join(': ');
        return above ? `[${above}]\n${p.text}` : p.text;
    }).join('\n\n');
    if (!text) return { success: false, error: 'there is no text in it. Is it a scan?' };
    const note = [empty.length && `no text on page ${pages(empty)}`, cut && 'it is too long: the end is missing'].filter(Boolean).join('; ');
    return { success: true, text, note };
}

/** The files of a question that the Coordinator kept, with what is in them. */
async function ofQuestion(deps, conversation, number) {
    const r = await coordinatorApi.call(deps, 'GET', `/conversations/${conversation}/messages/${number}`);
    if (!r.ok) return { success: false, status: r.status, error: r.error };
    const { files: names = [], content } = r.data;
    // They are the last parts of the question, in this order.
    const parts = names.length && Array.isArray(content) ? content.slice(-names.length) : [];
    return { success: true, files: usable(parts.map((p, i) => ({ name: names[i], ...(p.image_url ? { dataUrl: p.image_url.url } : { text: String(p.text || '').slice(intro(names[i]).length) }) }))) };
}

module.exports = { usable, contentOf, asText, read, ofQuestion };
