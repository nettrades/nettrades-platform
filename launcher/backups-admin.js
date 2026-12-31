// =============================================================================
// FILE: launcher/backups-admin.js
// PURPOSE:
//   The backups of the Coordinator (#636, src/core/routes/backups.py): the last
//   one, the next one, a backup now, and another place where each one is kept as
//   well; and whether there is a good recovery kit (#240, src/core/key_files.py),
//   without which they can't be opened on another computer. For the Launcher's Organisation and the Coordinator's admin console:
//     BackupsAdmin.panel({ call })
//   It looks as the connections do (connections-admin.css). The image of the web
//   pages holds a copy of this file and dom.js.
//
//   A program on the server does the work and comes for an order once a minute
//   (scripts/backup-console.py). What is typed in to sign in to a place is
//   encrypted for the server at once. No answer ever holds it.
//
//   Restoring isn't here. It replaces everybody's data and stops the
//   Coordinator, so a person does it on the server. The panel names the command.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */

(function (root) {
    'use strict';

    const LOOK_AGAIN = 5000; // ms, while the server is waited for
    // A page that nobody uses stops asking, so the person is signed out in time.
    const LOOK_FOR = 15 * 60 * 1000;
    const SHOWN = 10;
    const DAY = 24 * 3600 * 1000;

    // The kinds of places: [name, example, what the name and the secret are called].
    const KINDS = {
        folder: ['A folder on the server, such as a network drive', '/mnt/backup/nettrades'],
        rest: ['A backup server (restic REST server)', 'rest:https://SERVER/nettrades', 'User name', 'Password for it'],
        s3: ['S3 storage, your own or a provider\'s', 's3:https://SERVER/BUCKET', 'Access key', 'Secret key'],
        sftp: ['A computer with SSH (SFTP)', 'sftp:nettrades@backup.example.org:/srv/backups'],
        b2: ['Backblaze B2', 'b2:nettrades-backups:coordinator', 'Key ID', 'Application key'],
    };

    // What the server found, for a person (Failed in scripts/backup-console.py).
    const WHY = {
        wrong_password: 'The backups there were made with another backup password. Enter that one.',
        needs_password: 'There are backups at this place already. Enter their backup password, or choose another place.',
        full: 'The place is full. Make room there or choose another one.',
        refused: 'The place refused the sign-in. Check the name and the secret, and whether they may write there.',
        away: 'The place doesn\'t answer. Check the address, and whether the server may reach it.',
        certificate: 'The server doesn\'t trust the certificate of this place. If it is from your own certificate authority, add that one on the server with update-ca-certificates.',
        busy: 'Another backup is being written to this place. Try again when it is done.',
        nothing_there: 'There is no such place. Check the address. A storage bucket has to be there already.',
        no_folder: 'The server has no such folder. If it is a network drive, it isn\'t connected.',
        inside: 'This folder belongs to the installation. Choose one on another disk or computer.',
        not_the_same: 'The place gave back something else than was written there. Don\'t use it.',
        no_restic: 'The program restic isn\'t on the server. Install it there: sudo apt install restic',
        unreadable: 'The server couldn\'t read what you entered. Enter it again.',
        backup_failed: 'The backup didn\'t work.',
    };

    /** Why it was not done, for a person. */
    function failure(r) {
        const said = r.data && typeof r.data.detail === 'string' ? r.data.detail : r.error || `HTTP ${r.status}`;
        return r.status === 404 && said === 'Not Found' ? 'This Coordinator is too old for this. Update it first.' : said;
    }

    const kindOf = (place) => (place.startsWith('/') ? 'folder' : place.split(':', 1)[0]);
    const time = (at) => new Date(at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
    const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`);

    /** How things are: { sign, title, text, look: whether somebody has to do something }. */
    function state(data, now = Date.now()) {
        const { report } = data;
        if (!data.server) return { sign: '🧰', look: true, title: 'The server hasn\'t said anything about its backups yet', text: 'It does so within a minute after an installation or an update. If it doesn\'t, look at the server: “systemctl status nettrades-backup-console.timer”.' };
        if (data.silent) return { sign: '⚠️', look: true, title: 'The server doesn\'t say anything about its backups any more', text: `Last on ${time(data.reported_at)}. Look at the server: “systemctl status nettrades-backup-console.timer”.` };
        if (report.running && report.running.what === 'run') return { sign: '⏳', look: false, title: 'A backup is being made', text: `Since ${time(report.running.since)}. The Coordinator goes on working.` };
        const last = report.backups[0];
        if (!last) return { sign: '⚠️', look: true, title: 'There is no backup yet', text: report.next_at ? `The first one is made on ${time(report.next_at)}, or now.` : 'Make one now. None is made by itself: the server has no timer for it.' };
        const old = now - Date.parse(last.at) > 1.5 * DAY;
        const next = report.next_at ? `The next one is made on ${time(report.next_at)}.` : 'None is made by itself: the server has no timer for it.';
        return {
            sign: old || !report.next_at ? '⚠️' : '✅', look: old || !report.next_at,
            title: `Last backup: ${time(last.at)}, ${size(last.bytes)}`,
            text: `${old ? 'That is more than a day ago. ' : 'It was read again after it was written, and is complete. '}${next}`,
        };
    }

    /** What the last order did: [text, whether it failed]. */
    function said(result) {
        if (result.ok) {
            return [{
                test: `${result.place} works: a small file was written there, read and removed.`,
                use: `Every backup is sent to ${result.place} as well from now on. The server's settings have changed, so make a new recovery kit.`,
                forget: 'No more backups are sent away. Those that are there stay there.',
                run: 'The backup is made.',
            }[result.what], false];
        }
        const detail = result.detail ? ` (${result.detail})` : '';
        return [`${result.place ? `${result.place}: ` : ''}${WHY[result.code] || 'It didn\'t work.'}${detail}`, true];
    }

    /** The recovery kit: [text, whether somebody has to do something]. */
    function kit({ state: how, last_kit_at: made, keys_changed_at: changed }) {
        if (how === 'none') return ['There is no recovery kit yet. If the server is lost, its backups can\'t be opened without one.', true];
        if (how === 'outdated') return [`The last recovery kit is from ${time(made)}. The key files changed after it, on ${time(changed)}, so it is out of date.`, true];
        return [`The last recovery kit is from ${time(made)}. It holds the key files as they are.`, false];
    }

    const button = (text, click, look = 'secondary') => h('button', { type: 'button', class: `btn btn-${look}`, click }, text);
    const field = (label, input, hint) => h('label', { class: 'connections-field' }, h('span', {}, label), input, hint && h('small', {}, hint));
    const input = (more) => h('input', { type: 'text', autocomplete: 'off', spellcheck: false, ...more });

    function panel({ call }) {
        let has = null;
        let waiting = null; // the timer, while the server is waited for
        let until = 0; // when the waiting ends
        let draft = null; // the form for a place, until the place is used
        let seen = ''; // the result that was shown already
        const inside = h('div', { class: 'backups-inside' });
        const place = h('div', {});
        const list = h('div', {});
        const keys = h('div', { id: 'recovery-kit', class: 'backups-inside', role: 'status' });
        const status = h('p', { class: 'connections-status', role: 'status' });
        const say = (text, bad = false) => {
            status.className = `connections-status${bad ? ' failed' : ''}`;
            status.textContent = text;
        };

        /** Gives the server an order. '' or what is wrong. */
        async function order(body) {
            const r = await call('POST', '/backups/orders', body);
            if (!r.ok) return failure(r);
            until = Date.now() + LOOK_FOR;
            say('');
            take(r.data);
            return '';
        }

        async function press(body) {
            const wrong = await order(body);
            if (wrong) say(`Not done: ${wrong}`, true);
        }

        async function cancel() {
            const r = await call('DELETE', '/backups/orders');
            if (r.ok) take(r.data); else await refresh();
            say(r.ok ? 'Taken back.' : `Not done: ${failure(r)}`, !r.ok);
        }

        function enter() {
            const now = has.report.place;
            const kind = h('select', { change: () => fit(true) }, Object.entries(KINDS).map(([value, [name]]) => h('option', { value, selected: now !== null && kindOf(now) === value }, name)));
            const address = input({ required: true, maxlength: 250, value: now || '' });
            const user = input({ maxlength: 128 });
            const secret = input({ type: 'password', autocomplete: 'new-password', maxlength: 128 });
            const password = input({ type: 'password', autocomplete: 'new-password', maxlength: 128 });
            const own = h('input', { type: 'checkbox', checked: has.own === true });
            const signIn = h('div', { class: 'backups-inside' });
            const wrong = h('p', { class: 'connections-status failed', role: 'status' });
            function fit(changed) {
                const [, example, userName, secretName] = KINDS[kind.value];
                address.placeholder = example;
                if (changed) address.value = '';
                user.value = '';
                secret.value = '';
                signIn.replaceChildren(...(userName ? [field(userName, user), field(secretName, secret)]
                    : kind.value === 'sftp' ? [h('p', { class: 'connections-hint' }, 'The server signs in with its own SSH key. Add that key there, and connect once by hand, so that the server knows the other computer.')] : []));
            }
            const send = async (what, el) => {
                wrong.textContent = '';
                if (!el.reportValidity()) return;
                const body = { what, place: address.value.trim(), own: own.checked };
                for (const [name, box] of [['user', user], ['secret', secret], ['password', password]]) if (box.value) body[name] = box.value;
                const why = await order(body);
                wrong.textContent = why && `Not done: ${why}`;
            };
            const form = h('form', { class: 'connections-form', submit: (e) => { e.preventDefault(); return send('use', form); } },
                field('What it is', kind),
                field('Address', address),
                signIn,
                h('label', { class: 'backups-tick' }, own, h('span', {}, 'It is on our own computers', h('small', {}, 'In the mode 100% Sovereign AI, backups go only there.'))),
                h('details', {}, h('summary', {}, 'There are NETTRADES backups at this place already'),
                    field('Their backup password', password, 'It is BACKUP_PASSWORD in the .env of the server that made them, and in its recovery kit. Without it, a new password is made.')),
                h('div', { class: 'connections-buttons' }, h('button', { type: 'submit', class: 'btn btn-primary' }, 'Test and use it'), button('Only test it', () => send('test', form)), button('Cancel', () => { draft = null; show(); })),
                wrong);
            fit(false);
            say('');
            draft = form;
            show();
            kind.focus();
        }

        function forget() {
            place.replaceChildren(h('form', { class: 'connections-form', submit: (e) => { e.preventDefault(); return press({ what: 'forget' }); } },
                h('p', {}, h('strong', {}, 'Send no more backups there?'), ' If the server is lost, its own backups are lost with it.'),
                h('div', { class: 'connections-buttons' }, button('Go back', show), h('button', { type: 'submit', class: 'btn btn-danger' }, 'Send no more'))));
            place.querySelector('button').focus();
        }

        function placePart(busy) {
            const { report } = has;
            const may = has.may_change && !busy;
            if (!report.place) {
                return h('div', { class: 'connections-row' },
                    h('span', {}, 'Backups are only on the server itself. If it is lost, they are lost too.'),
                    may && button('Choose a second place', enter, 'primary'));
            }
            return h('div', { class: 'connections-row' },
                h('span', {}, h('strong', {}, report.place),
                    h('small', {}, report.uploaded_at ? `Last sent on ${time(report.uploaded_at)}` : 'Nothing was sent there yet. The next backup is.'),
                    !report.uploads && h('small', { class: 'failed' }, 'Nothing is sent there now: the mode is 100% Sovereign AI, and this place isn\'t on your own computers.')),
                may && h('span', { class: 'connections-buttons' }, button('Test it', () => press({ what: 'test', place: report.place, own: has.own === true })), button('Another place', enter), button('Send no more', forget)));
        }

        function listPart() {
            const { report } = has;
            if (!report.backups.length) return [];
            return [
                h('h4', {}, 'Backups on the server'),
                h('ul', { class: 'connections-list' }, report.backups.slice(0, SHOWN).map((b) => h('li', {}, h('span', {}, time(b.at)), h('small', {}, ` ${size(b.bytes)}${b.encrypted ? ', encrypted' : ''} · ${b.name}`)))),
                report.backups.length > SHOWN && h('p', { class: 'connections-hint' }, `And ${report.backups.length - SHOWN} older ones.`),
                h('p', { class: 'connections-hint' }, `They are in ${report.folder}. ${size(report.free_bytes)} are free there.`),
                h('details', {}, h('summary', {}, 'Go back to a backup'),
                    h('p', { class: 'connections-hint' }, 'This replaces everything that people did since then, and the Coordinator stops for a while. So it is done on the server:'),
                    h('code', {}, `./scripts/restore.sh ${report.folder}/${report.backups[0].name}`)),
            ].filter(Boolean);
        }

        function show() {
            const { sign, title, text, look } = state(has);
            const { report, asked } = has;
            const busy = Boolean(asked || (report && report.running));
            const doing = { test: 'A place is being tested', use: 'A place is being tested, and used if it works', forget: 'Sending backups away ends', run: 'A backup is made' };
            const parts = [h('div', { class: 'connections-row' }, h('span', {}, h('strong', { class: look ? 'connections-look' : '' }, `${sign} ${title}`), h('small', {}, text)),
                has.server && has.may_change && !busy && button('Back up now', () => press({ what: 'run' }), 'primary'))];
            if (asked) {
                parts.push(h('div', { class: 'connections-row' }, h('span', {}, `⏳ ${doing[asked.what]}. Asked for by ${asked.by}. ${report.running ? 'The server is doing it.' : 'The server comes for it within a minute.'}`),
                    has.may_change && !report.running && button('Take it back', cancel)));
            }
            inside.replaceChildren(...parts);
            if (has.server) {
                place.replaceChildren(h('h4', {}, 'A second place'), draft && !busy ? draft : placePart(busy));
                list.replaceChildren(...listPart());
            }
        }

        function take(data) {
            const first = has === null;
            has = data;
            clearTimeout(waiting);
            const news = data.result && data.result.id !== seen ? data.result : null;
            seen = data.result ? data.result.id : '';
            if (news && news.ok && news.what === 'use') draft = null; // else what was typed stays
            if (news && !first && news.ok) loadKit(); // the kit may be out of date now
            if (news && !first) say(...said(news));
            show();
            if (Date.now() < until && (data.asked || !data.server || (data.report && data.report.running))) {
                waiting = setTimeout(() => { if (box.offsetParent) load(); }, LOOK_AGAIN);
            }
        }

        async function load() {
            const r = await call('GET', '/backups');
            if (r.ok) take(r.data);
            else inside.replaceChildren(h('p', { class: 'failed' }, failure(r)));
        }

        async function loadKit() {
            const r = await call('GET', '/recovery-kit');
            const line = (text, look) => h('p', { class: look ? 'connections-look' : '' }, `${look ? '⚠️' : '✅'} ${text}`);
            if (!r.ok) {
                keys.replaceChildren(h('p', { class: 'failed' }, `Whether there is a recovery kit can't be said now: ${failure(r)}`));
                return;
            }
            const [text, look] = kit(r.data);
            keys.replaceChildren(line(text, look),
                ...(look ? [h('p', { class: 'connections-hint' }, 'Make a new one on the server, in the NETTRADES folder. Keep it apart from the server and its backups, and the passphrase apart from both:'),
                    h('code', {}, './scripts/recovery-kit.sh create')] : []),
                h('p', { class: 'connections-hint' }, 'The guide is in the same folder: ', h('code', {}, 'docs/developer/backup-and-restore.md')));
        }

        async function refresh() {
            until = Date.now() + LOOK_FOR;
            say('');
            await Promise.all([load(), loadKit()]);
        }

        const box = h('section', { class: 'connections-admin backups-admin card' },
            h('h3', {}, 'Backups'),
            h('p', { class: 'connections-hint' }, 'Every night the server saves the databases, the files and the settings. Models aren\'t saved: they can be downloaded again.'),
            inside, place, list, status,
            h('h4', {}, 'Recovery kit'),
            h('p', { class: 'connections-hint' }, 'A backup holds no keys. To start again on another computer you also need a recovery kit: one encrypted file with the key files.'),
            keys);
        box.refresh = refresh;
        return box;
    }

    const api = { KINDS, WHY, kindOf, kit, panel, said, state };
    root.BackupsAdmin = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
