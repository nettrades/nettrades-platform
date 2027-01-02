'use strict';
// The systems that the organisation connected, for a model on this computer
// (#829): connected-tools.js between a NODE and a Coordinator, both real
// servers here that write down what they get.
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const nd = require('../node-daemon');
const { offered, chat } = require('../connected-tools');
const { stepText, endText } = require('../agent-view');

const NODE_TOKEN = 'a'.repeat(64);
const PERSON = 'the-person-s-token';
const LEADS = { name: 'crm_leads_search', title: 'Leads', systems: ['Our ERP'], description: 'Leads, from Our ERP.', parameters: { type: 'object', properties: { text: { type: 'string' } } } };

async function server(handler) {
    const seen = [];
    const srv = http.createServer((req, res) => {
        let body = '';
        req.on('data', (c) => { body += c; });
        req.on('end', () => { const r = { method: req.method, url: req.url, who: req.headers.authorization, body: body ? JSON.parse(body) : null }; seen.push(r); handler(r, res); });
    });
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    return { seen, at: `127.0.0.1:${srv.address().port}`, close: () => { srv.closeAllConnections(); return new Promise((r) => srv.close(r)); } };
}

const event = (type, more) => `event: ${type}\ndata: ${JSON.stringify({ type, ...more })}\n\n`;
const wants = (id, name, args) => event('response.output_item.done', { item: { type: 'function_call', call_id: id, name, arguments: typeof args === 'string' ? args : JSON.stringify(args) } });
const says = (text) => event('response.output_text.delta', { delta: text }) + event('response.output_item.done', { item: { type: 'message', role: 'assistant', content: [{ type: 'output_text', text }] } });

/**
 * One question. runs: what the NODE writes for each request. coordinator(r):
 * [status, body] for a question, or undefined for one that it never answers.
 */
async function asked({ runs, coordinator, use = {}, session = true, during = () => {}, takes = 0, ...limits }) {
    let turn = 0;
    const ac = new AbortController();
    const node = await server((r, res) => { res.writeHead(200, { 'Content-Type': 'text/event-stream' }); setTimeout(() => res.end((runs[turn++] || says('.')) + event('response.completed', {})), takes); });
    const there = await server((r, res) => {
        const said = r.method === 'GET' ? coordinator.offers || [200, { tools: [LEADS] }] : coordinator(r);
        during(r, ac);
        if (said) { res.writeHead(said[0], { 'Content-Type': 'application/json' }); res.end(JSON.stringify(said[1])); }
    });
    const client = new nd.NodeClient(node.at, NODE_TOKEN, { chatTimeoutMs: 3000 });
    const [steps, shown] = [[], []];
    const world = { signedIn: session };
    try {
        const r = await chat({
            body: { model: 'm.gguf', messages: [{ role: 'user', content: 'Which leads?' }] }, use, ...limits,
            deps: () => ({ fetch, baseUrl: `http://${there.at}`, ...(world.signedIn ? { session: { token: async () => PERSON } } : { apiKey: 'the-server-s-key' }) }),
            send: (request, how) => client.agentRequest(request, how),
            how: { signal: ac.signal, onText: (t) => shown.push(t), onReasoning: () => {}, onStep: (s) => { steps.push(s); if (limits.onStep) limits.onStep(s, world); } },
        });
        return { r, steps, shown: shown.join(''), node: node.seen, there: there.seen };
    } finally { await node.close(); await there.close(); }
}

const found = () => [200, { text: 'data: Azure Interior', systems: ['Our ERP'], failed: [], records: 1 }];

test('the Launcher asks for the model, and the answer goes on with what it got', async () => {
    const x = await asked({ runs: [says('Let me look.') + wants('c1', LEADS.name, { text: 'interior' }), says('Azure Interior.')], coordinator: found, use: { files: true } });
    assert.strictEqual(x.r.success, true);
    assert.strictEqual(x.r.content, 'Let me look.\n\nAzure Interior.');
    assert.strictEqual(x.shown, x.r.content);
    const [first, second] = x.node.map((r) => r.body);
    assert.deepStrictEqual(first.tools, [{ type: 'mcp', server_label: 'nettrades' }, { type: 'function', name: LEADS.name, description: LEADS.description, parameters: LEADS.parameters }]);
    assert.deepStrictEqual(second.input.map((i) => i.type || i.role), ['user', 'message', 'function_call', 'function_call_output']);
    assert.deepStrictEqual(second.input.at(-1), { type: 'function_call_output', call_id: 'c1', output: 'data: Azure Interior' });
    assert.deepStrictEqual(x.there.map((r) => [r.method, r.url, r.who]), [['GET', '/connected-tools?changes=true', `Bearer ${PERSON}`], ['POST', '/connected-tools', `Bearer ${PERSON}`]]);
    assert.deepStrictEqual(x.there[1].body, { tool: LEADS.name, arguments: { text: 'interior' } });
    assert.ok(!JSON.stringify([x.node, x.r, x.steps]).includes(PERSON), 'the sign-in stays in the Launcher');
    assert.deepStrictEqual(x.steps.map(stepText), ['🏢 Asked Our ERP: Leads']);
});

test('without a signed-in person there are none of these tools, also with the key of the server', async () => {
    assert.match((await offered({ apiKey: 'k', baseUrl: 'http://127.0.0.1:1', fetch })).error, /not signed in/);
    const x = await asked({ runs: [says('I can\'t look there.')], coordinator: found, use: { files: true }, session: false });
    assert.strictEqual(x.there.length, 0);
    assert.deepStrictEqual(x.node[0].body.tools, [{ type: 'mcp', server_label: 'nettrades' }]);
    assert.deepStrictEqual(x.steps.map(stepText), ['🏢 Your organisation\'s systems can\'t be used: you are not signed in to your organisation']);
});

test('who signs out in the middle of an answer asks nothing more', async () => {
    const x = await asked({ runs: [wants('c1', LEADS.name, {}), wants('c2', LEADS.name, {}), says('That is all.')], coordinator: found, onStep: (s, world) => { world.signedIn = false; } });
    assert.strictEqual(x.there.filter((r) => r.method === 'POST').length, 1);
    assert.match(x.node[2].body.input.at(-1).output, /^Error: The person is not signed in/);
    assert.strictEqual(x.r.content, 'That is all.');
});

test('switched off in the middle of an answer: the next question is refused, and the answer goes on', async () => {
    let calls = 0;
    const no = [403, { detail: 'your administrator hasn\'t allowed the connected systems on people\'s computers' }];
    const x = await asked({ runs: [wants('c1', LEADS.name, {}), wants('c2', LEADS.name, {}), says('Only the first.')], coordinator: () => (calls++ ? no : found()) });
    assert.strictEqual(x.r.success, true);
    assert.match(x.node[2].body.input.at(-1).output, /^Error: .*administrator hasn't allowed.*computers\. Tell the person/);
    assert.deepStrictEqual(x.steps.map((s) => s.ok), [true, false]);
    assert.match(stepText(x.steps[1]), /^🏢 Leads: .*administrator/);
});

test('the Coordinator is away: the page says so, and the tools of the computer go on', async () => {
    const x = await asked({ runs: [says('From your files.')], coordinator: Object.assign(() => found(), { offers: [503, { detail: 'the Connector Gateway can\'t be reached' }] }), use: { files: true } });
    assert.strictEqual(x.r.content, 'From your files.');
    assert.strictEqual(x.node[0].body.tools.length, 1);
    assert.match(stepText(x.steps[0]), /can't be used: .*Gateway can't be reached/);
    const r = await offered({ session: { token: async () => PERSON }, baseUrl: 'http://127.0.0.1:1', fetch });
    assert.match(r.error, /The Coordinator can't be reached/);
    const old = await asked({ runs: [], coordinator: Object.assign(() => found(), { offers: [404, { detail: 'Not Found' }] }) });
    assert.match(stepText(old.steps[0]), /too old/);
});

test('what the model gets wrong goes back to it, and asks nobody', async () => {
    const x = await asked({ runs: [wants('c1', LEADS.name, '{') + wants('c2', LEADS.name, '[1]') + wants('c3', 'other', {}), says('Sorry.')], coordinator: found });
    assert.strictEqual(x.there.filter((r) => r.method === 'POST').length, 0);
    const outputs = x.node[1].body.input.filter((i) => i.type === 'function_call_output').map((i) => i.output);
    assert.strictEqual(outputs.length, 3);
    for (const o of outputs) assert.match(o, /^Error: /);
});

test('one system of two gives no answer: both are said', async () => {
    const x = await asked({ runs: [wants('c1', LEADS.name, {}), says('.')], coordinator: () => [200, { text: 't', systems: ['One'], failed: ['Two'], records: 1 }] });
    assert.deepStrictEqual(x.steps.map(stepText), ['🏢 Asked One: Leads (no answer from Two)']);
});

test('it ends after as many calls, and as long, as one question may take', async () => {
    const runs = Array.from({ length: 9 }, (_, i) => wants(`c${i}`, LEADS.name, {}));
    const many = await asked({ runs, coordinator: found, most: 3 });
    assert.strictEqual(many.there.filter((r) => r.method === 'POST').length, 3);
    assert.strictEqual(many.r.finishReason, 'max_tool_calls');
    const long = await asked({ runs, coordinator: found, mostMs: -1 });
    assert.strictEqual(long.r.finishReason, 'max_time');
    for (const { r } of [many, long]) assert.ok(endText(r.finishReason));
});

test('a slow computer has more time, once', async () => {
    const run = (moreMs) => asked({ runs: [wants('c1', LEADS.name, {}), says('Done.')], coordinator: found, mostMs: -1, moreMs, takes: 1100 });
    const [more, over] = await Promise.all([run(60000), run(0)]);
    assert.strictEqual(more.r.finishReason, 'stop');
    assert.strictEqual(more.r.content, 'Done.');
    assert.strictEqual(over.r.finishReason, 'max_time');
});

test('Stop ends it at once, also while the Coordinator is asked', async () => {
    const begun = Date.now();
    const x = await asked({ runs: [says('I look.') + wants('c1', LEADS.name, {})], coordinator: () => undefined, during: (r, ac) => { if (r.method === 'POST') ac.abort(); } });
    assert.strictEqual(x.r.stopped, true);
    assert.strictEqual(x.r.content, 'I look.');
    assert.ok(Date.now() - begun < 5000);
});
