'use strict';
// A change in a system of the organisation that the model proposes (#293):
// connected-changes.js and connected-tools.js between a NODE and a Coordinator,
// both real servers here that write down what they get.
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const nd = require('../node-daemon');
const { chat } = require('../connected-tools');
const { questionOf } = require('../connected-changes');
const { stepText } = require('../agent-view');

const ID = 'chg_01MB67E6WN92YH4KS2H6R1FVVN';
const TOOL = { name: 'crm_leads_update', title: 'Change a lead', systems: ['Our ERP'], changes: true, description: 'Change a lead.', parameters: { type: 'object', properties: {} } };
const CHANGE = { change_id: ID, title: 'Change a lead', system: 'Our ERP', address: 'erp.example.org', record: { id: 7, name: 'Office' },
    fields: [{ name: 'name', old: 'Office', new: 'New office' }], state: 'waiting', until: new Date(Date.now() + 60_000).toISOString() };

async function server(handler) {
    const seen = [];
    const srv = http.createServer((req, res) => {
        let body = '';
        req.on('data', (c) => { body += c; });
        req.on('end', () => { const r = { what: `${req.method} ${req.url}`, body: body ? JSON.parse(body) : null }; seen.push(r); handler(r, res); });
    });
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    return { seen, at: `127.0.0.1:${srv.address().port}`, close: () => { srv.closeAllConnections(); return new Promise((r) => srv.close(r)); } };
}
const event = (type, more) => `event: ${type}\ndata: ${JSON.stringify({ type, ...more })}\n\n`;
const wants = event('response.output_item.done', { item: { type: 'function_call', call_id: 'c1', name: TOOL.name, arguments: '{"id":7,"name":"New office"}' } });

/** One question whose model wants the change. says: what the Coordinator answers besides the usual; null breaks the line. */
async function asked({ says = {}, person = async () => true, more = {}, during = () => {} }) {
    const usual = { 'GET /connected-tools?changes=true': [200, { tools: [TOOL] }], 'POST /connected-changes': [201, CHANGE],
        [`POST /connected-changes/${ID}/approve`]: [200, { ...CHANGE, state: 'done', record_id: '7' }], [`POST /connected-changes/${ID}/refuse`]: [200, { ...CHANGE, state: 'refused' }] };
    const ac = new AbortController();
    let turn = 0;
    const node = await server((r, res) => { res.writeHead(200, { 'Content-Type': 'text/event-stream' }); res.end((turn++ ? event('response.output_text.delta', { delta: 'So.' }) : wants) + event('response.completed', {})); });
    const there = await server((r, res) => {
        during(r.what, ac);
        const said = { ...usual, ...says }[r.what];
        if (!said) { res.destroy(); return; }
        res.writeHead(said[0], { 'Content-Type': 'application/json' }); res.end(JSON.stringify(said[1]));
    });
    const client = new nd.NodeClient(node.at, 'a'.repeat(64), { chatTimeoutMs: 3000 });
    const [steps, shown] = [[], []];
    try {
        const r = await chat({
            body: { model: 'm.gguf', messages: [{ role: 'user', content: 'Rename it' }] }, use: {}, ...more,
            deps: () => ({ fetch, baseUrl: `http://${there.at}`, session: { token: async () => 't' } }),
            send: (request, how) => client.agentRequest(request, how), askPerson: person && ((q, signal) => { shown.push(q); return person(ac, signal); }),
            how: { signal: ac.signal, onText: () => {}, onReasoning: () => {}, onStep: (s) => steps.push(s) },
        });
        const output = node.seen[1] && node.seen[1].body.input.at(-1).output;
        return { r, steps: steps.map(stepText), shown, output, tools: node.seen[0].body.tools, there: there.seen.map((s) => s.what), sent: there.seen };
    } finally { await node.close(); await there.close(); }
}
const [APPROVE, REFUSE, LIST] = [`POST /connected-changes/${ID}/approve`, `POST /connected-changes/${ID}/refuse`, 'GET /connected-changes'];

test('the person sees what the Coordinator says, and it is made after their yes', async () => {
    const x = await asked({});
    assert.deepStrictEqual(x.shown, [{ kind: 'change', until: CHANGE.until, title: 'Change a lead', system: 'Our ERP', address: 'erp.example.org', record: { id: '7', name: 'Office' }, fields: CHANGE.fields }]);
    assert.deepStrictEqual(x.there.slice(1), ['POST /connected-changes', APPROVE]);
    assert.deepStrictEqual(x.sent[1].body, { tool: TOOL.name, arguments: { id: 7, name: 'New office' } });
    assert.strictEqual(x.sent[2].body, null, 'the yes carries no values');
    assert.match(x.output, /^Done\. .*Our ERP: record 7/);
    assert.deepStrictEqual(x.steps, ['✏️ Changed in Our ERP: Change a lead “Office”']);
    assert.ok(!JSON.stringify(x.output).includes('erp.example.org'), 'the model doesn\'t get the address');
});

test('a no changes nothing, and the model is told not to try it again', async () => {
    const x = await asked({ person: async () => false });
    assert.deepStrictEqual(x.there.slice(2), [REFUSE]);
    assert.match(x.output, /did not allow.*Do not propose it again/);
    assert.deepStrictEqual(x.steps, ['✏️ Change a lead: you didn\'t allow it, so nothing was changed']);
});

test('Stop while the question is there is a no', async () => {
    const x = await asked({ person: async (ac) => { ac.abort(); return true; } });
    assert.deepStrictEqual(x.there.slice(2), [REFUSE]);
    assert.strictEqual(x.r.stopped, true);
});

test('Stop after the yes doesn\'t hide that it was made', async () => {
    const x = await asked({ during: (what, ac) => { if (what === APPROVE) ac.abort(); } });
    assert.deepStrictEqual(x.there.slice(2), [APPROVE]);
    assert.deepStrictEqual(x.steps, ['✏️ Changed in Our ERP: Change a lead “Office”']);
    assert.strictEqual(x.r.stopped, true);
});

test('what can\'t be proposed is said, and the person isn\'t asked', async () => {
    const x = await asked({ says: { 'POST /connected-changes': [422, { detail: 'there is no record 7 to use' }] } });
    assert.deepStrictEqual(x.shown, []);
    assert.match(x.output, /^Error: there is no record 7 to use\. Nothing was changed\./);
    for (const wrong of [{ ...CHANGE, fields: [] }, { ...CHANGE, change_id: '../x' }, { ...CHANGE, fields: [{ name: 'a', old: null, new: {} }] }, { ...CHANGE, until: 'soon' }, null]) assert.strictEqual(questionOf(wrong), null);
});

test('when the answer gets lost, the Coordinator is asked how it ended', async () => {
    const list = (state, more) => ({ [LIST]: [200, { changes: [{ change_id: 'chg_other', state: 'done' }, { ...CHANGE, state, ...more }], next: null }] });
    const lost = { [APPROVE]: null };
    const done = await asked({ says: { ...lost, ...list('done', { record_id: '7' }) } });
    assert.match(done.output, /^Done/);
    for (const says of [{ ...lost, ...list('doing') }, { ...lost, ...list('unknown', { said: 'no answer came back' }) }, { ...lost, [LIST]: null }]) {
        const x = await asked({ says });
        assert.match(x.output, /^Nobody knows whether.*Do not try it again/);
        assert.match(x.steps[0], /nobody knows whether it was made/);
        assert.strictEqual(x.there.filter((w) => w === APPROVE).length, 1, 'never sent again');
    }
    const refused = await asked({ says: { [APPROVE]: [422, { detail: 'this change isn\'t allowed any more' }], ...list('waiting') } });
    assert.match(refused.output, /^Error: this change isn't allowed any more\. Nothing was changed/);
    assert.strictEqual(refused.there.at(-1), REFUSE, 'and it can\'t be made later');
});

test('the time in which the person reads isn\'t the model\'s', async () => {
    const x = await asked({ person: () => new Promise((r) => { setTimeout(() => r(true), 300); }), more: { mostMs: 250 } });
    assert.strictEqual(x.r.success, true);
    assert.strictEqual(x.r.finishReason, 'stop');
});

test('without a way to ask the person, no change is offered', async () => {
    const x = await asked({ person: null });
    assert.deepStrictEqual(x.tools, []);
    assert.deepStrictEqual(x.there, ['GET /connected-tools?changes=true']);
});
