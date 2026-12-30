// =============================================================================
// FILE: launcher/page/documents.js
// PURPOSE:
//   Settings, Documents (#647): what the person added for a model on this
//   computer. "Use my documents" above the chat, and under an answer the
//   passages that it comes from; each opens what the document says there.
//   "Find by meaning too" gets the model that does it, when the person wants.
//
//   The text of a document is shown as plain text, letters that a screen
//   doesn't show are written out.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, action, empty, problem, ask, askFirst, reason, showToast, openDialog, closeDialog, page, rows, setting, meter, downloadPrefs, DownloadSites, switchTab, TextChanges, AgentView */
/* exported Documents */

const Documents = (() => {
    const { reveal, revealName } = TextChanges;

    const sizeText = (n) => (n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} kB` : `${(n / 1e6).toFixed(1)} MB`);

    /** Lets the person choose files. Says what became of them; the answer has the list as it is then. */
    async function add() {
        const r = await ask('nodeDocumentsAdd');
        if (!r.success) { showToast(`Not added: ${reason(r)}`, 'error', 9000); return r; }
        if (r.cancelled) return r;
        const { added = 0, failed = [] } = r;
        if (added) showToast(`Added ${added} ${added === 1 ? 'document' : 'documents'}`, 'success');
        if (failed.length) {
            openDialog([h('h2', {}, failed.length === 1 ? 'One document wasn\'t added' : `${failed.length} documents weren't added`),
                h('ul', { class: 'plain', id: 'documents-failed' }, failed.map((f) => h('li', {}, h('strong', {}, revealName(f.name)), `: ${f.why}`))),
                h('div', { class: 'buttons' }, h('button', { type: 'button', class: 'btn btn-primary', autofocus: '', click: closeDialog }, 'OK'))], { label: 'Documents that weren\'t added' });
        }
        return r;
    }

    const LOOK_MS = 2000;

    /** The line for the search by meaning (#647). It follows a download, and how many documents are still to be read. */
    function byMeaning(first) {
        const box = h('div', { id: 'documents-meaning' });
        let busy = false;
        const press = (text, what, kind, attrs) => action(text, async () => {
            const r = await what();
            if (!r) return;
            if (!r.success) showToast(`Not possible: ${reason(r)}`, 'error', 9000);
            await look();
        }, kind, attrs);
        const get = (site, failed) => press(failed ? `Try ${DownloadSites.siteLabel(site)}` : `Get it from ${DownloadSites.siteLabel(site)}`, () => ask('nodeMeaningGet', site), '', { 'data-site': site });
        const stop = (text) => press(text, () => ask('nodeMeaningRemove'));
        const remove = () => press('Remove', async () => await askFirst('Stop finding by meaning?', 'The model is deleted, and what it made of your documents. They are found by their words only.', 'Remove it', 'btn-danger') && ask('nodeMeaningRemove'), '', { 'aria-label': 'Remove the search by meaning' });
        const what = 'Finds a passage that uses other words than your question, or is in another language.';
        function line(m, site) {
            if (m.state === 'downloading') {
                const percent = 100 * (m.downloaded_bytes || 0) / m.bytes;
                return setting('Find by meaning too', `Downloading: ${sizeText(m.downloaded_bytes || 0)} of ${sizeText(m.bytes)}.`, h('div', { class: 'buttons' }, meter(percent, 'Downloading the model that finds by meaning'), stop('Stop')));
            }
            if (m.state === 'ready') {
                return setting('Find by meaning too', m.waiting_passages > 0
                    ? `Your documents are being read for it: ${m.waiting_passages.toLocaleString()} ${m.waiting_passages === 1 ? 'passage is' : 'passages are'} left. Until then, they are found by their words.`
                    : `On. ${what}`, remove());
            }
            const other = site === 'huggingface' ? 'modelscope' : 'huggingface';
            return setting('Find by meaning too', `${m.why ? `The download ended: ${m.why}. ` : ''}${what} It needs a small model (${sizeText(m.bytes)}), which then works on this computer without the internet.`,
                h('div', { class: 'buttons' }, get(site, false), m.why && get(other, true)));
        }
        async function draw(m) {
            const { preferred } = await downloadPrefs();
            busy = m.state === 'downloading' || (m.state === 'ready' && m.waiting_passages > 0);
            const had = box.contains(document.activeElement);
            fill(box, rows(line(m, preferred)));
            if (had) box.querySelector('button').focus(); // the keyboard stays here
        }
        async function look() {
            const r = await ask('nodeDocuments');
            if (r.success && r.data.meaning) await draw(r.data.meaning);
        }
        draw(first);
        const again = setInterval(() => {
            if (!box.isConnected) clearInterval(again);
            else if (busy && !document.hidden) look();
        }, LOOK_MS);
        return box;
    }

    views.documents = page('Documents', 'Contracts, handbooks, notes: a model on this computer can find what is in them, and shows you where. Nothing leaves this computer.', async (again) => {
        const r = await ask('nodeDocuments');
        if (!r.success) return r.status === 404 ? [empty('download', 'This NODE is too old for it', 'Update it first, in Settings, Updates.')] : [problem('The documents can\'t be shown now', reason(r), again)];
        const { documents, available, why, meaning } = r.data;
        const finds = meaning && (available || meaning.state !== 'absent') && byMeaning(meaning);
        const adds = () => available && action('Add documents…', async () => { await add(); await again(); }, 'btn-primary', { id: 'document-add' });
        const not = !available && h('p', { class: 'bad-text' }, `They can't be used now: ${why}.`);
        if (!documents.length) return [not, empty('download', 'No documents yet', 'PDF and Word files, Markdown and other text. Their text is kept encrypted on this computer; the files stay where they are.', adds()), finds];
        return [not, h('div', { class: 'buttons' }, adds()), finds,
            rows(documents.map((d) => h('div', { class: 'row', 'data-document': d.id }, h('div', { class: 'row-what' }, h('strong', {}, revealName(d.name) || 'A document that can\'t be read'),
                h('p', { class: 'muted' }, d.name ? `${sizeText(d.size)}, added ${new Date(d.added_at).toLocaleDateString()}` : 'It was encrypted with another key, or it is damaged. Remove it, and add the file again.')),
            action('Remove', async () => {
                if (!await askFirst(`Remove ${revealName(d.name) || 'this document'}?`, 'A model can\'t find anything in it any more. The file itself stays where it is.', 'Remove it', 'btn-danger')) return;
                const gone = await ask('nodeDocumentRemove', d.id);
                if (!gone.success) showToast(`Not removed: ${reason(gone)}`, 'error', 9000);
                await again();
            }, '', { 'aria-label': `Remove ${d.name}` })))),
            h('p', { class: 'muted' }, 'When a file changes, add it again and remove the old one. A model searches the documents only where you turned on “Use my documents” above the chat.')];
    });

    // ─── In the chat ─────────────────────────────────────────────────────────

    /** The switch above the chat. can(): whether the chosen model is made for this. */
    function control(can) {
        let wanted = false;
        let count = 0;
        const box = h('input', { type: 'checkbox', id: 'chat-documents', change: async () => {
            wanted = box.checked && await some();
            draw();
        } });
        const which = action('', () => switchTab('documents'), 'btn-plain', { title: 'Which documents these are' });
        const el = h('span', { class: 'chat-files' }, h('label', { title: 'The model searches the documents that you added, and shows you where it found something. Nothing leaves this computer.' }, 'Use my documents ', box), which);
        /** Whether there is a document. Asks for one when there is none. */
        async function some() {
            let r = await ask('nodeDocuments');
            if (r.success && r.data.available && !r.data.documents.length) r = await add();
            else if (!r.success || !r.data.available) showToast(`Not possible: ${r.success ? r.data.why : reason(r)}`, 'error', 9000);
            count = r.success && r.data.available ? r.data.documents.length : 0;
            return count > 0;
        }
        function draw() {
            el.hidden = !can();
            box.checked = wanted;
            which.hidden = !wanted;
            which.textContent = `${count} ${count === 1 ? 'document' : 'documents'}`;
        }
        draw();
        return { el, draw, on: () => wanted && Boolean(can()) };
    }

    /** Opens the passage that a source leads to. */
    async function show(s) {
        const r = await ask('nodeDocumentPassage', s.document, s.passage);
        if (!r.success) { showToast(r.status === 404 ? `“${revealName(s.name)}” isn't in your documents any more` : `Not possible: ${reason(r)}`, 'error', 9000); return; }
        openDialog([h('h2', {}, revealName(r.data.name)), h('p', { class: 'muted' }, [r.data.page && `Page ${r.data.page}`, revealName(r.data.heading || '')].filter(Boolean).join(', ')),
            h('div', { class: 'passage-text', tabindex: '0', role: 'region', 'aria-label': 'What the document says there' }, reveal(r.data.text)),
            h('div', { class: 'buttons' }, h('button', { type: 'button', class: 'btn btn-primary', autofocus: '', click: closeDialog }, 'Close'))], { label: `A passage of ${s.name}`, className: 'wide' });
    }

    /** The passages of an answer, under it. */
    function sources(p, { cited, sources: all }) {
        if (p.sources) return;
        p.sources = h('div', { class: 'message-sources' }, h('span', { class: 'muted' }, cited ? 'From your documents:' : 'The model named no source. It was given:'),
            h('ul', {}, all.map((s) => h('li', {}, action(revealName(AgentView.sourceText(s)), () => show(s), 'btn-plain')))));
        p.text.after(p.sources);
    }

    return { control, sources };
})();
