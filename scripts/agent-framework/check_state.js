// How a check of a pull request is doing, for the comment "PR Guide"
// (.github/workflows/pr-guide.yml). Tests: check_state.test.js.
//
// A commit can have several runs of one check: "guard" runs again when a label
// is added, and a newer run cancels the one before it. Only the newest counts.
'use strict';

/** passed, failed, cancelled, running or missing. parts: the beginning of the
 *  names of the jobs that this check waits for. */
function checkState(runs, name, parts) {
    // The IDs of GitHub grow, also when two runs begin in the same second.
    const newest = runs.filter((r) => r.name === name).reduce((a, b) => (a && a.id > b.id ? a : b), null);
    if (!newest) return parts && runs.some((r) => r.name.startsWith(parts)) ? 'running' : 'missing';
    if (newest.status !== 'completed') return 'running';
    if (newest.conclusion === 'cancelled') return 'cancelled';
    // Like GitHub: a job that wasn't needed doesn't hold up a merge.
    return ['success', 'neutral', 'skipped'].includes(newest.conclusion) ? 'passed' : 'failed';
}

/** The open pull request that has this commit as its newest one. A commit is
 *  also in every pull request that is based on its branch. */
function pullRequestOf(sha, pulls) {
    return pulls.find((p) => p.state === 'open' && p.head.sha === sha) || null;
}

module.exports = { checkState, pullRequestOf };
