'use strict';
// Arguments for scripts/install-spoke.sh (#189).
//
// The registration token is written to the installer's standard input and
// the installer is told to read it from there (--token-file=-). It is never
// a command-line argument, so it does not appear in the process list, and
// the arguments can be logged as they are.

const CAPABILITIES = ['rpc_worker', 'dynamo_worker', 'local_only'];

// Returns an error message, or null when the options are valid. Messages
// never repeat the token.
function validateSpokeInstall(options) {
    const { hubHost, token, nodeName, inferenceCapability = 'rpc_worker' } = options || {};
    if (!hubHost || !token) return 'hubHost and token are required.';
    if (!/^[A-Za-z0-9.-]+$/.test(hubHost)) return `Invalid hub host: ${hubHost}`;
    if (!/^[A-Za-z0-9_-]{16,128}$/.test(token)) return 'Invalid registration token format';
    if (!CAPABILITIES.includes(inferenceCapability)) {
        return `Invalid inference capability: ${inferenceCapability}`;
    }
    if (nodeName && !/^[A-Za-z0-9._-]{1,63}$/.test(nodeName)) return `Invalid node name: ${nodeName}`;
    return null;
}

// Returns { args, stdin }: the arguments for `bash`, which hold no secret,
// and the text to write to the installer's standard input.
function spokeInstallArgs(scriptPath, options) {
    const { hubHost, token, nodeName, inferenceCapability = 'rpc_worker' } = options;
    const args = [
        scriptPath,
        `--hub-host=${hubHost}`,
        '--token-file=-',
        `--inference-capability=${inferenceCapability}`,
        '--no-wireguard',
    ];
    if (nodeName) args.push(`--node-name=${nodeName}`);
    return { args, stdin: `${token}\n` };
}

module.exports = { validateSpokeInstall, spokeInstallArgs };
