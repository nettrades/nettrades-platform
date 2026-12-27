'use strict';
// Checking spelling without the internet (#411): the languages, and the menu.
const test = require('node:test');
const assert = require('node:assert');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');
const spelling = require('../spelling');
const { unpack, checkDictionaries } = require('../build-scripts/fetch-dictionaries');

const FILES = ['README.txt', 'SOURCE', 'en-GB-10-2.bdic', 'en-GB-oxendict-10-2.bdic', 'en-US-10-2.bdic', 'fr-FR-3-0.bdic', 'nl-NL-3-0.bdic'];

test('a language is offered only when its own dictionary is there', () => {
    assert.deepStrictEqual(spelling.available(FILES).map((l) => l.id), ['en-GB', 'en-US', 'fr', 'nl']);
    assert.deepStrictEqual(spelling.available(['en-GB-oxendict-10-2.bdic', 'en-US-10-2.bdic.new']), []);
});

test('before a person chose, the first language of the computer is checked, or none', () => {
    const at = (...languages) => spelling.chosen(undefined, languages, FILES);
    assert.deepStrictEqual(at('en-US', 'en-GB'), ['en-US']);
    assert.deepStrictEqual(at('fr-CA'), ['fr']);
    assert.deepStrictEqual(at('en-NZ'), ['en-GB']);
    assert.deepStrictEqual(at('de-DE', 'en-GB'), [], 'every German word would be marked');
    assert.deepStrictEqual(at(), []);
    assert.deepStrictEqual(spelling.chosen(undefined, ['en-GB'], []), []);
});

test('what the person chose counts, also none, and only with a dictionary', () => {
    assert.deepStrictEqual(spelling.chosen([], ['en-GB'], FILES), []);
    assert.deepStrictEqual(spelling.chosen(['nl', 'en-AU', 'en-GB'], ['fr'], FILES), ['en-GB', 'nl']);
    assert.ok(spelling.validChoice([], FILES));
    assert.ok(spelling.validChoice(['fr', 'nl'], FILES));
    for (const wrong of [['de'], ['en-AU'], ['fr', 'fr'], ['../x'], 'fr', null, [1]]) assert.ok(!spelling.validChoice(wrong, FILES), String(wrong));
});

test('only one word can be taken away', () => {
    assert.ok(spelling.validWord('NETTRADES'));
    for (const wrong of ['', 'two words', 'a\nb', 'x'.repeat(101), 7, null]) assert.ok(!spelling.validWord(wrong), String(wrong));
});

test('the menu corrects a wrong word, and learns it', () => {
    const done = [];
    const does = { correct: (w) => done.push(`correct ${w}`), learn: (w) => done.push(`learn ${w}`) };
    const menu = spelling.menuFor({ isEditable: true, misspelledWord: 'recieve', dictionarySuggestions: ['receive', 'relieve'], editFlags: { canPaste: true } }, does);
    menu.find((i) => i.label === 'receive').click();
    menu.find((i) => i.label === 'Add to your words').click();
    assert.deepStrictEqual(done, ['correct receive', 'learn recieve']);
    assert.strictEqual(menu.find((i) => i.role === 'paste').enabled, true);
    assert.strictEqual(menu.find((i) => i.role === 'cut').enabled, false);
    const unknown = spelling.menuFor({ isEditable: true, misspelledWord: 'xqzt', dictionarySuggestions: [] }, does);
    assert.deepStrictEqual(unknown[0], { label: 'No suggestions', enabled: false });
});

test('outside a field there is a menu only for text that is marked', () => {
    assert.deepStrictEqual(spelling.menuFor({ isEditable: false, selectionText: ' ' }, {}), []);
    assert.deepStrictEqual(spelling.menuFor({ isEditable: false, selectionText: 'some text' }, {}), [{ role: 'copy' }]);
});

/** A zip archive with these files, every second one compressed. */
function zip(files) {
    const parts = [];
    const index = [];
    let at = 0;
    Object.entries(files).forEach(([name, text], i) => {
        const raw = Buffer.from(text);
        const data = i % 2 ? zlib.deflateRawSync(raw) : raw;
        const local = Buffer.alloc(30);
        local.write('PK\x03\x04', 'latin1'); local.writeUInt16LE(name.length, 26);
        const entry = Buffer.alloc(46);
        entry.write('PK\x01\x02', 'latin1'); entry.writeUInt16LE(i % 2 ? 8 : 0, 10); entry.writeUInt32LE(data.length, 20);
        entry.writeUInt16LE(name.length, 28); entry.writeUInt32LE(at, 42);
        parts.push(local, Buffer.from(name), data);
        index.push(entry, Buffer.from(name));
        at += 30 + name.length + data.length;
    });
    const end = Buffer.alloc(22);
    end.write('PK\x05\x06', 'latin1'); end.writeUInt16LE(index.length / 2, 10); end.writeUInt32LE(at, 16);
    return Buffer.concat([...parts, ...index, end]);
}

test('a package gets our dictionaries, only them, and only from the right archive', () => {
    const folder = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'nt-words-')), 'dictionaries');
    const ours = Object.fromEntries(spelling.LANGUAGES.map((l) => [`${l.file}-3-0.bdic`, `BDic ${l.id}`]));
    const archive = zip({ 'COPYING': 'x', 'tr-TR-4-0.bdic': 'BDic tr', ...ours });
    const sha256 = crypto.createHash('sha256').update(archive).digest('hex');
    try {
        assert.strictEqual(checkDictionaries(folder).length, spelling.LANGUAGES.length);
        assert.throws(() => unpack(archive, folder, '0'.repeat(64)), /is not the file of this Electron release/);
        assert.ok(!fs.existsSync(folder), 'nothing is written before it is checked');
        unpack(archive, folder, sha256);
        assert.deepStrictEqual(fs.readdirSync(folder).sort(), ['SOURCE', ...Object.keys(ours)].sort());
        for (const [name, text] of Object.entries(ours)) assert.strictEqual(fs.readFileSync(path.join(folder, name), 'utf8'), text);
        assert.deepStrictEqual(checkDictionaries(folder), []);
        fs.writeFileSync(path.join(folder, 'nl-NL-3-0.bdic'), '');
        assert.deepStrictEqual(checkDictionaries(folder), ['no dictionary for nl']);
    } finally {
        fs.rmSync(path.dirname(folder), { recursive: true, force: true });
    }
});
