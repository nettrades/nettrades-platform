// =============================================================================
// FILE: launcher/page/chat-attachments.js
// PURPOSE:
//   Files and pictures that go with a question (#620, #296): chosen with a button, dropped on the chat, or pasted. chat-view.js puts
//   the parts on the screen; ../question-files.js says how they are sent.
//
//   WHAT IS READ WHERE. Only what the person adds is read, when they add it.
//     - A picture is drawn again here, at most 2048 points wide and high. That
//       is as much as a model looks at, and what a camera writes beside the
//       picture, such as the place, isn't in it any more.
//     - For the organisation, text is taken as it is, and other documents are
//       opened by the Coordinator's document reader.
//     - For a model on this computer, the NODE reads all of them, so nothing
//       leaves it. In an organisation the NODE knows whether that is allowed.
//     - A model on this computer looks at pictures when its second file for that
//       is here (#933). When it isn't, the picture waits, and the person is asked
//       whether to download it.
//   Nothing is kept until the question is sent.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, ask, reason, showToast, modelStore, ModelsView */
/* exported ChatAttachments */

const ChatAttachments = (() => {
    const MOST = 50;
    const LARGEST = 100 * 1024 * 1024; // the Coordinator's own limit is usually lower, and it says so
    const DOCUMENT = /\.(pdf|docx|xlsx|pptx|odt|ods|odp)$/i;

    // Where files can go: what reads them, whether pictures are taken, and how
    // many letters go with one question. No model on a computer holds more.
    //   side   the longest side of a picture, in points
    //   png    letters of its address: a larger one is a photo that was saved as PNG
    //   seen   letters of all pictures of a question
    const PLACES = Object.freeze({
        here: { read: 'nodeFileText', all: true, pictures: true, letters: 1000000, side: 1280, png: 1.5 * 1024 * 1024, seen: 10 * 1024 * 1024 },
        organisation: { read: 'organisationFileText', all: false, pictures: true, letters: Infinity, side: 2048, png: 6 * 1024 * 1024, seen: Infinity },
    });

    /** The place for a model on this computer. */
    const here = (model) => ({ ...PLACES.here, model });

    let files = [];    // what goes with the next question
    let reading = 0;   // how many are being read
    let ui = null;

    async function picture(file, place) {
        let drawn;
        try { drawn = await createImageBitmap(file); } catch (_) { throw new Error('this kind of picture can\'t be read. PNG and JPEG always work'); }
        const scale = Math.min(1, place.side / Math.max(drawn.width, drawn.height));
        const canvas = h('canvas', { width: Math.max(1, Math.round(drawn.width * scale)), height: Math.max(1, Math.round(drawn.height * scale)) });
        const on = canvas.getContext('2d');
        const png = () => { on.clearRect(0, 0, canvas.width, canvas.height); on.drawImage(drawn, 0, 0, canvas.width, canvas.height); return canvas.toDataURL('image/png'); };
        // Letters stay sharp in a PNG. A photo is much smaller as a JPEG, which has no see-through parts.
        const sharp = file.type === 'image/png' && png();
        if (sharp && sharp.length <= place.png) return sharp;
        on.fillStyle = '#fff';
        on.fillRect(0, 0, canvas.width, canvas.height);
        on.drawImage(drawn, 0, 0, canvas.width, canvas.height);
        return canvas.toDataURL('image/jpeg', 0.9);
    }

    /** One file as a question takes it. Throws, with the reason in words, when a model couldn't read it. */
    async function read(file) {
        const { name } = file;
        const place = ui.place();
        if (!place) throw new Error('what you chose above takes no files');
        if (file.size > LARGEST) throw new Error('it is larger than 100 MB');
        if (file.type.startsWith('image/')) {
            const dataUrl = await picture(file, place);
            if (files.reduce((sum, f) => sum + (f.dataUrl || '').length, dataUrl.length) > place.seen) throw new Error('these are more pictures than go with one question');
            return { name, dataUrl };
        }
        const bytes = await file.arrayBuffer();
        if (place.all || DOCUMENT.test(name)) {
            const r = await ask(place.read, name, bytes);
            if (!r.success) throw new Error(reason(r));
            if (letters() + r.text.length > place.letters) throw new Error(`${files.length ? 'with the other files ' : ''}it is more than a model can read at once`);
            return { name, text: r.text, note: r.note };
        }
        let text = '';
        try { text = new TextDecoder('utf-8', { fatal: true }).decode(bytes); } catch (_) { /* it isn't text */ }
        if (text.includes('\0') || (!text && bytes.byteLength)) throw new Error('only pictures, PDF, office documents and text files can be read');
        if (!text.trim()) throw new Error('it is empty');
        return { name, text };
    }

    const letters = () => files.reduce((sum, f) => sum + (f.text || '').length, 0);

    /** What is missing for pictures, and the download of it. */
    function eyes({ name, pictures }) {
        if (!pictures) return `${name || 'This model'} can't look at pictures. Choose another model, or remove them.`;
        const { is, job, error } = modelStore.progressOf(pictures.filename);
        const size = ModelsView.sizeText(pictures.size);
        if (is === 'running' || is === 'starting') {
            const far = job && job.total_bytes > 0 ? ` ${Math.floor((100 * job.downloaded_bytes) / job.total_bytes)} %` : '';
            return `${name} gets what it needs for pictures…${far} You can send as soon as it is here.`;
        }
        return [is === 'failed' || error ? `The download failed: ${error || 'unknown error'} ` : `${name} can look at pictures after one more download (${size}). It works without the internet then. `,
            is === 'paused' ? h('button', { type: 'button', class: 'btn-plain', click: () => modelStore.resume(job) }, 'Go on')
                : h('button', { type: 'button', class: 'btn-plain', click: () => modelStore.download(pictures) }, `Download ${size}`)];
    }

    /** Why what was added can't go to what is chosen now, or ''. */
    function wrong() {
        const place = ui.place();
        if (!files.length) return '';
        if (!place) return 'What you chose above takes no files. Choose a model, or remove them.';
        if (place.model && !place.model.vision && files.some((f) => f.dataUrl)) return eyes(place.model);
        return letters() > place.letters ? 'This is more than a model on this computer can read at once. Remove some.' : '';
    }

    async function add(chosen) {
        const some = [...chosen].slice(0, MOST - files.length);
        if (some.length < chosen.length) showToast(`At most ${MOST} files go with one question.`, 'warning');
        for (const file of some) {
            reading += 1;
            draw();
            try {
                const { note, ...it } = await read(file);
                files.push(it);
                if (note) showToast(`${file.name}: ${note}.`, 'warning', 9000);
            } catch (e) {
                showToast(`❌ ${file.name} can't be used: ${e.message}`, 'error', 9000);
            }
            reading -= 1;
        }
        draw();
    }

    const chip = (f) => h('li', {},
        f.dataUrl ? h('img', { src: f.dataUrl, alt: '' }) : '📄 ', h('span', {}, f.name),
        h('button', { type: 'button', title: 'Remove', 'aria-label': `Remove ${f.name}`, click: () => { files = files.filter((x) => x !== f); draw(); ui.input.focus(); } }, '✕'));

    function draw() {
        if (!ui) return;
        ui.button.hidden = !ui.place();
        const why = wrong();
        fill(ui.chips, files.map(chip), reading > 0 && h('li', { role: 'status' }, 'Reading…'),
            why && h('li', { class: 'warn' }, why));
        ui.chips.hidden = !files.length && !reading;
    }

    /**
     * The button, and the list of what was added. place(): one of PLACES for
     * the chosen model, or null when it takes no files. input: the message box,
     * whose pasted pictures are taken; area: where files can be dropped.
     */
    function control(place, input, area) {
        const pick = h('input', { type: 'file', multiple: true, hidden: true, id: 'chat-attach-files', change: () => { const chosen = [...pick.files]; pick.value = ''; add(chosen); } });
        const button = h('button', { type: 'button', id: 'chat-attach', title: 'Add files or pictures. You can also drop them on the chat, or paste a picture', 'aria-label': 'Add files or pictures', click: () => pick.click() }, '📎');
        const chips = h('ul', { class: 'chat-attached', 'aria-label': 'Files that go with this message' });
        ui = { place, input, button, chips };
        const dropped = (e) => [...((e.dataTransfer && e.dataTransfer.files) || [])];
        const brings = (e) => place() && e.dataTransfer && [...e.dataTransfer.types].includes('Files');
        area.addEventListener('dragover', (e) => { if (brings(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
        area.addEventListener('drop', (e) => { if (brings(e)) { e.preventDefault(); add(dropped(e)); } });
        input.addEventListener('paste', (e) => {
            // A text program puts a picture of the text beside it: the text counts then.
            const pasted = [...e.clipboardData.files];
            if (!place() || !pasted.length || e.clipboardData.types.includes('text/plain')) return;
            e.preventDefault();
            add(pasted);
        });
        draw();
        return {
            button, chips, pick, draw,
            /** What goes with the question now, or null when it can't be sent yet. */
            ready: () => (reading || wrong() ? null : files),
            set: (given) => { files = [...given]; draw(); },
        };
    }

    /** The line under a question that has files. */
    const line = (added) => `With: ${added.map((f) => f.name).join(', ')}`;

    return { control, line, here, PLACES };
})();
