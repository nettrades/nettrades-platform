'use strict';
// Streamed chat with the model on this computer (#347): NodeClient.chatStream
// reads the daemon's SSE answer (OpenAI chat.completion.chunk lines) and
// hands each piece of text to onText as it arrives.
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const nd = require('../node-daemon');

const T1 = 'a'.repeat(64);

function chunk(content, finish = null) {
    return 'data: ' + JSON.stringify({
        id: 'c1', object: 'chat.completion.chunk',
        choices: [{ index: 0, delta: content === null ? {} : { content }, finish_reason: finish }],
    }) + '\n\n';
}

// A fake daemon. handler(req, res, body) writes the answer.
async function withDaemon(handler, fn) {
    const seen = [];
    const srv = http.createServer((req, res) => {
        let body = '';
        req.on('data', (c) => { body += c; });
        req.on('end', () => {
            seen.push({ url: req.url, auth: req.headers.authorization, body: body ? JSON.parse(body) : null });
            handler(req, res, body);
        });
    });
    await new Promise((r) => srv.listen(0, '127.0.0.1', r));
    const addr = `127.0.0.1:${srv.address().port}`;
    try {
        return await fn(new nd.NodeClient(addr, T1, { chatTimeoutMs: 3000 }), seen);
    } finally {
        srv.closeAllConnections();
        await new Promise((r) => srv.close(r));
    }
}

const sse = (res) => res.writeHead(200, { 'Content-Type': 'text/event-stream' });

test('text arrives in order, piece by piece, and the whole answer is returned', async () => {
    await withDaemon((req, res) => {
        sse(res);
        res.write(chunk('Hel'));
        setTimeout(() => res.write(chunk('lo')), 30);
        setTimeout(() => { res.write(chunk(null, 'stop')); res.end('data: [DONE]\n\n'); }, 60);
    }, async (c, seen) => {
        const pieces = [];
        const r = await c.chatStream({ model: 'a.gguf', messages: [{ role: 'user', content: 'hi' }] }, { onText: (t) => pieces.push(t) });
        assert.deepStrictEqual(pieces, ['Hel', 'lo']);
        assert.strictEqual(r.success, true);
        assert.strictEqual(r.content, 'Hello');
        assert.strictEqual(r.finishReason, 'stop');
        assert.strictEqual(seen[0].url, '/v1/chat/completions');
        assert.strictEqual(seen[0].body.stream, true, 'asks the daemon to stream');
        assert.strictEqual(seen[0].auth, 'Bearer ' + T1, 'the token goes in the header');
        assert.ok(!JSON.stringify(r).includes(T1), 'the token is never in the result');
    });
});

test('the last piece says how fast the answer was written', async () => {
    const last = (timings) => `data: ${JSON.stringify({ choices: [{ index: 0, delta: {}, finish_reason: 'stop' }], timings })}\n\ndata: [DONE]\n\n`;
    for (const [timings, speed] of [
        [{ predicted_n: 120, predicted_per_second: 36.41, prompt_n: 9 }, { tokens: 120, perSecond: 36.41 }],
        [{ predicted_n: 1, predicted_per_second: 1000000 }, undefined], // one token has no speed
        [{ predicted_n: 'x', predicted_per_second: null }, undefined],
        [undefined, undefined]]) {
        await withDaemon((req, res) => { sse(res); res.end(chunk('ok') + last(timings)); }, async (c) => {
            const r = await c.chatStream({ model: 'a.gguf', messages: [] }, {});
            assert.strictEqual(r.success, true);
            assert.deepStrictEqual(r.speed, speed);
        });
    }
});

test('a line split across two network reads is put back together', async () => {
    await withDaemon((req, res) => {
        sse(res);
        const line = chunk('split');
        res.write(line.slice(0, 20));
        setTimeout(() => { res.write(line.slice(20)); res.end('data: [DONE]\n\n'); }, 30);
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {} });
        assert.strictEqual(r.content, 'split');
    });
});

test('comments, empty lines and other events are ignored', async () => {
    await withDaemon((req, res) => {
        sse(res);
        res.write(': keep-alive\n\nevent: ping\ndata: not json\n\n' + chunk('ok') + 'data: [DONE]\n\n');
        res.end();
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {} });
        assert.strictEqual(r.success, true);
        assert.strictEqual(r.content, 'ok');
    });
});

test('Stop ends the request: the result says so and keeps the text so far', async () => {
    let closed;
    const gone = new Promise((r) => { closed = r; });
    await withDaemon((req, res) => {
        sse(res);
        res.write(chunk('part'));
        req.socket.on('close', closed); // the daemon sees the request end
    }, async (c) => {
        const ac = new AbortController();
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, {
            signal: ac.signal,
            onText: () => ac.abort(),
        });
        assert.strictEqual(r.success, false);
        assert.strictEqual(r.stopped, true);
        assert.strictEqual(r.content, 'part');
        await gone;
    });
});

test('a daemon error is a failure with its message, not a stream', async () => {
    await withDaemon((req, res) => {
        res.writeHead(409, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: { message: 'model does not fit' } }));
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => assert.fail('no text') });
        assert.strictEqual(r.success, false);
        assert.strictEqual(r.status, 409);
        assert.match(r.error, /model does not fit/);
    });
});

test('an error sent inside the stream fails the answer', async () => {
    await withDaemon((req, res) => {
        sse(res);
        res.end(chunk('a') + 'data: ' + JSON.stringify({ error: { message: 'context full' } }) + '\n\n');
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {} });
        assert.strictEqual(r.success, false);
        assert.match(r.error, /context full/);
        assert.strictEqual(r.content, 'a');
    });
});

test('a stream that goes quiet fails after the idle limit', async () => {
    await withDaemon((req, res) => {
        sse(res);
        res.write(chunk('x')); // then nothing
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {}, idleMs: 150 });
        assert.strictEqual(r.success, false);
        assert.match(r.error, /stopped sending/);
        assert.strictEqual(r.content, 'x');
    });
});

test('no first answer within the chat timeout fails (it allows for a model load)', async () => {
    await withDaemon(() => { /* never answers */ }, async (c) => {
        c.chatTimeoutMs = 200;
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {} });
        assert.strictEqual(r.success, false);
        assert.match(r.error, /did not start answering/);
    });
});

test('an answer over the size cap is cut off with a clear error', async () => {
    await withDaemon((req, res) => {
        sse(res);
        res.write(chunk('y'.repeat(600)));
        res.write(chunk('y'.repeat(600)));
        res.end('data: [DONE]\n\n');
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {}, maxBytes: 1000 });
        assert.strictEqual(r.success, false);
        assert.match(r.error, /too long/);
        assert.ok(r.content.length <= 1000);
    });
});

test('a stream that ends without [DONE] still returns what arrived', async () => {
    await withDaemon((req, res) => {
        sse(res);
        res.end(chunk('end', 'stop'));
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {} });
        assert.strictEqual(r.success, true);
        assert.strictEqual(r.content, 'end');
    });
});

test('before the first text, the first-answer wait applies, not the idle limit', async () => {
    await withDaemon((req, res) => {
        sse(res); // headers at once, then the prompt takes a while
        setTimeout(() => res.end(chunk('late') + 'data: [DONE]\n\n'), 300);
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { onText: () => {}, idleMs: 100 });
        assert.strictEqual(r.success, true, r.error);
        assert.strictEqual(r.content, 'late');
    });
});

test('a reasoning model\'s thinking comes apart from the answer', async () => {
    const think = (t) => 'data: ' + JSON.stringify({ choices: [{ index: 0, delta: { reasoning_content: t }, finish_reason: null }] }) + '\n\n';
    await withDaemon((req, res) => {
        sse(res);
        res.end(think('Let me ') + think('count.') + chunk('1, 2, 3') + chunk(null, 'stop') + 'data: [DONE]\n\n');
    }, async (c) => {
        const seen = [];
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, {
            onText: (t) => seen.push(['text', t]),
            onReasoning: (t) => seen.push(['think', t]),
        });
        assert.deepStrictEqual(seen, [['think', 'Let me '], ['think', 'count.'], ['text', '1, 2, 3']]);
        assert.strictEqual(r.content, '1, 2, 3');
        assert.strictEqual(r.reasoning, 'Let me count.');
    });
});

test('the size cap counts the thinking too', async () => {
    const think = (t) => 'data: ' + JSON.stringify({ choices: [{ index: 0, delta: { reasoning_content: t } }] }) + '\n\n';
    await withDaemon((req, res) => {
        sse(res);
        res.end(think('z'.repeat(900)) + chunk('y'.repeat(200)) + 'data: [DONE]\n\n');
    }, async (c) => {
        const r = await c.chatStream({ model: 'a.gguf', messages: [] }, { maxBytes: 1000 });
        assert.strictEqual(r.success, false);
        assert.match(r.error, /too long/);
    });
});

test('the defaults: 60 s idle, 8 MiB cap', () => {
    assert.strictEqual(nd.STREAM_IDLE_MS, 60000);
    assert.strictEqual(nd.STREAM_MAX_BYTES, 8 * 1024 * 1024);
});
