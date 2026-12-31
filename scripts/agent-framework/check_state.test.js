// Run: node --test scripts/agent-framework/check_state.test.js
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { checkState, pullRequestOf } = require('./check_state');

const run = (id, conclusion, name = 'guard') => ({ id, name, status: conclusion ? 'completed' : 'in_progress', conclusion });

test('the newest run of a check counts, in whatever order they come', () => {
    const cases = [
        ['failure', 'success', 'passed'],
        ['success', 'failure', 'failed'],
        ['success', 'timed_out', 'failed'],
        ['success', 'action_required', 'failed'],
        ['cancelled', null, 'running'],
        ['cancelled', 'success', 'passed'],
        ['success', 'cancelled', 'cancelled'],
        ['failure', 'skipped', 'passed'],
    ];
    for (const [before, now, state] of cases) {
        const runs = [run(9, before), run(10, now), run(11, 'failure', 'another')];
        assert.equal(checkState(runs, 'guard'), state, `${before}, ${now}`);
        assert.equal(checkState(runs.reverse(), 'guard'), state, `${now}, ${before}`);
    }
});

test('a check that waits for its parts is running, and one without a run is missing', () => {
    const parts = [run(1, null, 'python-tests (1)'), run(2, 'success', 'python-tests (2)')];
    assert.equal(checkState(parts, 'python', 'python-tests ('), 'running');
    assert.equal(checkState([], 'python', 'python-tests ('), 'missing');
    assert.equal(checkState(parts, 'launcher'), 'missing');
    assert.equal(checkState([...parts, run(3, 'failure', 'python')], 'python', 'python-tests ('), 'failed');
});

test('a commit belongs to the pull request that ends with it', () => {
    const pull = (number, sha, state = 'open') => ({ number, state, head: { sha } });
    assert.equal(pullRequestOf('a', [pull(2, 'b'), pull(1, 'a')]).number, 1);
    assert.equal(pullRequestOf('a', [pull(2, 'b'), pull(1, 'a', 'closed')]), null);
    assert.equal(pullRequestOf('a', []), null);
});
