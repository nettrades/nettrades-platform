// =============================================================================
// FILE: deploy/docker/nettrades-ui/static/bell.js
// PURPOSE:
//   The bell at the top of every page (#272): how many notifications are new,
//   and the list of them. A page only needs <div class="bell" id="bell"> and
//   dom.js. The app passes the requests on (app/bell.py).
//
//   While the page is in view it asks for the number every minute, or as often
//   as the administrator has set. When nobody has used the page since it last
//   asked, it says so (idle=true), and the session isn't renewed for it: a page
//   that is left open doesn't keep anybody signed in.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h */
'use strict';

(function () {
    const place = document.getElementById('bell');
    if (!place) return; // nobody is signed in

    const MOST = 100; // the Coordinator counts no further
    const SIGNS = { warning: '⚠️', critical: '🔴' };
    let used = true; // whether somebody used the page since the last question
    let timer = null;

    async function call(method, path) {
        try {
            const r = await fetch(`/ui/notifications${path}`, { method, keepalive: method === 'POST' });
            return r.ok ? await r.json() : null;
        } catch { return null; }
    }

    const count = h('span', { class: 'bell-count', hidden: 'hidden' });
    const button = h('button', { type: 'button', class: 'bell-button', title: 'Notifications', 'aria-expanded': 'false', 'aria-controls': 'bell-list', click: () => toggle() }, '🔔', count);
    const list = h('section', { class: 'bell-list', id: 'bell-list', 'aria-label': 'Notifications', hidden: 'hidden' });
    place.append(button, list);

    function show(unread) {
        count.hidden = !unread;
        count.textContent = unread >= MOST ? '99+' : String(unread);
        button.setAttribute('aria-label', unread ? `Notifications, ${count.textContent} new` : 'Notifications');
    }

    /** Asks how many are new, and again after the time that the Coordinator names. */
    async function look() {
        clearTimeout(timer);
        if (document.hidden) return; // it looks again when the page is back in view
        const idle = !used;
        used = false;
        const found = await call('GET', `/unread${idle ? '?idle=true' : ''}`);
        // Without an answer the last number stays.
        if (found) show(found.unread);
        clearTimeout(timer);
        timer = setTimeout(look, Math.max(15, found ? found.again_in : 60) * 1000);
    }

    function one(n) {
        const inside = [
            h('strong', {}, SIGNS[n.severity] && `${SIGNS[n.severity]} `, n.title),
            n.body && h('span', {}, n.body),
            h('small', {}, new Date(n.created_at).toLocaleString(), !n.read && ' · new'),
        ];
        const el = h('li', { class: n.read ? '' : 'new' });
        const read = async () => {
            if (n.read) return;
            n.read = true;
            await call('POST', `/${n.notification_id}/read`);
            el.replaceWith(one(n));
            look();
        };
        // The Coordinator allows only links to its own pages.
        el.append(n.link ? h('a', { href: n.link, click: read }, inside) : n.read ? h('div', {}, inside) : h('button', { type: 'button', title: 'Mark as read', click: read }, inside));
        return el;
    }

    async function fill() {
        const found = await call('GET', '?limit=30');
        if (!found) return list.replaceChildren(h('p', {}, 'The notifications can\'t be shown right now.'));
        show(found.unread);
        const all = found.unread > 0 && h('button', { type: 'button', class: 'bell-all', click: async () => { await call('POST', '/read-all'); await fill(); look(); } }, 'Mark all as read');
        return list.replaceChildren(
            h('header', {}, h('strong', {}, 'Notifications'), all),
            found.notifications.length ? h('ul', {}, found.notifications.map(one)) : h('p', {}, 'Nothing yet. You hear here when an expert has answered you, and what else concerns you.'));
    }

    function toggle(open = list.hidden) {
        list.hidden = !open;
        button.setAttribute('aria-expanded', String(open));
        if (open) fill();
    }
    document.addEventListener('click', (e) => { if (!e.composedPath().includes(place)) toggle(false); });
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !list.hidden) { toggle(false); button.focus(); }
    });

    for (const sign of ['pointerdown', 'keydown', 'wheel']) document.addEventListener(sign, () => { used = true; }, { passive: true });
    document.addEventListener('visibilitychange', look);
    look();
})();
