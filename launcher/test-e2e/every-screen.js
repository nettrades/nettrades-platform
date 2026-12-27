// =============================================================================
// FILE: launcher/test-e2e/every-screen.js
// PURPOSE:
//   Every screen of the Launcher, in three worlds (every-screen-stub-preload.js:
//   a computer that looks after a Coordinator, one with nothing on it yet, and
//   one where nothing answers), light and dark, in the usual window and in the
//   smallest one. The list of screens is the menu's own, so a new screen is
//   looked at here without a change. On each:
//     - it has a heading, and none of its scripts failed
//     - no text is an answer that was not understood ("undefined", "NaN")
//     - nothing is cut off at the side
//     - every button and field has a name, and no id is there twice
//     - every text stands out from what is behind it, as WCAG 2.2 AA asks
//   SHOTS=<folder> also saves a picture of each.
//   Run: npm run test:every-screen
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { nativeTheme } = require('electron');
const { app, open, finish, wait } = require('./screen');

const SIZES = [[1280, 840], [760, 560]]; // the second is the smallest that main/window.js allows
const { SHOTS } = process.env;

/** Runs in the page: what is wrong with the screen that is shown. */
function faults() {
    const wrong = [];
    const screen = document.querySelector('.tab-content.active');
    const shown = (el) => el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    const say = (el) => `<${el.tagName.toLowerCase()} class="${el.className}"> ${(el.textContent || '').trim().slice(0, 40)}`;
    if (!screen || !shown(screen) || !screen.innerText.trim()) return ['nothing is shown'];
    if (!screen.querySelector('h1, h2')) wrong.push('no heading');
    const bad = /undefined|\[object |\bNaN\b|\bnull\b|Invalid Date/.exec(document.body.innerText);
    if (bad) wrong.push(`it says "${document.body.innerText.slice(Math.max(0, bad.index - 40), bad.index + 40)}"`);

    if (document.documentElement.scrollWidth > innerWidth) wrong.push(`${document.documentElement.scrollWidth - innerWidth} px wider than the window`);
    const scrolls = (el) => { for (let e = el; e && e !== document.body; e = e.parentElement) if (/auto|scroll/.test(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth && e.matches('pre, .table-scroll, .tabs, textarea, input')) return true; return false; };
    const all = [...document.querySelectorAll('body *')].filter(shown);
    for (const el of all) {
        const box = el.getBoundingClientRect();
        if (box.width > 1 && box.right > innerWidth + 1 && !scrolls(el)) { wrong.push(`cut off at the side: ${say(el)}`); break; }
    }

    const ids = all.map((el) => el.id).filter(Boolean);
    for (const id of new Set(ids.filter((id, i) => ids.indexOf(id) !== i))) wrong.push(`the id ${id} is there twice`);
    for (const el of all.filter((e) => e.matches('button, a, input, select, textarea, [role=button], [role=tab], [role=option]'))) {
        const name = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') || (el.labels && [...el.labels].map((l) => l.textContent).join('')) || el.textContent || el.title;
        if (!name.trim()) wrong.push(`no name: ${el.outerHTML.slice(0, 120)}`);
    }

    // Contrast. The canvas turns every way of writing a colour into numbers.
    const pen = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true });
    const known = new Map();
    const rgba = (colour) => {
        if (!known.has(colour)) {
            pen.clearRect(0, 0, 1, 1); pen.fillStyle = colour; pen.fillRect(0, 0, 1, 1);
            const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data;
            known.set(colour, [r, g, b, a / 255]);
        }
        return known.get(colour);
    };
    const over = (top, below) => [0, 1, 2].map((i) => top[i] * top[3] + below[i] * (1 - top[3]));
    const behind = (el) => {
        const layers = [];
        for (let e = el; e; e = e.parentElement) {
            const style = getComputedStyle(e);
            if (style.backgroundImage !== 'none') return null; // a picture or a gradient: for the eye
            const colour = rgba(style.backgroundColor);
            if (colour[3] > 0) layers.push(colour);
            if (colour[3] === 1) break;
        }
        return layers.reverse().reduce((below, top) => over(top, below), [255, 255, 255]);
    };
    const light = (c) => { const [r, g, b] = c.map((v) => { const x = v / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
    for (const el of all) {
        if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) || el.closest(':disabled, [aria-disabled=true]')) continue;
        const style = getComputedStyle(el);
        const back = behind(el);
        if (!back) continue;
        let faded = 1;
        for (let e = el; e; e = e.parentElement) faded *= Number(getComputedStyle(e).opacity);
        const ink = rgba(style.color);
        const [a, b] = [light(over([...ink.slice(0, 3), ink[3] * faded], back)), light(back)].sort((x, y) => y - x);
        const ratio = (a + 0.05) / (b + 0.05);
        const size = parseFloat(style.fontSize);
        const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
        if (ratio < (large ? 3 : 4.5)) wrong.push(`contrast ${ratio.toFixed(2)}: ${say(el)}`);
    }
    return [...new Set(wrong)];
}

/** The page in one world, and a way to look at one of its screens. */
async function enter(world) {
    const failed = [];
    const page = await open('every-screen-stub-preload.js', {
        args: [`--world=${world}`],
        prepare: (win) => win.webContents.on('console-message', (e) => { if (e.level === 'error' || e.level === 'warning') failed.push(e.message); }),
    });
    // Nothing is on its way from one colour to another when they are read.
    await page.win.webContents.insertCSS('*, *::before, *::after { transition: none !important; animation: none !important; }');
    /** Until what the page asked for has been answered and drawn. */
    const calm = async () => {
        for (let last = '', now = null; now !== last;) { last = now; await wait(60); now = await page.js('testCalls().length + document.body.innerHTML.length'); }
    };
    const see = async (id) => {
        failed.length = 0;
        await page.js(`switchTab(${JSON.stringify(id)}); 0;`);
        await calm();
        return [...await page.js(`(${faults})()`), ...failed];
    };
    return { ...page, world, see, places: await page.js('PLACES.map((p) => p.id)') };
}

app.whenReady().then(async () => {
    const pages = await Promise.all(['full', 'new', 'down'].map(enter));
    const found = {};
    let looked = 0;
    if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
    for (const [width, height] of SIZES) {
        for (const theme of ['light', 'dark']) {
            nativeTheme.themeSource = theme;
            await Promise.all(pages.map(async ({ world, win, until, see, places }) => {
                win.setContentSize(width, height);
                await until('the size and the colours of the window', `innerWidth === ${width} && (document.documentElement.dataset.theme || 'dark') === '${theme}'`);
                for (const id of places) {
                    const wrong = await see(id);
                    looked += 1;
                    if (wrong.length) found[`${id}, ${world}, ${theme}, ${width}x${height}`] = wrong.slice(0, 5);
                    if (SHOTS) fs.writeFileSync(path.join(SHOTS, `${id}-${world}-${theme}-${width}.png`), (await win.webContents.capturePage()).toPNG());
                }
            }));
        }
    }
    finish({
        'nothing is wrong on any screen': Object.keys(found).length === 0,
        'the menu leads to every screen': pages.every((p) => p.places.length > 20) && looked === 4 * pages.reduce((sum, p) => sum + p.places.length, 0),
        'the page keeps to its Content Security Policy': pages.every((p) => p.violations.length === 0),
    }, { looked, found });
});
