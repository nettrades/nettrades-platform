'use strict';
// The organisation's rules for its NODEs (nodes-admin.js, #616).
const test = require('node:test');
const assert = require('node:assert');
const { alone, consequences, offered, readyNow, stateOf, wrongWith } = require('../nodes-admin');

const [A, B] = ['a'.repeat(64), 'b'.repeat(64)];
const policy = (choice, models = [], formats = {}) => ({
    api_formats: { chat_completions: true, responses: true, messages: false, ...formats }, mode_lapse_seconds: 900, model_source: 'catalogue', own_models: { choice, models }, agent_tools: false, agent_changes: false, agent_servers: [],
});

test('each file is offered once, by the name that the administrator gave it', () => {
    const catalogue = [{ name: 'One', quant: 'Q4', sha256: A }, { name: 'Unchecked', sha256: null }, { name: 'Two', sha256: B }];
    assert.deepStrictEqual(offered(catalogue, []), [{ name: 'One (Q4)', sha256: A }, { name: 'Two', sha256: B }]);
    assert.deepStrictEqual(offered(catalogue, [{ name: 'Ours', sha256: B }]).map((m) => m.name), ['One (Q4)', 'Ours']);
});

test('one model for all needs exactly one', () => {
    assert.match(wrongWith({ choice: 'fixed', models: [] }), /Choose the one model/);
    assert.strictEqual(wrongWith({ choice: 'fixed', models: [{ name: 'One', sha256: A }] }), '');
    assert.strictEqual(wrongWith({ choice: 'listed', models: [] }), '');
});

test('what takes something away from people is said before it is saved', () => {
    const one = [{ name: 'One', sha256: A }];
    assert.deepStrictEqual(consequences(policy('listed', one), policy('any')), []);
    assert.deepStrictEqual(consequences(policy('listed', one), policy('listed', one)), []);
    assert.match(consequences(policy('any'), policy('listed', one))[0], /not chosen here stops/);
    assert.match(consequences(policy('any'), policy('listed'))[0], /no computer answers with a model of its own/);
    const looking = { ...policy('any'), agent_tools: true };
    assert.deepStrictEqual(consequences(policy('any'), looking), []);
    assert.deepStrictEqual(consequences(looking, policy('any')), ['Models stop looking into folders on these computers.']);
    const changing = { ...looking, agent_changes: true };
    assert.deepStrictEqual(consequences(looking, changing), []);
    assert.deepStrictEqual(consequences(changing, looking), ['Models can\'t change files on these computers any more.']);
    const using = { ...looking, agent_servers: [{ command: 'npx', args: ['-y', 'my notes@1'] }] };
    assert.deepStrictEqual(consequences(looking, using), []);
    assert.deepStrictEqual(consequences(using, { ...using, agent_servers: [{ command: 'npx', args: ['-y', 'my notes@2'] }] }), ['Models can\'t use “npx -y "my notes@1"” any more. A program that runs is stopped within a minute.']);
    assert.deepStrictEqual(consequences(policy('any'), policy('any', [], { responses: false })), ['Programs that use OpenAI Responses on these computers get no answer any more.']);
});

test('how many computers are ready to answer for others (#611)', () => {
    const engine = (places, models = ['small']) => [{ kind: 'local', places: 4, models: ['x'] }, { kind: 'computers', places, models }];
    for (const none of [undefined, [], engine(0, [])]) assert.match(readyNow(none), /^None is ready now\./);
    assert.strictEqual(readyNow(engine(1)), 'One is ready or answering now, with small.');
    assert.strictEqual(readyNow(engine(3, ['small', 'big'])), '3 are ready or answering now, with small, big.');
});

// ─── The model that a computer keeps ready (#939) ───
const computer = (more) => ({ is_healthy: true, answers: true, keeps_model: A, standby: 'ready', ...more });

test('the page says how it stands with the model that a computer keeps ready', () => {
    assert.strictEqual(stateOf(computer()), 'Online: ready');
    assert.match(stateOf(computer({ standby: 'no_room' })), /not enough free memory/);
    for (const standby of [null, '', 'something new']) assert.match(stateOf(computer({ standby })), /hasn't said yet/);
    assert.strictEqual(stateOf(computer({ answers: false })), 'Online');
    assert.strictEqual(stateOf(computer({ keeps_model: null, standby: null })), 'Online');
    assert.strictEqual(stateOf(computer({ is_healthy: false })), 'Offline');
});

test('a model that one computer alone keeps ready is named', () => {
    const models = [{ sha256: A, name: 'One' }, { sha256: B, name: 'Two' }];
    assert.deepStrictEqual(alone([computer()], models), ['One']);
    assert.deepStrictEqual(alone([computer(), computer()], models), []);
    assert.deepStrictEqual(alone([computer(), computer({ is_healthy: false })], models), ['One']);
    assert.deepStrictEqual(alone([computer({ standby: 'loading' })], models), []);
});
