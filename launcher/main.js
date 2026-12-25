// =============================================================================
// FILE: launcher/main.js
// =============================================================================
// PURPOSE:
//   Main Electron process for the NETTRADES Launcher.
//   Handles window creation, IPC communication with the renderer,
//   and orchestrates the execution of shell scripts.
//
// KEY FEATURES:
//   - Creates the main application window
//   - Exposes safe IPC APIs to the renderer via preload.js
//   - Runs shell scripts (installation, backup, restore, etc.)
//   - Streams output to the renderer for live log viewing
//   - Handles platform detection and environment setup
//   - Model management (download, import, list)
//   - Platform control (start/stop Docker Compose)
//   - GPU detection and status monitoring
//   - Odoo authentication integration
//   - "Ask Someone" expert system integration
//   - "Good Answer" training data management
//   - Agent management and orchestration
//   - Training and fine-tuning job management
//   - Queue monitoring and task management
//   - GPU marketplace integration
//   - Node discovery and WireGuard VPN management
//   - Grove and KAI Scheduler management
//   - Tenant type selection and runtime configuration
//   - gVisor enablement for untrusted tenants
//   - Developer Mode with Wine installer (NEW)
//   - Hub/Spoke detection (NEW)
//   - Universal Enterprise Proxy integration (NEW)
//
// UPDATES (2026-10-30):
//   - Added registerSafe() to prevent duplicate ipcMain.handle crashes.
//     Electron throws "Attempted to register a second handler" when the
//     same channel is registered twice. The Demo tab was blank because
//     get-demo-status called ipcMain.handle() from inside itself.
//   - Extracted fetchHealthNodes / fetchRoutingEvents / fetchClusterState /
//     fetchActiveTrack as plain functions. The individual IPC handlers and
//     get-demo-status now both call them, instead of re-registering.
//   - Added httpWithRetry() with Retry-After + exponential backoff for
//     Odoo 429 responses. The GPU tab was showing "HTTP 429" because it
//     polled every 5s without backoff.
//   - get-platform-gpus now uses httpWithRetry.
//
// USAGE:
//   npm start
// =============================================================================

const { app, BrowserWindow, ipcMain, shell, dialog, powerMonitor, net, session } = require('electron');
const { coordinatorUrl, seg } = require('./coordinator-url');
const { autoUpdater } = require('electron-updater');
const updateSignature = require('./update-signature');
const { UPDATE_SIGNING_PUBLIC_KEY } = require('./update-signing-key');
const path = require('path');
const { spawn, exec, execFile, execSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const https = require('https');
const crypto = require('crypto');
const nodeDaemon = require('./node-daemon');
const updater = require('./updater');
const vramAdmission = require('./vram-admission');
const modelFit = require('./model-fit');
const ViewLevel = require('./view-level');
const firstRun = require('./first-run');
const hfSearch = require('./hf-search');
const downloadSites = require('./download-sites');
const modelscopeMirror = require('./modelscope-mirror');
const modelCatalog = require('./model-catalog');
const windowGuard = require('./window-guard');
const { isPermissionAllowed } = require('./permission-policy');
// Coordinator settings from .env: required, no default passwords (#166).
const { requiredSetting, odooProxyCall } = require('./coordinator-settings');
const policyView = require('./policy-view');
const modeControl = require('./mode-control');
const modeView = require('./mode-view');
const modelSource = require('./model-source');
const { validateSpokeInstall, spokeInstallArgs } = require('./spoke-install');
const { resolvePrivilegedHelper } = require('./privileged-helper');
const emergencyAccess = require('./emergency-access');
const { isSafeExternalUrl } = require('./external-url');
const appKeys = require('./app-keys');
const enrolmentTokens = require('./enrolment-tokens');
const ipcValidate = require('./ipc-validate');
const { makeChangeLogger } = require('./log-throttle');

// -----------------------------------------------------------------------------
// Disable GPU acceleration to avoid rendering errors on WSL
// -----------------------------------------------------------------------------
app.disableHardwareAcceleration(); // prevents SharedImage errors on WSL

// -----------------------------------------------------------------------------
// Global variables
// -----------------------------------------------------------------------------

let mainWindow = null;
let installProcess = null;
let downloadProcess = null;
let logFile = null;
let discoveredNodes = new Map();
let isDeploying = false;
let deploymentProgress = 0;

// Determine project root – CRITICAL FIX for packaged app and development
// When running from source (npm start), __dirname is /path/to/repo/installer
// So PROJECT_ROOT should be one level up: /path/to/repo
// When packaged, resources are in process.resourcesPath
const isPackaged = app.isPackaged;
const PROJECT_ROOT = isPackaged ? process.resourcesPath : path.join(__dirname, '..');

// Models directory (where llama.cpp and Dynamo look for models).
// Resolution order:
//   1. NETTRADES_MODELS_DIR env var
//   2. models_dir in ~/.config/nettrades-launcher/config.json
//   3. ~/nettrades-platform/deploy/docker/dynamo-data/models
// The packaged AppImage runs from a mount point that does not contain
// the git repo, so the env var / config / homedir defaults are used
// instead of PROJECT_ROOT.
function _resolveModelsDir() {
    if (process.env.NETTRADES_MODELS_DIR) return process.env.NETTRADES_MODELS_DIR;
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        if (fs.existsSync(configPath)) {
            const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
            if (config.models_dir) return config.models_dir;
        }
    } catch {}
    return path.join(os.homedir(), 'nettrades-platform', 'deploy', 'docker', 'dynamo-data', 'models');
}
const MODELS_DIR = _resolveModelsDir();

// Docker Compose file path
const COMPOSE_FILE = path.join(PROJECT_ROOT, 'deploy', 'docker', 'docker-compose.yaml');
const COMPOSE_GPU_FILE = path.join(PROJECT_ROOT, 'deploy', 'docker', 'docker-compose.gpu.yaml');

// GPU-aware compose arguments (same rule as scripts/lib/compose-gpu.sh).
const composeGpu = require('./compose-gpu');
const _gpuUsable = composeGpu.createGpuDetector();
const composeFiles = () => composeGpu.composeFileArgs({
    composeFile: COMPOSE_FILE, gpuFile: COMPOSE_GPU_FILE, gpu: _gpuUsable(),
});
const composeEnvVars = () => composeGpu.composeEnv({ gpu: _gpuUsable() });

// Virtual environment directory
const VENV_DIR = path.join(PROJECT_ROOT, '.venv');

// .env file path
const ENV_FILE = path.join(PROJECT_ROOT, 'deploy', 'docker', '.env');

// Phase marker directory
const PHASE_MARKER_DIR = PROJECT_ROOT;

// Proxy URL (can be overridden via environment or settings)
let PROXY_URL = process.env.PROXY_URL || 'http://localhost:8090';

// Enterprise backend (odoo, salesforce, sap, oracle)
let ENTERPRISE_BACKEND = process.env.ENTERPRISE_BACKEND || 'odoo';

// =============================================================================
// SAFE IPC REGISTRATION (2026-10-30)
// =============================================================================
// Electron's ipcMain.handle() throws if the same channel is registered twice.
// This happened when get-demo-status called ipcMain.handle('get-health-nodes')
// from inside its own handler — the second call threw and the whole Demo tab
// went blank. registerSafe() removes any existing handler before registering,
// so a re-registration is a no-op instead of a crash.
//
// Every IPC handler in this file uses registerSafe(). Do not use ipcMain.handle
// directly. If you add a handler and forget, the launcher will crash the first
// time the channel is touched twice.
// =============================================================================
// The only page allowed to call IPC: the Launcher's own index.html, in the
// main frame of mainWindow (window-guard.js). Anything else is refused, so a
// page the window was sent to, or a subframe, gets no window.api powers.
const APP_PAGE_URL = windowGuard.appPageUrl(path.join(__dirname, 'index.html'));

function isTrustedSender(event) {
    return windowGuard.isTrustedSender(event, mainWindow && mainWindow.webContents, APP_PAGE_URL);
}

function registerSafe(channel, handler) {
    try { ipcMain.removeHandler(channel); } catch (_) { /* no-op if not registered */ }
    ipcMain.handle(channel, (event, ...args) => {
        if (!isTrustedSender(event)) {
            logError(`IPC '${channel}' refused: untrusted sender ${String(event?.senderFrame?.url).slice(0, 200)}`);
            throw new Error('IPC refused: untrusted sender');
        }
        return handler(event, ...args);
    });
}

// =============================================================================
// HTTP WITH RETRY — handles 429 from the odoo-proxy (2026-10-30)
// =============================================================================
// The GPUs tab shows "Odoo GPU query: HTTP 429" because it polls every 5s
// without backoff. Every Launcher HTTP call to the odoo-proxy MUST go
// through this helper. Do not call fetch() directly against :8090.
//
// Behaviour:
//   - Non-429 responses pass through unchanged.
//   - 429 responses are retried up to `attempts` times, each after
//     Retry-After seconds (capped at 10s) plus jitter.
//   - Network errors also back off exponentially.
// =============================================================================

async function httpWithRetry(url, opts = {}, attempts = 3) {
    let lastErr = null;
    for (let i = 0; i < attempts; i++) {
        try {
            const resp = await fetch(url, opts);
            if (resp.status !== 429) return resp;
            const retryAfter = parseInt(resp.headers.get('Retry-After') || '5', 10);
            const waitMs = Math.min(retryAfter * 1000, 10000) + Math.floor(Math.random() * 1000);
            logInfo(`HTTP 429 from ${url} — backing off ${Math.round(waitMs/1000)}s (attempt ${i+1}/${attempts})`);
            await new Promise(r => setTimeout(r, waitMs));
            lastErr = new Error(`HTTP 429 after ${attempts} attempts`);
        } catch (e) {
            lastErr = e;
            if (i < attempts - 1) await new Promise(r => setTimeout(r, 1000 * Math.pow(2, i)));
        }
    }
    throw lastErr || new Error('httpWithRetry failed');
}

// -----------------------------------------------------------------------------
// Helper: Execute a shell command and return stdout
// -----------------------------------------------------------------------------
function execCommand(command) {
    return new Promise((resolve, reject) => {
        exec(command, (error, stdout, stderr) => {
            if (error) {
                reject(error);
            } else {
                resolve(stdout);
            }
        });
    });
}

// -----------------------------------------------------------------------------
// Helper: Promise-based exec helper
// -----------------------------------------------------------------------------

function execPromise(cmd) {
    return new Promise((resolve, reject) => {
        exec(cmd, (error, stdout, stderr) => {
            if (error) reject({ error, stderr });
            else resolve({ stdout, stderr });
        });
    });
}

// -----------------------------------------------------------------------------
// For the NETTRADES Networking Service for WSL Port Forwarding
// Part of the code for the NETTRADES Networking Service, a Go-based Windows service using the official
// Go extended standard library golang.org/x/sys/windows/svc for NETTRADES WSL Port Forwarding
// Launcher's NSIS installer registers the service during installation. The deployment scripts call
// phase-windows-service.sh

// The problem it solves:
// WSL2 is running in NAT mode. The WSL distro has a different IP address on a private virtual
// subnet that only the Windows host can route to. The Windows host's vEthernet (WSL) adapter
// is the only thing that can reach WSL. Other machines cannot reach it — that is why ping works.
// (Other machines can reach the Windows host via ICMP at the Ethernet layer, but the TCP
// connection to WSL from the other machines is impossible.
// Also after WSL restarts (e.g., after wsl --shutdown) it changes the WSL IP

// Windows 10 does not support mirrored networking
// networkingMode=mirrored — the single-line fix that makes WSL2 share the Windows
// host's IP — is only available on Windows 11 22H2 and later.
// It does not exist on Windows 10.  On Windows 10, WSL2 is locked into NAT mode.
// -----------------------------------------------------------------------------

// (sendServiceCommand and the \\.\pipe\NETTRADESNetSvc client were removed
// with issue #70: the Go side never accepted pipe connections. WireGuard is now
// driven through the daemon's authenticated /v1/wireguard/* API below.)

// -----------------------------------------------------------------------------
// Tenant Types and Runtime Configuration
// -----------------------------------------------------------------------------

const TENANT_TYPES = {
    ENTERPRISE: 'enterprise',
    FREELANCER: 'freelancer',
    HOME: 'home'
};

const RUNTIME_CONFIG = {
    [TENANT_TYPES.ENTERPRISE]: {
        langgraph: '',
        selfImproving: '',
        ui: '',
        description: 'Full performance, trusted workload'
    },
    [TENANT_TYPES.FREELANCER]: {
        langgraph: 'runsc',
        selfImproving: 'runsc',
        ui: 'runsc',
        description: 'gVisor isolation for untrusted code'
    },
    [TENANT_TYPES.HOME]: {
        langgraph: 'runsc',
        selfImproving: 'runsc',
        ui: 'runsc',
        description: 'gVisor isolation for home users'
    }
};

// -----------------------------------------------------------------------------
// Logging
// -----------------------------------------------------------------------------

function logInfo(message) {
    const timestamp = new Date().toISOString();
    const logMessage = `[INFO] ${timestamp} ${message}`;
    console.log(logMessage);
    if (mainWindow) {
        mainWindow.webContents.send('log-output', { type: 'info', message: logMessage });
    }
}

function logError(message) {
    const timestamp = new Date().toISOString();
    const logMessage = `[ERROR] ${timestamp} ${message}`;
    console.error(logMessage);
    if (mainWindow) {
        mainWindow.webContents.send('log-output', { type: 'error', message: logMessage });
    }
}

function logSuccess(message) {
    const timestamp = new Date().toISOString();
    const logMessage = `[SUCCESS] ${timestamp} ${message}`;
    console.log(logMessage);
    if (mainWindow) {
        mainWindow.webContents.send('log-output', { type: 'success', message: logMessage });
    }
}

// -----------------------------------------------------------------------------
// Create the main window
// -----------------------------------------------------------------------------

// Same file electron-builder uses for the Linux packages; also copied into the
// app by package.json build.files.
const WINDOW_ICON = path.join(__dirname, 'build-resources', 'icon.png');

function createWindow() {
    mainWindow = new BrowserWindow({
        width: 1400,
        height: 900,
        minWidth: 1000,
        minHeight: 750,
        webPreferences: {
            nodeIntegration: false,
            contextIsolation: true,
            preload: path.join(__dirname, 'preload.js'),
        },
        // Linux window/taskbar icon. Windows and macOS take it from the
        // executable. Only set when the file exists: no icon is in the repo
        // yet (build-resources/README.md), and a missing path just leaves the
        // default icon while hiding the mistake.
        ...(fs.existsSync(WINDOW_ICON) ? { icon: WINDOW_ICON } : {}),
        title: 'NETTRADES Launcher',
        backgroundColor: '#0a0a0f',
        show: false,
        frame: true,
    });

    installPermissionPolicy(mainWindow.webContents.session);
    // Electron fuses (issue #164) are set in package.json build.electronFuses
    // and written into the packaged binary by electron-builder, before
    // signing. They cannot be changed at run time:
    //   runAsNode false            ELECTRON_RUN_AS_NODE cannot turn the
    //                              Launcher into a plain Node.js runtime
    //   nodeOptions/CliInspect off NODE_OPTIONS, NODE_EXTRA_CA_CERTS and
    //                              --inspect are ignored
    //   cookieEncryption on        cookies on disk encrypted with the OS keys
    //   asar integrity, only asar  code is loaded only from app.asar, checked
    //                              against its hash (macOS and Windows)
    //   grantFileProtocolExtraPrivileges stays ON (Electron's default) for
    //                              now: with it off, this loadFile() of
    //                              index.html from app.asar fails with
    //                              ERR_FILE_NOT_FOUND. Turning it off first
    //                              needs the page served from a custom
    //                              app:// protocol instead of file://.
    // Check a build with: npx @electron/fuses read --app <path to binary>
    mainWindow.loadFile('index.html');

    // The window only ever shows index.html. Refuse navigation, redirects
    // and <webview> to anything else; links go out through the window-open
    // handler below (the default browser), never into this window.
    const wc = mainWindow.webContents;
    const stayOnAppPage = (event, url) => {
        if (!windowGuard.isAppPage(url, APP_PAGE_URL)) {
            event.preventDefault();
            logError(`Blocked navigation to ${String(url).slice(0, 200)}`);
        }
    };
    wc.on('will-navigate', stayOnAppPage);
    wc.on('will-redirect', stayOnAppPage);
    wc.on('will-attach-webview', (event) => event.preventDefault());

    // Show window when ready
    mainWindow.once('ready-to-show', () => {
        mainWindow.show();
    });

    // Open external links in default browser
    mainWindow.webContents.setWindowOpenHandler(({ url }) => {
        if (isSafeExternalUrl(url)) {
            shell.openExternal(url);
        } else {
            logError(`Refused to open external URL: ${String(url).slice(0, 200)}`);
        }
        return { action: 'deny' };
    });

    // Log window events
    mainWindow.on('closed', () => {
        mainWindow = null;
    });
}

// Electron's spell checker downloads its dictionaries from a Google server the
// first time the Launcher starts. Nothing may leave this computer unless the
// person or the administrator chose it, so the checker is off, for every
// session: the updater has one of its own. macOS checks spelling itself, on
// the computer, and keeps it.
//
// The download is already waiting when a session is handed to us, and
// setSpellCheckerEnabled(false) or a window's "spellcheck: false" do not stop
// it. An empty list of languages does. test-e2e/first-start-requests.js checks
// that a first start contacts nothing.
function turnOffSpellChecker(ses) {
    if (process.platform === 'darwin') return;
    ses.setSpellCheckerLanguages([]);
    ses.setSpellCheckerEnabled(false);
}

// Web permissions (issue #164): Electron grants every permission a page asks
// for unless the session says otherwise. permission-policy.js allows only
// clipboard writes from the Launcher page (the Copy buttons); camera,
// microphone, notifications, location, devices and the rest are refused.
// Installed before the page loads, so no request is ever answered by the
// default.
function installPermissionPolicy(ses) {
    // A page asks for a permission (getUserMedia, Notification.requestPermission,
    // navigator.clipboard.writeText, ...). Refusals are logged: the page has
    // no reason to ask, so one is worth seeing.
    ses.setPermissionRequestHandler((webContents, permission, callback, details) => {
        const url = (details && details.requestingUrl) || (webContents ? webContents.getURL() : '');
        const allowed = isPermissionAllowed(permission, url, APP_PAGE_URL);
        if (!allowed) {
            logError(`Refused permission '${String(permission).slice(0, 60)}' for ${String(url).slice(0, 200)}`);
        }
        callback(allowed);
    });
    // A page checks whether it already holds a permission (navigator.permissions,
    // and Chromium before some calls). Same answer as above, not logged:
    // checks are frequent and refusing one changes nothing.
    ses.setPermissionCheckHandler((webContents, permission, _origin, details) => {
        const url = (details && details.requestingUrl) || (webContents ? webContents.getURL() : '');
        return isPermissionAllowed(permission, url, APP_PAGE_URL);
    });
    // HID, serial and USB devices: the Launcher never uses them from the page.
    ses.setDevicePermissionHandler(() => false);
}

// -----------------------------------------------------------------------------
// App lifecycle
// -----------------------------------------------------------------------------

app.on('session-created', turnOffSpellChecker);

app.whenReady().then(() => {
    turnOffSpellChecker(session.defaultSession);
    createWindow();
    logInfo('NETTRADES Launcher started');
    logInfo(`Project root: ${PROJECT_ROOT}`);
    logInfo(`Models directory: ${MODELS_DIR}`);
    logInfo(`Virtual environment: ${VENV_DIR}`);
    logInfo(`Platform: ${process.platform}`);
    logInfo(`Packaged: ${isPackaged}`);
    logInfo(`Compose file: ${COMPOSE_FILE}`);
    logInfo(`Proxy URL: ${PROXY_URL}`);
    logInfo(`Enterprise Backend: ${ENTERPRISE_BACKEND}`);

    // Check for virtual environment
    checkVirtualEnvironment();

    // Start the Node daemon (first run spawns it; later runs reuse a running one).
    // A missing binary is normal in a dev checkout and is not fatal.
    if (process.env.NETTRADES_NO_NODE_DAEMON !== '1') {
        startNodeDaemon().catch((e) => logInfo(`Node daemon not started: ${e.message}`));
    }

    // Start auto-updater (off for dev runs, portable, .deb: see updater.js)
    const autoUpdateOn = setupAutoUpdater();

    // Start node discovery
    startNodeDiscovery();
    loadProxyUrlFromConfig();

    // Check for updates on startup
    if (autoUpdateOn) {
        setTimeout(checkForUpdatesSafe, updater.FIRST_CHECK_DELAY_MS);
    }
});

app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
        app.quit();
    }
});

app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
        createWindow();
    }
});

// -----------------------------------------------------------------------------
// Proxy URL Config
// -----------------------------------------------------------------------------

function loadProxyUrlFromConfig() {
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        if (fs.existsSync(configPath)) {
            const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
            if (config.proxyUrl) {
                PROXY_URL = config.proxyUrl;
                logInfo(`Loaded proxy URL from config: ${PROXY_URL}`);
            }
            if (config.enterpriseBackend) {
                ENTERPRISE_BACKEND = config.enterpriseBackend;
                logInfo(`Loaded enterprise backend from config: ${ENTERPRISE_BACKEND}`);
            }
        }
    } catch (error) {
        logError(`Error loading config: ${error.message}`);
    }
}

function saveProxyUrlToConfig(url, backend) {
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        let config = {};
        if (fs.existsSync(configPath)) {
            config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
        }
        config.proxyUrl = url || PROXY_URL;
        if (backend) {
            config.enterpriseBackend = backend;
        }
        fs.writeFileSync(configPath, JSON.stringify(config, null, 2));
        logInfo(`Saved proxy URL to config: ${url || PROXY_URL}`);
        return { success: true };
    } catch (error) {
        logError(`Error saving config: ${error.message}`);
        return { success: false, error: error.message };
    }
}

// -----------------------------------------------------------------------------
// The Launcher sends API keys and the Odoo password to the hub and server
// URLs, so the renderer may not silently point them at another machine
// (security review H3, ADR-022). Where the host is decides the rule:
//   this computer  - http or https, saved as it is;
//   anywhere else  - https only (#192: a local network or VPN is not
//                    trusted to carry keys in the clear), after the user
//                    confirms in a native dialog.
// The dialog cannot be answered by a script in the page. A host name is
// looked up now; every address it resolves to must be loopback for http.
// Returns { url } or { error }.
// -----------------------------------------------------------------------------
async function approveServiceUrl(label, currentUrl, nextUrl) {
    const checked = ipcValidate.checkServiceUrl(nextUrl);
    if (checked.error) return { error: `${label}: ${checked.error}` };
    const scope = await ipcValidate.classifyHost(checked.hostname);
    if (scope === 'loopback') return { url: checked.url };
    // Plain http only to this computer (#192).
    const refusal = ipcValidate.plainHttpRefusal(label, checked, scope);
    if (refusal) return { error: refusal };
    if (!ipcValidate.needsConfirmation(currentUrl, checked.url)) return { url: checked.url };
    const where = scope === 'private' ? 'a machine on your local network' : 'a server on the internet';
    const detail = [
        `New: ${checked.url}`,
        currentUrl ? `Current: ${currentUrl}` : null,
        '',
        'The Launcher will send its API keys and passwords to this server.',
    ].filter((l) => l !== null).join('\n');
    const options = {
        type: 'warning',
        buttons: ['Cancel', 'Use this server'],
        defaultId: 0,
        cancelId: 0,
        noLink: true,
        title: 'Confirm server change',
        message: `Change the ${label} to ${where}?`,
        detail,
    };
    const parent = mainWindow && !mainWindow.isDestroyed() ? mainWindow : null;
    const { response } = parent
        ? await dialog.showMessageBox(parent, options)
        : await dialog.showMessageBox(options);
    if (response !== 1) {
        logInfo(`${label} change to ${checked.origin} cancelled by the user`);
        return { error: `${label} not changed.` };
    }
    return { url: checked.url };
}

const HUB_URL_LABELS = { dynamo_url: 'Dynamo URL', langgraph_url: 'LangGraph URL', odoo_url: 'Odoo URL' };

// -----------------------------------------------------------------------------
// Hub-level configuration: the Launcher can be pointed at a different hub
// (e.g. the Blackwell or a Contabo stand-in) without rebuilding. The values
// are stored alongside proxyUrl/enterpriseBackend in the same config file.
// -----------------------------------------------------------------------------
const DEFAULT_HUB_CONFIG = {
    dynamo_url: process.env.DYNAMO_URL || 'http://localhost:8001/v1',
    langgraph_url: process.env.LANGGRAPH_URL || 'http://localhost:8000',
    odoo_url: process.env.ODOO_URL || 'http://localhost:8069',
};

function loadHubConfig() {
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        if (!fs.existsSync(configPath)) return { ...DEFAULT_HUB_CONFIG };
        const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
        return { ...DEFAULT_HUB_CONFIG, ...(config.hub || {}) };
    } catch (e) {
        logError(`loadHubConfig failed: ${e.message}`);
        return { ...DEFAULT_HUB_CONFIG };
    }
}

registerSafe('get-hub-config', () => loadHubConfig());

registerSafe('save-hub-config', async (_evt, hub) => {
    try {
        if (!hub || typeof hub !== 'object') return { success: false, error: 'No hub configuration provided' };
        const current = loadHubConfig();
        const updates = {};
        for (const [key, value] of Object.entries(hub)) {
            if (!(key in HUB_URL_LABELS)) return { success: false, error: `Unknown hub setting: ${key}` };
            if (value === undefined || value === null || value === '') continue;
            const approved = await approveServiceUrl(HUB_URL_LABELS[key], current[key], value);
            if (approved.error) return { success: false, error: approved.error };
            updates[key] = approved.url;
        }
        const configPath = path.join(app.getPath('userData'), 'config.json');
        const existing = fs.existsSync(configPath)
            ? JSON.parse(fs.readFileSync(configPath, 'utf8'))
            : {};
        existing.hub = { ...DEFAULT_HUB_CONFIG, ...(existing.hub || {}), ...updates };
        fs.writeFileSync(configPath, JSON.stringify(existing, null, 2));
        logInfo(`saved hub config: ${JSON.stringify(existing.hub)}`);
        return { success: true, hub: existing.hub };
    } catch (e) {
        logError(`save-hub-config failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

registerSafe('backup-config-get', () => {
    const env = _readEnvFile();
    return {
        repository: env.BACKUP_REPOSITORY || '',
        schedule: env.BACKUP_SCHEDULE || '0 2 * * *',
    };
});

registerSafe('backup-config-save', (_evt, cfg) => {
    // Write BACKUP_REPOSITORY and BACKUP_SCHEDULE to .env.
    // Do not touch BACKUP_PASSWORD — that is generated by phase-env.sh.
    return { success: true };
});

registerSafe('backup-test-remote', async () => {
    // Run `scripts/backup.sh --remote --dry-run` (or a small `restic snapshots`
    // wrapper) and return the result. Start with a shell-out to the script.
    return { ok: false, message: 'not implemented' };
});

registerSafe('backup-run-remote', async () => {
    // Spawn `scripts/backup.sh --remote` and stream output to the renderer.
    return { success: true };
});

// -----------------------------------------------------------------------------
// Auto-Updater
// -----------------------------------------------------------------------------

// The feed is app-update.yml, which electron-builder writes from
// build.publish in package.json (GitHub Releases). Only published releases
// are offered: CI uploads to a draft, a maintainer publishes it (issue #99).
// Returns false when this install cannot update itself (updater.js says why).
//
// Installing is automatic too (ADR-041): a downloaded update installs
// silently at the next quit or restart. The Launcher never restarts by
// itself: after 24 h the page shows a non-blocking "Restart to finish the
// update" notice (updater.noticeDue), and only the person's "Restart now"
// installs it sooner. Settings shows the state (update-state-get).
let updateDownloadedAt = null;
let updateReadyVersion = null;
let updateInstalling = false;
let updateNoticeTimer = null;
// What Settings shows: whether updates are on (and why not), and the
// last thing the updater did.
const updateState = { enabled: false, reason: '', status: 'idle', version: null, error: null, checkedAt: null, percent: null };
let nodeChatsInFlight = 0;
const nodeDownloadIds = new Set();

// Records a NODE download the Launcher started, so an automatic update
// waits for it (ADR-041). Every handler that calls the daemon's download
// passes its answer through here (test/download-holds-update.test.js).
function trackNodeDownload(r) {
    if (r && r.success && r.data && typeof r.data.id === 'string') nodeDownloadIds.add(r.data.id);
    return r;
}

function installUpdateNow(reason) {
    if (updateInstalling || updateDownloadedAt === null) return false;
    updateInstalling = true;
    logInfo(`[updater] installing ${updateReadyVersion || 'the downloaded update'} (${reason})`);
    // Stop the Node daemon this Launcher spawned first: on Windows the
    // installer cannot replace nettrades-netsvc.exe or llama-server.exe
    // while they run. An installed service is a separate copy and keeps
    // running.
    nodeQuitting = true;
    stopNodeDaemon()
        .catch((e) => logError(`Stopping the Node daemon before the update failed: ${e.message}`))
        .finally(() => autoUpdater.quitAndInstall(true, true)); // silent, then start the new version
    return true;
}

// A chat or a model download the daemon is still running.
async function nodeBusy() {
    if (nodeChatsInFlight > 0) return true;
    if (!nodeHandle) return false; // no daemon: nothing can be running
    for (const id of [...nodeDownloadIds]) {
        const r = await nodeCall((c) => c.downloadStatus(id));
        if (r.success && r.data && r.data.state === 'running') return true;
        nodeDownloadIds.delete(id); // done, failed or unknown
    }
    return false;
}

// The notice: once a downloaded update has waited 24 h, tell the page.
function sendUpdateNoticeIfDue() {
    if (updater.noticeDue({ downloadedAt: updateDownloadedAt, now: Date.now() })) {
        mainWindow?.webContents.send('update-status', { status: 'notice', version: updateReadyVersion });
    }
}

function setupAutoUpdater() {
    const support = updater.updateSupport({
        isPackaged: app.isPackaged,
        platform: process.platform,
        env: process.env,
        resourcesPath: process.resourcesPath,
        policy: updater.managedPolicy({ platform: process.platform }),
    });
    updateState.enabled = support.enabled;
    updateState.reason = support.enabled ? '' : support.reason;
    if (!support.enabled) {
        logInfo(`Auto-update off: ${support.reason}`);
        return false;
    }
    autoUpdater.autoDownload = true;
    // Linux: nothing installs on quit until the signed metadata has been
    // checked in 'update-downloaded' (#193).
    autoUpdater.autoInstallOnAppQuit = process.platform !== 'linux';
    autoUpdater.logger = {
        info: (m) => logInfo(`[updater] ${m}`),
        warn: (m) => logInfo(`[updater] ${m}`),
        error: (m) => logError(`[updater] ${m}`),
        debug: () => { },
    };

    autoUpdater.on('checking-for-update', () => {
        Object.assign(updateState, { status: 'checking', error: null, checkedAt: new Date().toISOString() });
        mainWindow?.webContents.send('update-status', { status: 'checking' });
    });

    autoUpdater.on('update-available', (info) => {
        Object.assign(updateState, { status: 'downloading', version: info && info.version, percent: 0 });
        mainWindow?.webContents.send('update-status', {
            status: 'available',
            version: info.version,
            releaseNotes: info.releaseNotes,
        });
    });

    autoUpdater.on('update-not-available', () => {
        if (updateDownloadedAt === null) Object.assign(updateState, { status: 'uptodate', version: null, percent: null });
        mainWindow?.webContents.send('update-status', { status: 'uptodate' });
    });

    autoUpdater.on('download-progress', (progress) => {
        updateState.percent = Math.round(progress.percent);
        mainWindow?.webContents.send('update-progress', {
            percent: progress.percent,
            bytesPerSecond: progress.bytesPerSecond,
            transferred: progress.transferred,
            total: progress.total,
        });
    });

    autoUpdater.on('update-downloaded', async (info) => {
        if (process.platform === 'linux') {
            // #193: the release metadata must carry a valid signature from the
            // release key, and the downloaded file must match it.
            const checked = await updateSignature.checkDownloadedUpdate({
                version: info && info.version,
                downloadedFile: info && info.downloadedFile,
                arch: process.arch,
                publicKey: UPDATE_SIGNING_PUBLIC_KEY,
            });
            if (!checked.ok) {
                logError(`[updater] refusing the downloaded update: ${checked.reason}`);
                Object.assign(updateState, { status: 'error', error: `Update not installed: ${checked.reason}` });
                mainWindow?.webContents.send('update-status', {
                    status: 'error',
                    error: `Update not installed: ${checked.reason}`,
                });
                return;
            }
            logInfo('[updater] update metadata signature verified');
            autoUpdater.autoInstallOnAppQuit = true;
        }
        if (updateDownloadedAt === null) updateDownloadedAt = Date.now();
        updateReadyVersion = (info && typeof info.version === 'string') ? info.version : null;
        Object.assign(updateState, { status: 'downloaded', version: updateReadyVersion, percent: null, error: null });
        logInfo(`[updater] ${updateReadyVersion || 'update'} downloaded; it installs when the app quits`);
        mainWindow?.webContents.send('update-status', { status: 'downloaded', version: updateReadyVersion });
        if (!updateNoticeTimer) {
            updateNoticeTimer = setInterval(sendUpdateNoticeIfDue, updater.NOTICE_CHECK_INTERVAL_MS);
        }
    });

    autoUpdater.on('error', (err) => {
        Object.assign(updateState, { status: 'error', error: err.message });
        mainWindow?.webContents.send('update-status', {
            status: 'error',
            error: err.message,
        });
    });

    // Check for updates every 6 hours
    setInterval(checkForUpdatesSafe, updater.CHECK_INTERVAL_MS);
    return true;
}

// checkForUpdates() rejects on network errors; the 'error' event already
// reports them, so only log here instead of leaving an unhandled rejection.
function checkForUpdatesSafe() {
    autoUpdater.checkForUpdates().catch((e) => logError(`Update check failed: ${e.message}`));
}

// -----------------------------------------------------------------------------
// Virtual Environment Check
// -----------------------------------------------------------------------------

function checkVirtualEnvironment() {
    const venvActivate = path.join(VENV_DIR, 'bin', 'activate');
    if (!fs.existsSync(venvActivate) && app.isPackaged) {
        // An installed Launcher looks for .venv inside its own (read-only)
        // resources folder, where it can never exist. Only the Docker/dev
        // features use it, and they check for it when used. The Node
        // (models, chat) does not need it, so do not greet every user of the
        // installer with a modal telling them to run a deployment script.
        logInfo(`No Python virtual environment at ${VENV_DIR}: only the Docker/dev features need it (./scripts/nettrades-setup.sh dev from a checkout).`);
        return;
    }
    if (!fs.existsSync(venvActivate)) {
        logError(`Virtual environment not found at ${VENV_DIR}`);
        logInfo('Please run Phase 1 first: ./scripts/nettrades-setup.sh dev');
        dialog.showMessageBox({
            type: 'warning',
            title: 'Virtual Environment Not Found',
            message: 'The Python virtual environment is not set up. Please run the deployment script first.',
            detail: `Expected: ${VENV_DIR}`,
            buttons: ['OK'],
        });
    } else {
        logSuccess(`Virtual environment found at ${VENV_DIR}`);
    }
}

// -----------------------------------------------------------------------------
// Node Discovery (mDNS/Avahi)
// -----------------------------------------------------------------------------

function startNodeDiscovery() {
    // Use bonjour for mDNS discovery
    try {
        const bonjour = require('bonjour')();

        // The name this Launcher announces itself under (published below).
        // Discovery sees our own announcement too; it is not another node.
        const ownServiceName = `NETTRADES-${crypto.randomBytes(4).toString('hex')}`;

        // Discover NETTRADES nodes
        bonjour.find({ type: 'nettrades' }, (service) => {
            if (service.name === ownServiceName) return;
            const nodeId = `${service.name}-${service.host}`;
            if (!discoveredNodes.has(nodeId)) {
                discoveredNodes.set(nodeId, {
                    name: service.name,
                    host: service.host,
                    port: service.port,
                    addresses: service.addresses,
                    txt: service.txt || {},
                    firstSeen: Date.now(),
                    lastSeen: Date.now(),
                });
                mainWindow?.webContents.send('node-discovered', {
                    name: service.name,
                    host: service.host,
                    port: service.port,
                    addresses: service.addresses,
                });
                logInfo(`Node discovered: ${service.name} at ${service.host}:${service.port}`);
            } else {
                const node = discoveredNodes.get(nodeId);
                node.lastSeen = Date.now();
            }
        });

        // Also broadcast our own service
        const serverIP = getServerIP();
        bonjour.publish({
            name: ownServiceName,
            type: 'nettrades',
            port: 3002,
            host: serverIP,
            txt: {
                version: app.getVersion(),
                platform: process.platform,
                // role=hub tells other Launchers on the network that this
                // service is a Coordinator, not another NODE. GPU workers
                // don't use mDNS: they are given the Coordinator's address
                // and pin its certificate at enrolment (#322).
                role: 'hub',
                gpus: '0',
                backend: ENTERPRISE_BACKEND,
            },
        });
        logInfo(`Broadcasting NETTRADES service on ${serverIP}:3002`);

        // Clean up stale nodes (not seen for 60 seconds)
        setInterval(() => {
            const now = Date.now();
            for (const [id, node] of discoveredNodes) {
                if (now - node.lastSeen > 60000) {
                    discoveredNodes.delete(id);
                    mainWindow?.webContents.send('node-lost', { id });
                }
            }
        }, 30000);
    } catch (error) {
        logError(`mDNS discovery error: ${error.message}`);
    }
}

function getServerIP() {
    try {
        const interfaces = os.networkInterfaces();
        for (const name of Object.keys(interfaces)) {
            for (const iface of interfaces[name]) {
                if (iface.family === 'IPv4' && !iface.internal) {
                    return iface.address;
                }
            }
        }
    } catch {}
    return 'localhost';
}

// -----------------------------------------------------------------------------
// Helper: Check if a phase is complete (idempotency check)
// -----------------------------------------------------------------------------

function isPhaseComplete(phaseNumber) {
    const markerFile = path.join(PHASE_MARKER_DIR, `.phase-${phaseNumber}-complete`);
    return fs.existsSync(markerFile);
}

// -----------------------------------------------------------------------------
// Helper: Check if the platform is already fully set up
// -----------------------------------------------------------------------------

function isPlatformSetup() {
    // Check if Phase 1 and Phase 2 are complete (minimum for a working dev environment)
    return isPhaseComplete(1) && isPhaseComplete(2);
}

// -----------------------------------------------------------------------------
// Helper: Detect deployment mode (hub/spoke/addon)
// -----------------------------------------------------------------------------

function detectDeploymentMode() {
    // Check for hub marker
    const hubMarker = path.join(PROJECT_ROOT, '.nettrades_hub');
    if (fs.existsSync(hubMarker)) {
        return 'hub';
    }

    // Check for Odoo
    let hasOdoo = false;
    try {
        const result = execSync('which odoo 2>/dev/null || echo ""', { encoding: 'utf8' });
        if (result.trim()) hasOdoo = true;
    } catch (e) {}
    if (!hasOdoo) {
        try {
            const result = execSync('ps aux | grep -v grep | grep -q odoo', { encoding: 'utf8' });
            if (result.trim()) hasOdoo = true;
        } catch (e) {}
    }

    // Check for sub-hub on network (via mDNS cache)
    let subHubFound = false;
    for (const [id, node] of discoveredNodes) {
        if (node.txt && node.txt.role === 'hub') {
            subHubFound = true;
            break;
        }
    }

    if (subHubFound) return 'spoke';
    else if (hasOdoo) return 'addon';
    else return 'hub';
}

// =============================================================================
// IPC HANDLERS – All handlers are registered once via registerSafe()
// =============================================================================

// ─────────────────────────────────────────────────────────────────────────────
// Platform & System
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-platform', () => {
    return {
        platform: process.platform,
        arch: process.arch,
        version: app.getVersion(),
        projectRoot: PROJECT_ROOT,
        modelsDir: MODELS_DIR,
        venvDir: VENV_DIR,
        envFile: ENV_FILE,
        isPackaged: isPackaged,
        tenantTypes: Object.values(TENANT_TYPES),
        proxyUrl: PROXY_URL,
        backend: ENTERPRISE_BACKEND,
        deploymentMode: detectDeploymentMode(),
    };
});

registerSafe('get-project-root', () => PROJECT_ROOT);
registerSafe('get-models-dir', () => MODELS_DIR);

registerSafe('is-platform-setup', () => isPlatformSetup());

registerSafe('get-deployment-mode', () => detectDeploymentMode());

registerSafe('get-proxy-url', () => PROXY_URL);

registerSafe('get-enterprise-backend', () => ENTERPRISE_BACKEND);

registerSafe('set-enterprise-backend', (event, backend) => {
    const validBackends = ['odoo', 'salesforce', 'sap', 'oracle'];
    if (!validBackends.includes(backend)) {
        return { success: false, error: `Invalid backend: ${backend}. Valid: ${validBackends.join(', ')}` };
    }
    ENTERPRISE_BACKEND = backend;
    saveProxyUrlToConfig(PROXY_URL, backend);
    return { success: true, backend: ENTERPRISE_BACKEND };
});

// get-server-url handler
registerSafe('get-server-url', () => {
    return PROXY_URL;
});

registerSafe('save-server-url', async (event, url) => {
    if (!url) return { success: false, error: 'No URL provided' };
    const approved = await approveServiceUrl('server URL', PROXY_URL, url);
    if (approved.error) return { success: false, error: approved.error };
    PROXY_URL = approved.url;
    saveProxyUrlToConfig(PROXY_URL, ENTERPRISE_BACKEND);
    return { success: true };
});

// ─────────────────────────────────────────────────────────────────────────────
// QUICK SETUP
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('run-quick-setup', async (event) => {
    if (installProcess) {
        return { success: false, error: 'Setup already in progress' };
    }

    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'nettrades-setup.sh');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Setup script not found: ${scriptPath}` };
    }

    // Check if already set up – if so, just run the upgrade/repair
    const alreadySetup = isPlatformSetup();

    return new Promise((resolve) => {
        // Build the command: always run with --force --auto for idempotency
        // If already setup, we still run to ensure everything is up-to-date (safe to re-run)
        logInfo(`Starting quick setup: ${scriptPath} all --force --auto`);
        logInfo(`Platform previously setup: ${alreadySetup}`);

        installProcess = spawn('bash', [scriptPath, 'all', '--force', '--auto'], {
            cwd: PROJECT_ROOT,
            env: { ...process.env },
            shell: false,
        });

        let output = '';
        let errorOutput = '';

        installProcess.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stdout', data: text });
            // Parse progress from phase names
            if (text.includes('Phase 0')) {
                deploymentProgress = 10;
                mainWindow?.webContents.send('install-progress', { progress: 10, phase: 'System Preparation' });
            } else if (text.includes('Phase 1')) {
                deploymentProgress = 30;
                mainWindow?.webContents.send('install-progress', { progress: 30, phase: 'Development Environment' });
            } else if (text.includes('Phase 2')) {
                deploymentProgress = 50;
                mainWindow?.webContents.send('install-progress', { progress: 50, phase: 'Deployment' });
            } else if (text.includes('Phase 3')) {
                deploymentProgress = 70;
                mainWindow?.webContents.send('install-progress', { progress: 70, phase: 'Kubernetes Scaling' });
            } else if (text.includes('Phase 4')) {
                deploymentProgress = 85;
                mainWindow?.webContents.send('install-progress', { progress: 85, phase: 'Module Installation' });
            } else if (text.includes('Phase 5')) {
                deploymentProgress = 95;
                mainWindow?.webContents.send('install-progress', { progress: 95, phase: 'Monitoring Setup' });
            } else if (text.includes('Setup Complete')) {
                deploymentProgress = 100;
                mainWindow?.webContents.send('install-progress', { progress: 100, phase: 'Complete!' });
            }
        });

        installProcess.stderr.on('data', (data) => {
            const text = data.toString();
            errorOutput += text;
            mainWindow?.webContents.send('install-output', { type: 'stderr', data: text });
        });

        installProcess.on('close', (code) => {
            installProcess = null;
            isDeploying = false;
            deploymentProgress = 100;
            if (code === 0) {
                logSuccess('Quick setup completed successfully');
                resolve({ success: true, output, alreadySetup });
            } else {
                logError(`Quick setup failed with code ${code}`);
                resolve({ success: false, error: errorOutput || `Process exited with code ${code}` });
            }
        });

        installProcess.on('error', (err) => {
            installProcess = null;
            isDeploying = false;
            logError(`Quick setup error: ${err.message}`);
            resolve({ success: false, error: err.message });
        });
    });
});


// ──────────────────────────────────────────────────────────────────────────
// NETTRADES Node daemon (issue #70, ADR-030)
//
// The Launcher spawns the Go daemon; the daemon spawns llama-server. The
// renderer never sees the API token: every call goes through these handlers,
// which hold the NodeClient in the main process. See node-daemon.js.
// WireGuard (formerly the netsvc named pipe) is part of the same API.
// ──────────────────────────────────────────────────────────────────────────

let nodeHandle = null; // { client, child, addr, tokenSource, health } once the daemon is up
let nodeStarting = null;
let nodeQuitting = false;
let nodeLastError = null; // shown in the dashboard, not only in the log

function startNodeDaemon() {
    if (nodeHandle) return Promise.resolve(nodeHandle);
    if (nodeStarting) return nodeStarting;
    const bin = nodeDaemon.daemonBinary({ resourcesPath: process.resourcesPath });
    nodeStarting = nodeDaemon.ensureDaemon({
        bin,
        spawnOpts: { onLog: (l) => logInfo(`[node] ${l}`) },
    }).then((h) => {
        nodeHandle = h;
        nodeLastError = null;
        logInfo(`Node daemon ready on ${h.addr} (${h.child ? 'spawned by Launcher' : 'already running'}, token from ${h.tokenSource})`);
        if (h.child) h.child.on('exit', () => { nodeHandle = null; });
        return h;
    }).catch((e) => {
        nodeLastError = e.message;
        throw e;
    }).finally(() => { nodeStarting = null; });
    return nodeStarting;
}

async function stopNodeDaemon() {
    const h = nodeHandle;
    nodeHandle = null;
    // Only stop a daemon this Launcher started; an installed OS service keeps running.
    if (!h || !h.child) return;
    const exited = new Promise((resolve) => h.child.once('exit', resolve));
    try { await h.client.shutdown(); } catch (_) { /* fall through to kill */ }
    const t = setTimeout(() => { try { h.child.kill(); } catch (_) { } }, 30000);
    await exited;
    clearTimeout(t);
}

async function nodeCall(fn) {
    try {
        const h = await startNodeDaemon();
        const r = await fn(h.client);
        if (r.status === 401) {
            // The token changed (service reinstalled, keychain reset): re-select once.
            nodeHandle = null;
            const h2 = await startNodeDaemon();
            const r2 = await fn(h2.client);
            return { success: r2.status >= 200 && r2.status < 300, status: r2.status, data: r2.json };
        }
        return { success: r.status >= 200 && r.status < 300, status: r.status, data: r.json };
    } catch (e) {
        return { success: false, error: e.message };
    }
}

// Status for the dashboard: never throws, always says why when it is down.
registerSafe('node-status', async () => {
    const r = await nodeCall((c) => c.health());
    const h = nodeHandle;
    const tokenBackend = r.data && r.data.token_backend;
    return {
        ...r,
        error: r.error || nodeLastError || undefined,
        spawnedByLauncher: !!(h && h.child),
        service: !!(r.data && r.data.service),
        tokenSource: h ? h.tokenSource : undefined,
        address: r.success && h ? h.addr : undefined, // where programs on this computer reach it
        // The installed service is a different version from the bundle this
        // Launcher ships (e.g. after a Launcher auto-update): offer "Update".
        updateAvailable: nodeDaemon.serviceUpdateAvailable(r.data,
            nodeDaemon.bundledVersion(nodeDaemon.daemonBinary({ resourcesPath: process.resourcesPath }))),
        // A plaintext token outside service mode means no keychain was found.
        tokenWarning: tokenBackend === 'file' && !(r.data && r.data.service)
            ? 'No OS keychain was available, so the Node API token is stored in a private file (mode 0600). Install a keyring (e.g. gnome-keyring) for stronger protection.'
            : undefined,
    };
});
registerSafe('node-start', async () => nodeCall((c) => c.health()));
registerSafe('node-gpus', async () => nodeCall((c) => c.gpus()));
registerSafe('node-models', async () => nodeCall((c) => c.models()));
// Where this NODE may get models (#310): the daemon's policy, read for each
// download, so a change from the Coordinator applies to the next one. A
// refused download answers with the organisation's rule (model-source.js);
// an unreadable policy is cache only, so nothing downloads.
async function modelSourceGate(want) {
    const source = modelSource.inForce(await nodeCall((c) => c.policyGet()));
    const refused = modelSource.refusal(source, want);
    if (!refused) return null;
    logInfo(`[node] download refused by the model source in force (${source})`);
    return { success: false, setByOrganisation: true, modelSource: source, error: refused };
}

registerSafe('node-model-download', async (_, req) => {
    if (!req || typeof req.url !== 'string' || typeof req.filename !== 'string') {
        return { success: false, error: 'url and filename are required' };
    }
    // A download by address is a download from the internet.
    const refused = await modelSourceGate('internet');
    if (refused) return refused;
    const sha = typeof req.sha256 === 'string' ? req.sha256 : '';
    // allow_unverified must be an explicit user choice in the UI, never a default.
    const r = await nodeCall((c) => c.download(req.url, req.filename, sha, req.allowUnverified === true));
    // Remembered so an automatic update never restarts during a download.
    return trackNodeDownload(r);
});
const validDownloadId = (id) => typeof id === 'string' && /^[0-9a-f]{16}$/.test(id);
const BAD_DOWNLOAD_ID = { success: false, error: 'invalid download id' };
registerSafe('node-model-download-status', async (_, id) => {
    if (!validDownloadId(id)) return BAD_DOWNLOAD_ID;
    return nodeCall((c) => c.downloadStatus(id));
});

// Every download the daemon knows, for the Models screen and the bar at the
// bottom of the window. Each has the name a person knows the model by, the
// site it comes from, and its id in our catalogue, if it is there.
registerSafe('node-downloads', async () => {
    const r = withNodeError(await nodeCall((c) => c.downloads()));
    if (!r.success) return { success: false, error: r.error, downloads: [], freeBytes: -1 };
    const jobs = r.data && Array.isArray(r.data.downloads) ? r.data.downloads : [];
    return { success: true, freeBytes: r.data && Number.isFinite(r.data.free_bytes) ? r.data.free_bytes : -1,
        downloads: jobs.map((j) => ({ ...j, name: modelCatalog.nameOf(j.filename), site: downloadSites.siteOf(j.from),
            entry: (modelCatalog.byFile(j.filename, j.sha256) || { id: null }).id })) };
});
registerSafe('node-download-pause', async (_, id) => {
    if (!validDownloadId(id)) return BAD_DOWNLOAD_ID;
    return withNodeError(await nodeCall((c) => c.downloadPause(id)));
});
// Continuing sends a request to the site again, so the same rules apply as
// for starting: the organisation's model source, and for a model that isn't
// in our catalogue also the switch for the model search.
registerSafe('node-download-resume', async (_, id) => {
    if (!validDownloadId(id)) return BAD_DOWNLOAD_ID;
    const known = withNodeError(await nodeCall((c) => c.downloadStatus(id)));
    if (!known.success) return known;
    const ours = !!modelCatalog.byFile(known.data.filename, known.data.sha256);
    if (!ours && !modelSearchEnabled()) return SEARCH_OFF;
    const refused = await modelSourceGate(ours ? 'catalogue' : 'internet');
    if (refused) return refused;
    const r = await nodeCall((c) => c.downloadResume(id));
    trackNodeDownload(r);
    return withNodeError(r);
});
// Takes a download off the list. What has arrived of an unfinished one is deleted.
registerSafe('node-download-remove', async (_, id) => {
    if (!validDownloadId(id)) return BAD_DOWNLOAD_ID;
    return withNodeError(await nodeCall((c) => c.downloadRemove(id)));
});
// Deletes a model from this computer; the daemon stops it first.
registerSafe('node-model-delete', async (_, model) => {
    if (typeof model !== 'string' || !NODE_MODEL_RE.test(model)) return { success: false, error: 'invalid model name' };
    const r = withNodeError(await nodeCall((c) => c.deleteModel(model)));
    if (r.success) logInfo(`[node] deleted the model ${model}`);
    return r;
});

// What this computer has, for "Runs well on this computer" (model-fit.js).
// It doesn't change while it runs, so an answer is kept for a minute; one
// that could not be read is asked for again.
let computerKnown = { at: 0, value: null };
async function thisComputer() {
    if (computerKnown.value && Date.now() - computerKnown.at < 60_000) return computerKnown.value;
    const r = withNodeError(await nodeCall((c) => c.gpus()));
    const value = { gpuResult: r.success ? r.data : null, gpuError: r.success ? '' : r.error, totalRamBytes: os.totalmem() };
    if (modelFit.unreadable(value.gpuResult, value.gpuError) === null) computerKnown = { at: Date.now(), value };
    return value;
}

// Streamed chat with the model on this computer (#347). The page names the
// stream with an id it made (a UUID); text comes back as 'node-chat-text'
// events { id, text, reasoning } to the window that asked (reasoning is a
// reasoning model's thinking, shown apart from the answer), batched every
// CHAT_TEXT_BATCH_MS so a fast model cannot flood the IPC channel. The
// handler resolves with the whole answer when the stream ends, and
// 'node-chat-stop' ends it early (Stop), which closes the request so the
// daemon and llama-server stop generating. The daemon token stays in this
// process; the page sends only the chat body and gets only text.
const CHAT_STREAM_ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const CHAT_TEXT_BATCH_MS = 40;
const nodeChatStreams = new Map(); // `${webContents id}:${stream id}` -> AbortController

registerSafe('node-chat-stream', async (event, id, body) => {
    if (typeof id !== 'string' || !CHAT_STREAM_ID_RE.test(id)) return { success: false, error: 'invalid stream id' };
    if (!body || typeof body !== 'object' || Array.isArray(body)) return { success: false, error: 'chat body must be an object' };
    // A chat naming a model the daemon has not loaded makes it load that
    // model: the VRAM admission check first, as for node-chat (#28).
    if (typeof body.model === 'string' && body.model) {
        const refused = await nodeAdmissionGate(body.model);
        if (refused) return refused;
    }
    const sender = event.sender;
    const key = `${sender.id}:${id}`;
    if (nodeChatStreams.has(key)) return { success: false, error: 'a stream with this id is already running' };
    const ac = new AbortController();
    nodeChatStreams.set(key, ac);
    // A window that closes or reloads mid-answer stops its stream.
    // (Electron 45 passes did-start-navigation one event with isMainFrame
    // and isSameDocument: only a real reload or navigation of the page
    // counts, never an in-page one or a sub-frame.)
    const onGone = () => ac.abort();
    const onNavigate = (e) => { if (!e || (e.isMainFrame !== false && !e.isSameDocument)) ac.abort(); };
    sender.once('destroyed', onGone);
    sender.once('render-process-gone', onGone);
    sender.on('did-start-navigation', onNavigate);

    let pending = '';
    let pendingThink = '';
    let batch = null;
    let sent = false;
    const flush = () => {
        batch = null;
        if ((pending || pendingThink) && !sender.isDestroyed()) {
            sender.send('node-chat-text', { id, text: pending, reasoning: pendingThink });
            sent = true;
        }
        pending = '';
        pendingThink = '';
    };
    const later = () => { if (!batch) batch = setTimeout(flush, CHAT_TEXT_BATCH_MS); };
    const onText = (t) => { pending += t; later(); };
    const onReasoning = (t) => { pendingThink += t; later(); };

    nodeChatsInFlight += 1; // an automatic update never restarts mid-answer
    try {
        let r;
        try {
            const h = await startNodeDaemon();
            r = await h.client.chatStream(body, { signal: ac.signal, onText, onReasoning });
            if (r.status === 401 && !sent && !r.content) {
                // The token changed (service reinstalled, keychain reset):
                // choose it again once, as nodeCall does.
                nodeHandle = null;
                const h2 = await startNodeDaemon();
                r = await h2.client.chatStream(body, { signal: ac.signal, onText, onReasoning });
            }
        } catch (e) {
            r = { success: false, error: e.message, content: '' };
        }
        clearTimeout(batch);
        flush();
        if (r.stopped) logInfo(`[node] chat stopped by the user after ${r.content.length} characters`);
        else if (!r.success) logInfo(`[node] streamed chat failed: ${String(r.error).slice(0, 200)}`);
        return r;
    } finally {
        nodeChatsInFlight -= 1;
        nodeChatStreams.delete(key);
        sender.removeListener('destroyed', onGone);
        sender.removeListener('render-process-gone', onGone);
        sender.removeListener('did-start-navigation', onNavigate);
    }
});

registerSafe('node-chat-stop', async (event, id) => {
    if (typeof id !== 'string' || !CHAT_STREAM_ID_RE.test(id)) return { success: false, error: 'invalid stream id' };
    const ac = nodeChatStreams.get(`${event.sender.id}:${id}`);
    if (!ac) return { success: false, error: 'no such stream' };
    ac.abort();
    return { success: true };
});

// The "Restart to finish the update" notice (page.js), and its state when
// the page loads: notice is true once the update has waited 24 h.
registerSafe('get-update-status', async () => ({
    downloaded: updateDownloadedAt !== null,
    version: updateReadyVersion,
    notice: updater.noticeDue({ downloadedAt: updateDownloadedAt, now: Date.now() }),
}));
// Settings: whether automatic updates are on (and why not), the version
// running and the updater's last state. Read-only: turning updates off is
// for administrators (updater.managedPolicy, ADR-041).
registerSafe('update-state-get', async () => ({
    success: true,
    current: app.getVersion(),
    ...updateState,
    downloaded: updateDownloadedAt !== null,
    notice: updater.noticeDue({ downloadedAt: updateDownloadedAt, now: Date.now() }),
}));
// The only way the Launcher restarts into an update before the next quit:
// the person's "Restart now". It waits for a running chat or model download.
registerSafe('install-update-now', async () => {
    if (updateDownloadedAt === null) return { success: false, error: 'No update has been downloaded yet.' };
    if (await nodeBusy()) {
        return { success: false, error: 'A chat or a model download is still running. Restart when it has finished.' };
    }
    return { success: installUpdateNow('the user chose Restart now') };
});

// ──────────────────────────────────────────────────────────────────────────
// VRAM admission (issue #28). See vram-admission.js for the rules. Only a
// measured shortfall refuses; any telemetry failure allows (fail-open).
// The override ("Allow models that may not fit") is an explicit user
// setting, stored in <userData>/config.json, off by default.
// ──────────────────────────────────────────────────────────────────────────

// Same rule as the daemon (nettrades-netsvc/internal/engine modelNameRE).
const NODE_MODEL_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,200}\.[gG][gG][uU][fF]$/;

function nodeAdmissionOverride() {
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        if (!fs.existsSync(configPath)) return false;
        return JSON.parse(fs.readFileSync(configPath, 'utf8')).nodeAllowOversizedModels === true;
    } catch (e) {
        logError(`Reading the model-size override failed (treated as off): ${e.message}`);
        return false;
    }
}

// The daemon checks memory itself before every load (#102), so "Allow
// models that may not fit" is the daemon's memory_check setting: 'off' when
// the box is ticked, unset (the default, Balanced) when not. A box ticked
// before the daemon had the setting is brought over here, once; an
// organisation that requires the check keeps it (the daemon answers 409).
async function syncOverrideToDaemon(client) {
    if (!nodeAdmissionOverride()) return;
    try {
        const p = await client.policyGet();
        const local = p && p.status === 200 && p.json && p.json.local ? p.json.local.memory_check : undefined;
        if (p && p.status === 200 && local !== 'off') {
            const r = await client.policySet({ memory_check: 'off' });
            if (r.status !== 200) logInfo(`[node] "Allow models that may not fit" not applied: ${nodeErrorMessage(r)}`);
        }
    } catch (e) {
        logInfo(`[node] "Allow models that may not fit" not applied: ${e.message}`);
    }
}

// Returns null to go ahead, or the IPC result that refuses the load.
async function nodeAdmissionGate(model) {
    let r;
    try {
        const h = await startNodeDaemon();
        await syncOverrideToDaemon(h.client);
        r = await vramAdmission.evaluate(h.client, model, {
            override: nodeAdmissionOverride(),
            totalRamBytes: os.totalmem(),
            log: (l) => logInfo(`[node] ${l}`),
        });
    } catch (e) {
        // Fail-open: evaluate() does not throw, but the daemon may not start.
        // The chat itself will then report that error.
        logInfo(`[node] VRAM admission skipped for ${model}: ${e.message}`);
        return null;
    }
    if (r.decision === 'refuse') {
        logInfo(`[node] refused to load ${model}: ${r.message}`);
        return { success: false, status: 409, error: r.message, admission: r };
    }
    return null;
}

// Badges for the Models tab: every downloaded model, green / amber / red.
registerSafe('node-model-admission', async () => {
    try {
        const h = await startNodeDaemon();
        const override = nodeAdmissionOverride();
        const r = await vramAdmission.evaluateAll(h.client, {
            override, totalRamBytes: os.totalmem(), log: (l) => logInfo(`[node] ${l}`),
        });
        const computer = await thisComputer();
        const files = (r.models || []).map((m) => m.id);
        const names = files.map(modelCatalog.nameOf);
        const models = (r.models || []).map((m, i) => {
            const entry = modelCatalog.byFile(m.id);
            const quant = entry ? entry.quant : hfSearch.quantOf(m.id);
            // Two versions of one model: the name says which is which.
            const twice = names.indexOf(names[i]) !== names.lastIndexOf(names[i]);
            return { ...m, name: twice ? `${names[i]} (${quant || m.id})` : names[i], quant, version: modelFit.versionText(quant),
                maker: entry ? entry.maker : null, licence: entry ? entry.licence : null, about: entry ? entry.about : null,
                suit: modelFit.suit(entry ? { ...entry, approx_size_bytes: m.size_bytes } : modelFit.asEntry({ filename: m.id, size_bytes: m.size_bytes }), computer) };
        });
        return { success: r.ok, error: r.error, models, budget: r.budget, gpuError: r.gpuError, loaded: r.loaded, override };
    } catch (e) {
        return { success: false, error: e.message, models: [] };
    }
});

// "Start" on a model card: check, then load it with a 1-token chat (the
// daemon loads a model on the first chat that names it).
registerSafe('node-load-model', async (_, model) => {
    if (typeof model !== 'string' || !NODE_MODEL_RE.test(model)) return { success: false, error: 'invalid model name' };
    const refused = await nodeAdmissionGate(model);
    if (refused) return refused;
    const r = await nodeCall((c) => c.chat({ model, messages: [{ role: 'user', content: 'Hi' }], max_tokens: 1 }));
    // Show the daemon's reason (e.g. "llama-server did not become ready")
    // rather than a bare failure. The daemon answers {"error":{"message","code"}}.
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    return r;
});

// Stop the loaded model (Launcher retest A4). With no daemon running there is
// nothing loaded: answer without starting one just to unload.
registerSafe('node-unload-model', async () => {
    if (!nodeHandle) return { success: true, data: { unloaded: null } };
    const r = await nodeCall((c) => c.unloadModel());
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    return r;
});

// ──────────────────────────────────────────────────────────────────────────
// Model catalogue → Node download. The renderer sends only a catalogue id;
// the URL, file name and SHA-256 come from model-catalog.js. The daemon does
// the download (https only, no private targets, .part + rename, SHA-256
// check). Without a pinned SHA-256 the user must confirm in a native dialog
// (the renderer cannot set allow_unverified on its own).
// ──────────────────────────────────────────────────────────────────────────

registerSafe('node-catalog', async () => {
    const dockerScript = path.join(PROJECT_ROOT, 'scripts', 'download-model.sh');
    const dockerAvailable = process.platform !== 'win32' && fs.existsSync(dockerScript);
    const base = modelCatalog.CATALOG.map((e) => ({ id: e.id, name: e.name, quant: e.quant, version: modelFit.versionText(e.quant),
        filename: e.filename, recommended: e.recommended,
        maker: e.maker, about: e.about, licence: e.licence, sha256: e.sha256,
        verified: !!e.sha256, approx_size_bytes: e.approx_size_bytes, docker: e.docker,
        sources: e.sources.map((s) => ({ id: s.id, label: s.label })) }));
    const dockerOnly = modelCatalog.DOCKER_ONLY.map((e) => ({ id: e.id, name: e.name, approx_size_bytes: e.approx_size_bytes, docker: e.docker }));
    try {
        const h = await startNodeDaemon();
        const evals = await vramAdmission.evaluateCatalog(h.client, modelCatalog.CATALOG, {
            override: nodeAdmissionOverride(), totalRamBytes: os.totalmem(), log: (l) => logInfo(`[node] ${l}`),
        });
        const byId = new Map(evals.map((x) => [x.id, x]));
        // The source in force, so the page shows only the downloads it allows (#310).
        const source = modelSource.inForce(await nodeCall((c) => c.policyGet()));
        const computer = await thisComputer();
        const best = firstRun.recommend({ catalog: modelCatalog.CATALOG, ...computer });
        return { success: true, dockerOnly, dockerAvailable, searchEnabled: modelSearchEnabled(),
            entries: base.map((e) => ({ ...e, ...byId.get(e.id), suit: modelFit.suit(modelCatalog.byId(e.id), computer) })),
            recommended: best.entry && best.fits ? best.entry.id : null,
            modelSource: source, modelSourceText: modelSource.describe(source) };
    } catch (e) {
        // No daemon: still show the catalogue, unchecked.
        return { success: true, nodeError: e.message, recommended: null, searchEnabled: modelSearchEnabled(),
            entries: base.map((x) => ({ ...x, badge: 'unknown', downloaded: false, suit: modelFit.suit(null, { gpuError: e.message }),
                message: `The Node is not running (${e.message}).` })), dockerOnly, dockerAvailable };
    }
});

registerSafe('node-catalog-download', async (_, id, sourceId) => {
    const entry = typeof id === 'string' ? modelCatalog.byId(id) : null;
    if (!entry) return { success: false, error: 'unknown catalogue model' };
    const source = modelCatalog.sourceOf(id, sourceId);
    if (!source) return { success: false, error: 'unknown download source' };
    const refused = await modelSourceGate('catalogue');
    if (refused) return refused;
    let allowUnverified = false;
    if (!entry.sha256) {
        const choice = await dialog.showMessageBox(mainWindow || undefined, {
            type: 'warning',
            buttons: ['Cancel', 'Download anyway'],
            defaultId: 0,
            cancelId: 0,
            title: 'Unverified download',
            message: `${entry.name} has no pinned checksum.`,
            detail: `The file cannot be checked against a known SHA-256 after it downloads, so a corrupted or altered file would not be detected.\n\nSource: ${source.label} (${source.url})`,
        });
        if (choice.response !== 1) return { success: false, cancelled: true, error: 'Download cancelled' };
        allowUnverified = true;
        logInfo(`[node] user confirmed an unverified download of ${entry.filename}`);
    }
    const r = await nodeCall((c) => c.download(source.url, entry.filename, entry.sha256 || '', allowUnverified));
    // Remembered so an automatic update never restarts during the download
    // (the catalogue and the first-run welcome both start downloads here).
    trackNodeDownload(r);
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    if (r.success) logInfo(`[node] download ${r.data && r.data.id} started: ${entry.filename} from ${source.label} (${source.url})`);
    return r;
});

/** The daemon's answer with its reason as error, when it refused. */
function withNodeError(r) {
    return r.success || r.error ? r : { ...r, error: nodeErrorMessage(r) };
}

function nodeErrorMessage(r) {
    const e = r && r.data && r.data.error;
    if (e && typeof e.message === 'string' && e.message) return e.message;
    if (typeof e === 'string' && e) return e;
    return `HTTP ${r && r.status}`;
}

registerSafe('node-admission-settings-get', async () => ({ success: true, allowOversizedModels: nodeAdmissionOverride() }));

registerSafe('node-admission-settings-set', async (_, settings) => {
    if (!settings || typeof settings.allowOversizedModels !== 'boolean') {
        return { success: false, error: 'allowOversizedModels must be true or false' };
    }
    // The daemon enforces the check, so the setting goes there first: an
    // organisation that requires the check refuses it (409), and then the
    // box stays as it was.
    try {
        const h = await startNodeDaemon();
        const r = await h.client.policySet({ memory_check: settings.allowOversizedModels ? 'off' : null });
        if (r.status === 409) {
            return { success: false, error: `Your organisation requires the memory check: ${nodeErrorMessage(r)}` };
        }
        if (r.status !== 200) return { success: false, error: nodeErrorMessage(r) };
    } catch (e) {
        return { success: false, error: `The NODE is not running, so the setting was not changed (${e.message}).` };
    }
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        const existing = fs.existsSync(configPath) ? JSON.parse(fs.readFileSync(configPath, 'utf8')) : {};
        existing.nodeAllowOversizedModels = settings.allowOversizedModels;
        fs.writeFileSync(configPath, JSON.stringify(existing, null, 2));
        logInfo(`Model-size override ("Allow models that may not fit") set to ${settings.allowOversizedModels}`);
        return { success: true, allowOversizedModels: settings.allowOversizedModels };
    } catch (e) {
        logError(`Saving the model-size override failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// Simple or Advanced view (#300). Stored in <userData>/config.json as
// viewLevel; see view-level.js. No saved value, or an unreadable file, is
// the Simple view.
registerSafe('view-level-get', async () => {
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        const saved = fs.existsSync(configPath) ? JSON.parse(fs.readFileSync(configPath, 'utf8')).viewLevel : undefined;
        return { success: true, level: ViewLevel.normaliseLevel(saved) };
    } catch (e) {
        logError(`Reading the view setting failed (Simple view used): ${e.message}`);
        return { success: true, level: 'simple' };
    }
});

registerSafe('view-level-set', async (_, level) => {
    if (!ViewLevel.validLevel(level)) {
        return { success: false, error: `the view must be one of ${ViewLevel.LEVELS.join(', ')}` };
    }
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        const existing = fs.existsSync(configPath) ? JSON.parse(fs.readFileSync(configPath, 'utf8')) : {};
        existing.viewLevel = level;
        fs.writeFileSync(configPath, JSON.stringify(existing, null, 2));
        logInfo(`View set to ${level}`);
        return { success: true, level };
    } catch (e) {
        logError(`Saving the view setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// First-run welcome (#302). first-run-get reads the hardware from the NODE
// daemon and recommends a model (first-run.js); the renderer then downloads
// it by catalogue id through node-catalog-download, as the Models screen
// does. firstRunDone in <userData>/config.json records that the welcome
// was finished or skipped; Settings can show it again.
function readLauncherConfig() {
    const configPath = path.join(app.getPath('userData'), 'config.json');
    return fs.existsSync(configPath) ? JSON.parse(fs.readFileSync(configPath, 'utf8')) : {};
}

registerSafe('first-run-get', async () => {
    let done = false;
    try {
        done = readLauncherConfig().firstRunDone === true;
    } catch (e) {
        logError(`Reading the first-run setting failed (welcome shown): ${e.message}`);
    }
    let gpuResult = null;
    let gpuError = '';
    try {
        const r = await nodeCall((c) => c.gpus());
        if (r && r.success) gpuResult = r.data;
        else gpuError = (r && r.error) || 'the NODE did not answer';
    } catch (e) {
        gpuError = e.message;
    }
    // The operational mode, for the welcome's sentence about where questions
    // go. A failure is shown as such; it never becomes a promise.
    let health = null;
    try {
        health = await nodeCall((c) => c.health());
    } catch (e) {
        health = { success: false, error: e.message };
    }
    const totalRamBytes = os.totalmem();
    // macOS counts memory it can give back at once as used, so its free
    // figure would raise a false alarm there.
    const freeRamBytes = process.platform === 'darwin' ? undefined : os.freemem();
    const rec = firstRun.recommend({ catalog: modelCatalog.CATALOG, gpuResult, gpuError, totalRamBytes, freeRamBytes });
    const entry = rec.entry && { id: rec.entry.id, name: rec.entry.name, quant: rec.entry.quant,
        maker: rec.entry.maker, about: rec.entry.about, licence: rec.entry.licence,
        filename: rec.entry.filename, approx_size_bytes: rec.entry.approx_size_bytes,
        sources: rec.entry.sources.map((x) => ({ id: x.id, label: x.label })) };
    logInfo(`[first-run] recommended ${entry ? entry.id : 'nothing'} (${rec.kind}, budget ${rec.budgetMiB} MiB)`);
    return { success: true, done, hardware: firstRun.hardwareSummary({ gpuResult, gpuError, totalRamBytes }),
        privacy: modeView.welcomeLine(health),
        recommendation: { entry, fits: rec.fits, reason: rec.reason, now: rec.now } };
});

registerSafe('first-run-set', async (_, done) => {
    if (typeof done !== 'boolean') return { success: false, error: 'done must be true or false' };
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        const existing = readLauncherConfig();
        existing.firstRunDone = done;
        fs.writeFileSync(configPath, JSON.stringify(existing, null, 2));
        logInfo(`[first-run] welcome ${done ? 'finished' : 'reset'}`);
        return { success: true, done };
    } catch (e) {
        logError(`Saving the first-run setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// Model search on Hugging Face (#308). hf-search.js makes every request
// (https://huggingface.co only, no redirects, time-out, size limit) through
// Electron's net.fetch, which uses the computer's proxy settings. The page
// sends search words, a repository name and a file name, never a URL or a
// checksum: hf-download takes both from hfSearch.pick, which reads the
// repository's listing here and now. modelSearchEnabled in config.json
// (default on) turns all three off; then nothing is sent to Hugging Face.
const hfFetchJson = hfSearch.makeFetchJson({ fetch: (url, opts) => net.fetch(url, opts) });
const msFetchJson = modelscopeMirror.makeFetchJson({ fetch: (url, opts) => net.fetch(url, opts) });

function modelSearchEnabled() {
    try {
        return readLauncherConfig().modelSearchEnabled !== false;
    } catch (e) {
        logError(`Reading the model search setting failed (search off): ${e.message}`);
        return false;
    }
}

const SEARCH_OFF = { success: false, off: true, error: 'Model search is turned off in Settings.' };

// Model search reaches Hugging Face, so each of the three handlers below asks
// the organisation's model source first (#310): only 'internet' allows it.
// The daemon refuses downloads itself under cache only; under catalogue
// only, this gate is what keeps search and its downloads off.
registerSafe('hf-search', async (_, query) => {
    if (!modelSearchEnabled()) return SEARCH_OFF;
    const refused = await modelSourceGate('internet');
    if (refused) return refused;
    try {
        return { success: true, results: await hfSearch.search(query, { fetchJson: hfFetchJson }) };
    } catch (e) {
        return { success: false, error: e.message };
    }
});

registerSafe('hf-files', async (_, repo) => {
    if (!modelSearchEnabled()) return SEARCH_OFF;
    const refused = await modelSourceGate('internet');
    if (refused) return refused;
    let listing;
    try {
        listing = await hfSearch.files(repo, { fetchJson: hfFetchJson });
    } catch (e) {
        return { success: false, error: e.message };
    }
    // Fit badges by the VRAM admission rules (#28), as for the catalogue.
    let fit = [];
    try {
        const h = await startNodeDaemon();
        fit = await vramAdmission.evaluateCatalog(h.client,
            listing.files.map((f) => ({ id: f.filename, filename: f.filename, approx_size_bytes: f.size_bytes })),
            { override: nodeAdmissionOverride(), totalRamBytes: os.totalmem(), log: (l) => logInfo(`[node] ${l}`) });
    } catch (e) {
        logInfo(`[hf] fit not checked: ${e.message}`);
    }
    const byName = new Map(fit.map((x) => [x.id, x]));
    const computer = await thisComputer();
    const versions = listing.files.map((f) => {
        const b = byName.get(f.filename) || { badge: 'unknown', downloaded: false, message: '' };
        return { filename: f.filename, name: modelCatalog.nameOf(f.filename), size_bytes: f.size_bytes, quant: f.quant,
            version: modelFit.versionText(f.quant), sha256: f.sha256,
            badge: b.badge, downloaded: !!b.downloaded, message: b.message || '', suit: modelFit.suit(modelFit.asEntry(f), computer) };
    });
    const best = modelFit.best(versions);
    return { success: true, repo: listing.repo, licence: listing.licence, best: best && best.filename, files: versions };
});

// site (#313) is where the file comes from: 'huggingface' (the default, as
// before) or 'modelscope'. The URL and SHA-256 still come from
// hfSearch.pick; for ModelScope, modelscopeMirror.mirrorOf swaps the URL for
// one at ModelScope's commit, and only if ModelScope publishes the same
// file (name, size, SHA-256). ModelScope is asked only here, when the person
// downloads from it, and never with model search off.
registerSafe('hf-download', async (_, repo, filename, site) => {
    if (!modelSearchEnabled()) return SEARCH_OFF;
    const from = site === undefined ? 'huggingface' : site;
    if (!downloadSites.validSite(from)) return { success: false, error: 'unknown download site' };
    const refused = await modelSourceGate('internet');
    if (refused) return refused;
    let f;
    let url;
    try {
        f = await hfSearch.pick(repo, filename, { fetchJson: hfFetchJson });
        url = from === 'modelscope' ? (await modelscopeMirror.mirrorOf(repo, f, { fetchJson: msFetchJson })).url : f.url;
    } catch (e) {
        return { success: false, error: e.message };
    }
    const r = await nodeCall((c) => c.download(url, f.filename, f.sha256, false));
    // Remembered so an automatic update never restarts during the download
    // (ADR-041), through the same helper as every other handler that
    // starts one.
    trackNodeDownload(r);
    if (!r.success && !r.error) r.error = nodeErrorMessage(r);
    if (r.success && r.data && typeof r.data.id === 'string') {
        logInfo(`[node] download ${r.data.id} started: ${f.filename} from ${f.repo} on ${downloadSites.siteLabel(from)} at ${url.split('/resolve/')[1].split('/')[0]} (sha256 pinned)`);
    }
    return r;
});

registerSafe('hf-search-settings-get', async () => ({ success: true, enabled: modelSearchEnabled() }));

registerSafe('hf-search-settings-set', async (_, enabled) => {
    if (typeof enabled !== 'boolean') return { success: false, error: 'enabled must be true or false' };
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        const existing = readLauncherConfig();
        existing.modelSearchEnabled = enabled;
        fs.writeFileSync(configPath, JSON.stringify(existing, null, 2));
        logInfo(`Model search on Hugging Face turned ${enabled ? 'on' : 'off'}`);
        return { success: true, enabled };
    } catch (e) {
        logError(`Saving the model search setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// Download sites (#313): the preferred site (downloadSite in config.json)
// and whether a failed download is retried once from the other site
// automatically (downloadAutoFallback, default off). The page decides with
// download-sites.js; these two only store the choice. A config that can't
// be read gives the defaults: Hugging Face first, no automatic retry.
function downloadPrefs() {
    try {
        const cfg = readLauncherConfig();
        return downloadSites.normalisePrefs({ preferred: cfg.downloadSite, autoFallback: cfg.downloadAutoFallback });
    } catch (e) {
        logError(`Reading the download site setting failed (defaults used): ${e.message}`);
        return downloadSites.normalisePrefs(null);
    }
}

registerSafe('download-sites-get', async () => ({ success: true, ...downloadPrefs(),
    sites: Object.values(downloadSites.SITES).map((x) => ({ id: x.id, label: downloadSites.siteLabel(x.id) })) }));

registerSafe('download-sites-set', async (_, prefs) => {
    if (!downloadSites.validPrefs(prefs)) return { success: false, error: 'a known site and a true/false retry are needed' };
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        const existing = readLauncherConfig();
        existing.downloadSite = prefs.preferred;
        existing.downloadAutoFallback = prefs.autoFallback;
        fs.writeFileSync(configPath, JSON.stringify(existing, null, 2));
        logInfo(`Download site: ${downloadSites.siteLabel(prefs.preferred)} first; automatic retry from the other site ${prefs.autoFallback ? 'on' : 'off'}`);
        return { success: true, preferred: prefs.preferred, autoFallback: prefs.autoFallback };
    } catch (e) {
        logError(`Saving the download site setting failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// WireGuard through the daemon (501 = not managed on this OS).
registerSafe('node-wireguard-status', async () => nodeCall((c) => c.wireguardStatus()));
registerSafe('node-wireguard-install', async (_, cfg) => {
    if (!cfg || typeof cfg !== 'object' || Array.isArray(cfg)) return { success: false, error: 'config must be an object' };
    return nodeCall((c) => c.wireguardInstall(cfg)); // validated by the daemon (internal/wgconf)
});
registerSafe('node-wireguard-action', async (_, action) => {
    if (!['start', 'stop', 'uninstall'].includes(action)) return { success: false, error: 'invalid action' };
    return nodeCall((c) => c.wireguardAction(action));
});

// Application keys for the NODE's local API (#178). Requests are checked by
// app-keys.js, then by the daemon. The created key is in the daemon's answer
// once and goes straight to the page: these handlers log nothing.
registerSafe('node-keys-list', async () => nodeCall((c) => c.keysList()));
registerSafe('node-key-create', async (_, req) => {
    const r = appKeys.createBody(req);
    if (!r.ok) return { success: false, error: r.error };
    return nodeCall((c) => c.keyCreate(r.body));
});
// The NODE's operational mode and API formats (#184). The body is checked
// here too, so the renderer can't send anything but the API formats: the
// mode is changed below, where a looser one is asked about first.
registerSafe('node-policy-get', async () => nodeCall((c) => c.policyGet()));
registerSafe('node-policy-set', async (_, body) => {
    if (!policyView.validBody(body) || 'operational_mode' in body) return { success: false, error: 'invalid settings' };
    return nodeCall((c) => c.policySet(body));
});

// The operational mode, for the three buttons of the page (#428,
// mode-control.js): the organisation's when this Launcher administers a
// Coordinator, otherwise this computer's. The question before a looser mode
// is a dialog of this process, so nothing in the page can answer it.
function modeDeps() {
    let person = '';
    try { person = os.userInfo().username; } catch (_) { /* an account without a name */ }
    return {
        coordinator: { fetch, baseUrl: getLangGraphUrl(), apiKey: getLangGraphApiKey() },
        node: { policyGet: () => nodeCall((c) => c.policyGet()), policySet: (body) => nodeCall((c) => c.policySet(body)) },
        ask: async (q) => {
            const { response } = await dialog.showMessageBox(mainWindow || undefined, {
                type: 'question', title: 'NETTRADES Launcher', message: q.title, detail: q.lines.join('\n\n'),
                buttons: [q.no, q.yes], defaultId: 0, cancelId: 0, noLink: true,
            });
            return response === 1;
        },
        person,
        log: logInfo,
    };
}
registerSafe('operational-mode-get', async () => modeControl.readMode(modeDeps()));
registerSafe('operational-mode-set', async (_, req) => modeControl.changeMode(modeDeps(), req));
registerSafe('node-key-revoke', async (_, id) => {
    if (!appKeys.validId(id)) return { success: false, error: 'invalid key id' };
    return nodeCall((c) => c.keyRevoke(id));
});

// "Install service": run the Node at login/boot without the Launcher.
// Linux/macOS: per-user unit, no prompt. Windows: one UAC prompt.
registerSafe('node-install-service', async () => {
    try {
        // A daemon this Launcher spawned holds the port; stop it so the
        // service can take over.
        await stopNodeDaemon();
        const bin = nodeDaemon.daemonBinary({ resourcesPath: process.resourcesPath });
        const r = await nodeDaemon.installService({ bin });
        logInfo(`[node] install service exited ${r.code}: ${r.output.trim()}`);
        nodeHandle = null;
        const st = await nodeCall((c) => c.health());
        return { success: r.code === 0 && st.success, code: r.code, output: r.output, error: r.code === 0 ? st.error : r.output.trim() };
    } catch (e) {
        return { success: false, error: e.message };
    }
});

// Whether this computer can be sold, and why not (#218). Read only, no
// arguments from the page; selling-view.js decides what the panel shows.
registerSafe('node-selling-eligibility', async () => nodeCall((c) => c.sellingEligibility()));

app.on('before-quit', (e) => {
    if (nodeQuitting || !nodeHandle || !nodeHandle.child) return;
    nodeQuitting = true;
    e.preventDefault();
    stopNodeDaemon().finally(() => app.quit());
});

// =============================================================================
// GPU Node Management (local registration)
// =============================================================================

// In-memory store for GPU nodes and jobs (for development)
let gpuNodes = [];
let inferenceJobs = [];
let jobIdCounter = 0;

registerSafe('proxy-get-gpu-nodes', () => {
    // Return local GPU nodes (from file or memory)
    return { success: true, data: gpuNodes };
});

registerSafe('proxy-register-gpu-node', (event, nodeData) => {
    // Add a new GPU node
    const newNode = {
        id: `gpu-${Date.now()}`,
        ...nodeData,
        status: nodeData.status || 'available',
        registeredAt: new Date().toISOString(),
        last_heartbeat: new Date().toISOString(),
    };
    gpuNodes.push(newNode);
    logInfo(`GPU node registered: ${newNode.name}`);
    return { success: true, data: newNode };
});

registerSafe('proxy-create-job', (event, jobData) => {
    // Create a new inference job
    const job = {
        id: `job-${++jobIdCounter}`,
        ...jobData,
        status: 'pending',
        created: new Date().toISOString(),
        result: null,
    };
    inferenceJobs.push(job);
    logInfo(`Job created: ${job.id}`);
    // Simulate job processing (in a real system, this would trigger an agent)
    setTimeout(() => {
        const j = inferenceJobs.find(j => j.id === job.id);
        if (j) {
            j.status = 'completed';
            j.result = `Processed prompt: ${jobData.prompt || ''}`;
            logInfo(`Job ${job.id} completed`);
        }
    }, 2000);
    return { success: true, data: job };
});

registerSafe('proxy-get-job', (event, jobId) => {
    const job = inferenceJobs.find(j => j.id === jobId);
    if (job) {
        return { success: true, data: job };
    }
    return { success: false, error: 'Job not found' };
});

// ─────────────────────────────────────────────────────────────────────────────
// Platform Status (combines Docker status and service health)
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-platform-status', async () => {
    // Get Docker compose status
    const dockerStatus = await getDockerStatus();
    // Get system health
    const health = await computeSystemHealth();             // ← plain function call
    return {
        running: dockerStatus.running,
        services: dockerStatus.services || [],
        health: health.services || {},
    };
});



// ─────────────────────────────────────────────────────────────────────────────
// Installation / Deployment
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('run-install', async (event, options) => {
    if (installProcess) {
        return { success: false, error: 'Installation already in progress' };
    }

    const {
        profile = 'all',
        force = false,
        auto = true,
        production = false,
        upgrade = false,
        withFinetune = false,
        withGrove = false,
        withKai = false,
        withRouter = false,
        withCuvs = false,
        domain = '',
        phases = null,
        resetData = false,
        tenantType = 'enterprise',
        tenantName = 'default',
        backend = 'odoo',
        proxyUrl = null,
    } = options || {};

    // Update enterprise backend if provided
    if (backend && ['odoo', 'salesforce', 'sap', 'oracle'].includes(backend)) {
        ENTERPRISE_BACKEND = backend;
    }

    // Update proxy URL if provided
    if (proxyUrl) {
        const approved = await approveServiceUrl('server URL', PROXY_URL, proxyUrl);
        if (approved.error) return { success: false, error: approved.error };
        PROXY_URL = approved.url;
        saveProxyUrlToConfig(PROXY_URL, ENTERPRISE_BACKEND);
    }

    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'nettrades-setup.sh');

    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Deployment script not found: ${scriptPath}` };
    }

    // Ensure the virtual environment exists
    const venvActivate = path.join(VENV_DIR, 'bin', 'activate');
    if (!fs.existsSync(venvActivate)) {
        logError('Virtual environment not found. Please run Phase 1 first.');
        return { success: false, error: 'Virtual environment not found. Please run Phase 1 first.' };
    }

    // Set tenant configuration in .env
    // FIX (2026-10): Call the extracted function directly.
    // see the comment above _setTenantConfig.
    const tenantResult = await _setTenantConfig({ tenantType, tenantName });
    if (!tenantResult.success) {
        return { success: false, error: `Failed to set tenant config: ${tenantResult.error}` };
    }

    // Set enterprise backend in .env
    try {
        let envContent = '';
        if (fs.existsSync(ENV_FILE)) {
            envContent = fs.readFileSync(ENV_FILE, 'utf8');
        }
        envContent = ipcValidate.setEnvValue(envContent, 'ENTERPRISE_BACKEND', ENTERPRISE_BACKEND);
        fs.writeFileSync(ENV_FILE, envContent, 'utf8');
        logInfo(`Enterprise backend set to: ${ENTERPRISE_BACKEND}`);
    } catch (error) {
        logError(`Error setting enterprise backend: ${error.message}`);
        return { success: false, error: `Failed to set enterprise backend: ${error.message}` };
    }

    return new Promise((resolve) => {
        // SECURITY: build an argument array, never a shell string.
        // `domain` and `phases` come from the renderer, so they must be validated
        // and passed as separate arguments (no shell interpolation).
        const args = [scriptPath];

        if (profile === 'custom' && Array.isArray(phases) && phases.length > 0) {
            const safePhases = phases.filter(p => /^[a-z0-9-]+$/i.test(String(p)));
            args.push(`--phases=${safePhases.join(',')}`);
        } else if (profile && profile !== 'custom') {
            if (!/^[a-z0-9-]+$/i.test(profile)) {
                return resolve({ success: false, error: `Invalid profile: ${profile}` });
            }
            args.push(profile);
        } else {
            args.push('all');
        }

        if (force) args.push('--force');
        if (auto) args.push('--auto');
        if (production) args.push('--production');
        if (upgrade) args.push('--upgrade');
        if (resetData) args.push('--reset-data');
        if (withFinetune) args.push('--with-finetune');
        if (withGrove) args.push('--with-grove');
        if (withKai) args.push('--with-kai');
        if (withRouter) args.push('--with-router');
        if (withCuvs) args.push('--with-cuvs');
        if (domain) {
            if (!/^[A-Za-z0-9.-]+$/.test(domain)) {
                return resolve({ success: false, error: `Invalid domain: ${domain}` });
            }
            args.push(`--domain=${domain}`);
        }

        const env = {
            ...process.env,
            VIRTUAL_ENV: VENV_DIR,
            TENANT_TYPE: tenantType,
            ENTERPRISE_BACKEND: ENTERPRISE_BACKEND,
        };

        logInfo(`Starting deployment: bash ${args.join(' ')}`);
        logInfo(`Tenant type: ${tenantType}`);
        logInfo(`Enterprise backend: ${ENTERPRISE_BACKEND}`);

        installProcess = spawn('bash', args, {
            cwd: PROJECT_ROOT,
            env: env,
            shell: false,
        });

        let output = '';
        let errorOutput = '';

        installProcess.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stdout', data: text });

            // Parse progress
            const progressMatch = text.match(/\[([0-9]+)%\]/);
            if (progressMatch) {
                deploymentProgress = parseInt(progressMatch[1]);
                mainWindow?.webContents.send('install-progress', { progress: deploymentProgress });
            }
        });

        installProcess.stderr.on('data', (data) => {
            const text = data.toString();
            errorOutput += text;
            mainWindow?.webContents.send('install-output', { type: 'stderr', data: text });
        });

        installProcess.on('close', (code) => {
            installProcess = null;
            isDeploying = false;
            deploymentProgress = 100;
            if (code === 0) {
                logSuccess('Deployment completed successfully');
                resolve({ success: true, output });
            } else {
                logError(`Deployment failed with code ${code}`);
                resolve({ success: false, error: errorOutput || `Process exited with code ${code}` });
            }
        });

        installProcess.on('error', (err) => {
            installProcess = null;
            isDeploying = false;
            logError(`Deployment error: ${err.message}`);
            resolve({ success: false, error: err.message });
        });
    });
});

// =============================================================================
// SPOKE INSTALL
// =============================================================================
registerSafe('run-spoke-install', async (event, options) => {
    // Validation and arguments live in spoke-install.js (#189): the token is
    // written to the installer's standard input, never passed as an argument.
    const invalid = validateSpokeInstall(options);
    if (invalid) {
        return { success: false, error: invalid };
    }

    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'install-spoke.sh');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `GPU worker installer not found: ${scriptPath}` };
    }

    const { args, stdin } = spokeInstallArgs(scriptPath, options);

    logInfo(`Starting spoke install: ${args.join(' ')}`);

    return new Promise((resolve) => {
        const proc = spawn('bash', args, {
            cwd: PROJECT_ROOT,
            env: { ...process.env },
            shell: false,
        });
        // The installer reads the token from its first line of input. If it
        // exits before reading it (bad arguments, not root), the write fails
        // with EPIPE; the exit code below already reports that failure.
        proc.stdin.on('error', () => {});
        proc.stdin.end(stdin);
        let output = '';
        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stdout', data: text });
        });
        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stderr', data: text });
        });
        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess('Spoke install completed');
                resolve({ success: true, output });
            } else {
                logError(`Spoke install failed with code ${code}`);
                resolve({ success: false, error: output });
            }
        });
    });
});

// =============================================================================
// BLACKWELL vLLM INSTALL
// =============================================================================
registerSafe('run-blackwell-install', async (event, options) => {
    const { modelName = 'deepseek-7b', tensorParallel = 4 } = options || {};

    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'install-blackwell-vllm.sh');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Blackwell installer not found: ${scriptPath}` };
    }

    if (!/^[A-Za-z0-9._:/-]+$/.test(modelName)) {
        return { success: false, error: `Invalid model name: ${modelName}` };
    }
    const tp = parseInt(tensorParallel, 10);
    if (!Number.isInteger(tp) || tp < 1 || tp > 64) {
        return { success: false, error: `Invalid tensor parallel: ${tensorParallel}` };
    }

    const args = [
        scriptPath,
        `--model=${modelName}`,
        `--tensor-parallel=${tp}`,
    ];

    logInfo(`Starting Blackwell install: ${args.join(' ')}`);

    // FIX (2026-12): only ONE spawn. The previous version spawned the
    // script twice: once outside the Promise (output discarded) and once
    // inside with args.slice(1), which tried to execute the .sh directly
    // (fails on Windows, and only works on Linux with a shebang).
    return new Promise((resolve) => {
        const proc = spawn('bash', args, {
            cwd: PROJECT_ROOT,
            env: { ...process.env },
            shell: false,
        });

        let output = '';
        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stdout', data: text });
        });
        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stderr', data: text });
        });
        proc.on('close', (code) => {
            resolve(code === 0 ? { success: true, output } : { success: false, error: output });
        });
    });
});

registerSafe('cancel-install', () => {
    if (installProcess) {
        installProcess.kill('SIGTERM');
        installProcess = null;
        isDeploying = false;
        logInfo('Deployment cancelled');
        return { success: true };
    }
    return { success: false, error: 'No installation in progress' };
});

registerSafe('get-install-status', () => {
    return {
        isRunning: !!installProcess,
        progress: deploymentProgress,
    };
});

// ─────────────────────────────────────────────────────────────────────────────
// Tenant Configuration
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-tenant-config', () => {
    try {
        if (fs.existsSync(ENV_FILE)) {
            const content = fs.readFileSync(ENV_FILE, 'utf8');
            const tenantType = content.match(/^TENANT_TYPE=(\w+)/m)?.[1] || 'enterprise';
            const tenantName = content.match(/^TENANT_NAME=(.+)/m)?.[1] || 'default';
            const backend = content.match(/^ENTERPRISE_BACKEND=(\w+)/m)?.[1] || 'odoo';
            return {
                tenantType,
                tenantName,
                backend,
                runtimeConfig: RUNTIME_CONFIG[tenantType] || RUNTIME_CONFIG[TENANT_TYPES.ENTERPRISE]
            };
        }
    } catch (error) {
        logError(`Error reading tenant config: ${error.message}`);
    }
    return {
        tenantType: 'enterprise',
        tenantName: 'default',
        backend: 'odoo',
        runtimeConfig: RUNTIME_CONFIG[TENANT_TYPES.ENTERPRISE]
    };
});

// FIX (2026-10): Extract the set-tenant-config body into a plain async
// function. The previous version registered this as an ipcMain handler
// and then called ipcMain.handle('set-tenant-config', ...) from inside
// run-install. ipcMain.handle registers a handler; it does not invoke
// one. On the second call it threw "Attempted to register a second
// handler for 'set-tenant-config'", and on the first call it returned
// undefined, so tenantResult.success threw TypeError.
async function _setTenantConfig(config) {
    const { tenantType, tenantName, backend } = config;

    if (!Object.values(TENANT_TYPES).includes(tenantType)) {
        return { success: false, error: `Invalid tenant type: ${tenantType}` };
    }

    try {
        let content = '';
        if (fs.existsSync(ENV_FILE)) {
            content = fs.readFileSync(ENV_FILE, 'utf8');
        }

        content = ipcValidate.setEnvValue(content, 'TENANT_TYPE', tenantType);
        content = ipcValidate.setEnvValue(content, 'TENANT_NAME', tenantName || 'default');
        if (backend) content = ipcValidate.setEnvValue(content, 'ENTERPRISE_BACKEND', backend);

        const runtime = RUNTIME_CONFIG[tenantType];
        const runtimeVars = [
            { key: 'RUNTIME_LANGGRAPH', value: runtime.langgraph },
            { key: 'RUNTIME_SELF_IMPROVING', value: runtime.selfImproving },
            { key: 'RUNTIME_UI', value: runtime.ui },
        ];

        for (const { key, value } of runtimeVars) {
            content = ipcValidate.setEnvValue(content, key, value);
        }

        fs.writeFileSync(ENV_FILE, content, 'utf8');
        logSuccess(`Tenant configuration updated: ${tenantType} (${tenantName || 'default'})`);

        if (backend) {
            ENTERPRISE_BACKEND = backend;
            saveProxyUrlToConfig(PROXY_URL, backend);
        }

        return { success: true };
    } catch (error) {
        logError(`Error setting tenant config: ${error.message}`);
        return { success: false, error: error.message };
    }
}

// Register the IPC handler using the extracted function.
registerSafe('set-tenant-config', (event, config) => _setTenantConfig(config));

// ─────────────────────────────────────────────────────────────────────────────
// Grove & KAI Scheduler Management
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-grove-status', async () => {
    try {
        const result = await getDockerServiceStatus('grove');
        return { running: result.running, error: result.error };
    } catch (error) {
        return { running: false, error: error.message };
    }
});

registerSafe('get-kai-status', async () => {
    try {
        const result = await getDockerServiceStatus('kai-scheduler');
        return { running: result.running, error: result.error };
    } catch (error) {
        return { running: false, error: error.message };
    }
});

registerSafe('start-grove', async () => {
    return runDockerComposeWithFile('docker-compose.grove.yaml', 'up -d grove loki tempo');
});

registerSafe('stop-grove', async () => {
    return runDockerComposeWithFile('docker-compose.grove.yaml', 'down');
});

registerSafe('start-kai', async () => {
    return runDockerComposeWithFile('docker-compose.kai.yaml', 'up -d kai-scheduler');
});

registerSafe('stop-kai', async () => {
    return runDockerComposeWithFile('docker-compose.kai.yaml', 'down');
});

async function getDockerServiceStatus(serviceName) {
    return new Promise((resolve) => {
        const cmd = `docker compose -f ${COMPOSE_FILE} ps --format json ${serviceName}`;
        exec(cmd, { cwd: path.dirname(COMPOSE_FILE) }, (error, stdout) => {
            if (error) {
                resolve({ running: false, error: error.message });
                return;
            }
            try {
                const services = JSON.parse(stdout);
                const isRunning = services.some(s => s.State === 'running');
                resolve({ running: isRunning });
            } catch (e) {
                resolve({ running: false, error: 'Failed to parse docker compose output' });
            }
        });
    });
}

function runDockerComposeWithFile(composeFile, command) {
    return new Promise((resolve) => {
        const composePath = path.join(path.dirname(COMPOSE_FILE), composeFile);

        if (!fs.existsSync(composePath)) {
            logError(`Compose file not found: ${composePath}`);
            resolve({ success: false, error: `Compose file not found: ${composeFile}` });
            return;
        }

        const commandArgs = command.split(/\s+/).filter(Boolean);
        logInfo(`Running: docker compose ${composeFiles().join(' ')} -f ${composePath} ${commandArgs.join(' ')}`);

        const proc = spawn('docker', ['compose', ...composeFiles(), '-f', composePath, ...commandArgs], {
            cwd: path.dirname(COMPOSE_FILE),
            env: composeEnvVars(),
            shell: false,
        });

        let output = '';
        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('platform-output', { type: 'stdout', data: text });
        });

        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('platform-output', { type: 'stderr', data: text });
        });

        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess(`Docker compose ${command} completed`);
                resolve({ success: true, output });
            } else {
                logError(`Docker compose ${command} failed with code ${code}`);
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });
    });
}

// ─────────────────────────────────────────────────────────────────────────────
// Feature Flags
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-feature-flags', () => {
    const flags = {
        gpuMarketplace: true,
        askSomeone: true,
        goodAnswer: true,
        selfImproving: true,
        training: true,
        bridge: true,
        notifications: true,
        fairness: false,
        jobMatching: false,
        research: false,
        triggers: false,
    };

    try {
        if (fs.existsSync(ENV_FILE)) {
            const envContent = fs.readFileSync(ENV_FILE, 'utf8');
            const lines = envContent.split('\n');
            for (const line of lines) {
                if (line.startsWith('FEATURE_')) {
                    const [key, value] = line.split('=');
                    const featureKey = key.replace('FEATURE_', '').toLowerCase();
                    if (flags.hasOwnProperty(featureKey)) {
                        flags[featureKey] = value.trim().toLowerCase() === 'true';
                    }
                }
            }
        }
    } catch (error) {
        logError(`Error reading feature flags: ${error.message}`);
    }

    return flags;
});

// ─────────────────────────────────────────────────────────────────────────────
// Platform Control (Docker Compose)
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('start-platform', () => {
    return runDockerCompose('up -d');
});

registerSafe('stop-platform', () => {
    return runDockerCompose('down');
});

registerSafe('restart-platform', () => {
    return runDockerCompose('restart');
});

registerSafe('platform-status', () => {
    return getDockerStatus();
});

function runDockerCompose(command) {
    return new Promise((resolve) => {
        // command is a fixed string from the callers (up -d, down, restart).
        // Split it into tokens and pass as an array; no shell needed.
        const commandArgs = command.split(/\s+/).filter(Boolean);
        logInfo(`Running: docker compose ${composeFiles().join(' ')} ${commandArgs.join(' ')}`);

        const proc = spawn('docker', ['compose', ...composeFiles(), ...commandArgs], {
            cwd: path.dirname(COMPOSE_FILE),
            env: composeEnvVars(),
            shell: false,
        });

        let output = '';
        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('platform-output', { type: 'stdout', data: text });
        });

        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('platform-output', { type: 'stderr', data: text });
        });

        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess(`Docker compose ${command} completed`);
                resolve({ success: true, output });
            } else {
                logError(`Docker compose ${command} failed with code ${code}`);
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });
    });
}

function getDockerStatus() {
    return new Promise((resolve) => {
        const cmd = `docker compose -f ${COMPOSE_FILE} ps --format json`;
        exec(cmd, { cwd: path.dirname(COMPOSE_FILE) }, (error, stdout) => {
            if (error) {
                resolve({ running: false, error: error.message });
                return;
            }
            try {
                const services = JSON.parse(stdout);
                const allRunning = services.every(s => s.State === 'running');
                resolve({
                    running: allRunning,
                    services: services.map(s => ({
                        name: s.Name,
                        status: s.State,
                        ports: s.Ports,
                    })),
                });
            } catch (e) {
                resolve({ running: false, error: 'Failed to parse docker compose output' });
            }
        });
    });
}

// ─────────────────────────────────────────────────────────────────────────────
// Model Management
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('list-models', () => {
    return listModels();
});

registerSafe('download-model', async (event, options) => {
    const { model = 'deepseek-1.5b', format = 'gguf' } = options || {};

    // SECURITY: validate renderer input before spawning. The previous
    // version used `bash -c` with interpolated model/format, which both
    // allows shell injection and breaks on Windows usernames with spaces.
    const MODEL_RE = /^[A-Za-z0-9._:-]+$/;
    const FORMAT_RE = /^(gguf|hf|safetensors)$/;
    if (!MODEL_RE.test(model)) {
        return { success: false, error: `Invalid model name: ${model}` };
    }
    if (!FORMAT_RE.test(format)) {
        return { success: false, error: `Invalid format: ${format}` };
    }

    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'download-model.sh');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Download script not found: ${scriptPath}` };
    }
    if (!fs.existsSync(MODELS_DIR)) {
        fs.mkdirSync(MODELS_DIR, { recursive: true });
    }

    return new Promise((resolve) => {
        // spawn(program, argsArray) — no shell, no quoting, no injection.
        downloadProcess = spawn('bash', [
            scriptPath,
            '--model', model,
            '--format', format,
            '--dir', MODELS_DIR,
        ], {
            cwd: PROJECT_ROOT,
            env: { ...process.env },
            shell: false,
        });

        let output = '';
        downloadProcess.stdout.on('data', (data) => {
            output += data.toString();
            mainWindow?.webContents.send('download-progress', { data: data.toString() });
        });
        downloadProcess.stderr.on('data', (data) => {
            output += data.toString();
            mainWindow?.webContents.send('download-progress', { data: data.toString() });
        });
        downloadProcess.on('close', (code) => {
            downloadProcess = null;
            if (code === 0) {
                logSuccess(`Model ${model} downloaded successfully`);
                resolve({ success: true, output });
            } else {
                logError(`Model download failed with code ${code}`);
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });
    });
});

// Models are added with 'upload-model' (below), which opens the file picker
// in the main process. There is no handler that copies a path sent by the
// page.

registerSafe('delete-model', async (event, modelPath) => {
    try {
        // Only a file or folder inside the models folder, symlinks resolved.
        const real = ipcValidate.realPathInside(modelPath, MODELS_DIR);
        if (!real) {
            logError(`Refused to delete a path outside the models folder: ${String(modelPath).slice(0, 200)}`);
            return { success: false, error: 'Only models inside the models folder can be deleted.' };
        }
        fs.rmSync(real, { recursive: true, force: true });
        logSuccess(`Model deleted: ${modelPath}`);
        return { success: true };
    } catch (error) {
        logError(`Model deletion failed: ${error.message}`);
        return { success: false, error: error.message };
    }
});

registerSafe('load-model', async (event, modelPath) => {
    // Update the .env file to use this model
    try {
        const real = ipcValidate.realPathInside(modelPath, MODELS_DIR);
        const modelName = real ? path.basename(modelPath) : '';
        if (!real || !ipcValidate.isSafeModelName(modelName)) {
            return { success: false, error: 'Choose a model from the models folder (letters, digits, ".", "_" and "-" only).' };
        }
        let envContent = fs.readFileSync(ENV_FILE, 'utf8');
        envContent = ipcValidate.setEnvValue(envContent, 'MODEL_NAME', modelName);
        fs.writeFileSync(ENV_FILE, envContent);
        logSuccess(`Model loaded: ${modelName}`);
        return { success: true, model: modelName };
    } catch (error) {
        logError(`Failed to load model: ${error.message}`);
        return { success: false, error: error.message };
    }
});

function listModels() {
    const models = [];
    if (!fs.existsSync(MODELS_DIR)) return models;

    try {
        const files = fs.readdirSync(MODELS_DIR);
        for (const file of files) {
            const fullPath = path.join(MODELS_DIR, file);
            const stats = fs.statSync(fullPath);

            if (stats.isDirectory()) {
                // Check for config.json (HF model)
                if (fs.existsSync(path.join(fullPath, 'config.json'))) {
                    models.push({
                        name: file,
                        type: 'hf',
                        path: fullPath,
                        size: getDirectorySize(fullPath),
                        format: 'Hugging Face',
                    });
                }
            } else if (file.endsWith('.gguf')) {
                models.push({
                    name: file.replace('.gguf', ''),
                    type: 'gguf',
                    path: fullPath,
                    size: stats.size,
                    format: 'GGUF (llama.cpp)',
                });
            }
        }
    } catch (error) {
        logError(`Error listing models: ${error.message}`);
    }
    return models;
}

function getDirectorySize(dirPath) {
    let size = 0;
    try {
        const files = fs.readdirSync(dirPath);
        for (const file of files) {
            const fullPath = path.join(dirPath, file);
            const stats = fs.statSync(fullPath);
            if (stats.isDirectory()) {
                size += getDirectorySize(fullPath);
            } else {
                size += stats.size;
            }
        }
    } catch {}
    return size;
}

// ─────────────────────────────────────────────────────────────────────────────
// GPU Detection
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('detect-gpu', () => {
    return detectGPUs();
});

registerSafe('detect-hardware', async () => {
    const gpus = detectGPUs();
    const totalMemory = os.totalmem();
    const cpus = os.cpus();

    // Check for Kubernetes.
    // FIX (2026-10): The previous version used the callback form of
    // exec(), so this handler returned before the callback fired and
    // k8sDetected was always false. Must await.
    let k8sDetected = false;
    try {
        const result = await execPromise('kubectl cluster-info 2>/dev/null');
        k8sDetected = result.stdout.length > 0;
    } catch (e) { k8sDetected = false; }

    // Check for Docker.
    let dockerInstalled = false;
    try {
        const result = await execPromise('docker --version 2>/dev/null');
        dockerInstalled = result.stdout.length > 0;
    } catch (e) { dockerInstalled = false; }

    return {
        gpus: gpus,
        gpuAvailable: gpus.length > 0,
        totalMemory: `${Math.round(totalMemory / 1024 / 1024 / 1024)} GB`,
        freeMemory: `${Math.round(os.freemem() / 1024 / 1024 / 1024)} GB`,
        cpuCores: cpus.length,
        cpuModel: cpus.length > 0 ? cpus[0].model : 'Unknown',
        k8sDetected: k8sDetected,
        dockerInstalled: dockerInstalled,
        platform: process.platform,
        isWSL: process.platform === 'linux' && fs.existsSync('/proc/sys/fs/binfmt_misc/WSLInterop'),
    };
});

// =============================================================================
// HARDWARE DETECTION (moved out of Odoo into src/core/hardware_detection.py)
// =============================================================================
// The Python hardware detection module is invoked as a subprocess from the
// Launcher. This decouples hardware discovery from Odoo entirely, which
// means:
//   1. The Launcher can show hardware info BEFORE any deployment
//   2. Users can see what their machine can do without installing Odoo
//   3. The same detection works for the Hub (Linux) and Spoke (Windows)
//   4. We can move to a non-Odoo backend in the future without touching
//      this code path
// =============================================================================

// FIX (2026-12): extracted the detection body into a plain async function.
// get-recommended-role used to call `ipcMain.handle('detect-hardware-profile')`
// from inside its own handler. ipcMain.handle REGISTERS a handler; it does
// not invoke one. The await returned undefined, so `result.success` threw
// TypeError, and the call also triggered "Attempted to register a second
// handler". The fix is to call the plain function directly.
async function _detectHardwareProfile() {
    const scriptPath = path.join(PROJECT_ROOT, 'src', 'core', 'hardware_detection.py');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Hardware detection script not found: ${scriptPath}` };
    }

    // Use the venv Python if it exists, otherwise fall back to system Python
    const venvPython = path.join(VENV_DIR, 'bin', 'python');
    const pythonBin = fs.existsSync(venvPython) ? venvPython : 'python3';

    return new Promise((resolve) => {
        exec(`${pythonBin} "${scriptPath}"`, { cwd: PROJECT_ROOT, maxBuffer: 10 * 1024 * 1024 }, (error, stdout, stderr) => {
            if (error) {
                logError(`Hardware detection failed: ${stderr || error.message}`);
                resolve({ success: false, error: stderr || error.message });
                return;
            }
            try {
                const profile = JSON.parse(stdout);
                logInfo(`Hardware profile: ${profile.hostname}, ${profile.gpus.length} GPU(s), recommended role: ${profile.recommended_role || 'unknown'}`);
                resolve({ success: true, data: profile });
            } catch (e) {
                logError(`Failed to parse hardware profile JSON: ${e.message}`);
                resolve({ success: false, error: `Invalid JSON output: ${stdout.substring(0, 500)}` });
            }
        });
    });
}

registerSafe('detect-hardware-profile', async () => {
    return await _detectHardwareProfile();
});

registerSafe('get-recommended-role', async () => {
    /**
     * Convenience handler that returns only the recommended role for this
     * machine (dynamo_worker / rpc_worker / local_only). This is used by
     * the Spoke installer to decide which software to install.
     */
    const result = await _detectHardwareProfile();
    if (result.success && result.data) {
        return { success: true, role: result.data.recommended_role || 'local_only' };
    }
    return { success: false, role: 'local_only', error: result.error };
});

function detectGPUs() {
    const gpus = [];
    const platform = process.platform;

    try {
        // NVIDIA GPU detection
        if (platform === 'linux' || platform === 'win32') {
            try {
                const result = execSync('nvidia-smi --query-gpu=name,index,memory.total,compute_cap --format=csv,noheader', { encoding: 'utf8', stdio: 'pipe' });
                if (result) {
                    const lines = result.trim().split('\n');
                    for (const line of lines) {
                        const parts = line.split(',').map(s => s.trim());
                        gpus.push({
                            vendor: 'nvidia',
                            name: parts[0] || 'Unknown',
                            index: parseInt(parts[1]) || 0,
                            memory: parts[2] || '0 MiB',
                            computeCapability: parts[3] || 'unknown',
                        });
                    }
                }
            } catch (e) {
                // nvidia-smi not available – skip NVIDIA detection
                logInfo('nvidia-smi not available – skipping NVIDIA GPU detection');
            }
        }

        // AMD GPU detection (ROCm)
        if (platform === 'linux') {
            try {
                const result = execSync('rocminfo | grep "Name:"', { encoding: 'utf8', stdio: 'pipe' });
                if (result) {
                    const lines = result.trim().split('\n');
                    for (const line of lines) {
                        const name = line.replace('Name:', '').trim();
                        if (name && !name.includes('AMD')) {
                            gpus.push({
                                vendor: 'amd',
                                name: name,
                                index: gpus.length,
                                memory: 'Unknown',
                                computeCapability: 'unknown',
                            });
                        }
                    }
                }
            } catch (e) { /* rocminfo not available – skip AMD detection */ }

            // Intel GPU detection
            try {
                const result = execSync('clinfo | grep -i "intel"', { encoding: 'utf8', stdio: 'pipe' });
                if (result) {
                    gpus.push({
                        vendor: 'intel',
                        name: 'Intel GPU',
                        index: gpus.length,
                        memory: 'Unknown',
                        computeCapability: 'unknown',
                    });
                }
            } catch (e) { /* clinfo not available – skip Intel detection */ }
        }
    } catch (error) {
        logError(`GPU detection error: ${error.message}`);
    }

    return gpus;
}

// ─────────────────────────────────────────────────────────────────────────────
// Backup & Restore
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('create-backup', async (event, options) => {
    const { outputDir } = options || {};
    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'backup.sh');

    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Backup script not found: ${scriptPath}` };
    }


    return new Promise((resolve) => {
        // SECURITY: validate outputDir before using it as an argument.
        // Reject anything that is not an absolute path under the user's home
        // or the backups directory.
        if (outputDir) {
            const resolved = path.resolve(outputDir);
            const allowedRoots = [
                path.join(os.homedir(), '.nettrades'),
                path.join(os.homedir(), 'nettrades-backups'),
            ];
            const allowed = allowedRoots.some(root => resolved === root || resolved.startsWith(root + path.sep));
            if (!allowed) {
                return resolve({
                    success: false,
                    error: `outputDir must be under ~/.nettrades or ~/nettrades-backups (got ${resolved})`,
                });
            }
        }

        const args = [scriptPath];
        if (outputDir) args.push('--output-dir', path.resolve(outputDir));
        if (options?.auto) args.push('--auto');

        logInfo(`Starting backup: bash ${args.join(' ')}`);

        const proc = spawn('bash', args, {
            cwd: PROJECT_ROOT,
            shell: false,
        });

        let output = '';
        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('backup-output', { type: 'stdout', data: text });
        });

        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('backup-output', { type: 'stderr', data: text });
        });

        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess('Backup completed successfully');
                resolve({ success: true, output });
            } else {
                logError(`Backup failed with code ${code}`);
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });
    });
});

registerSafe('list-backups', () => {
    const backupDir = path.join(os.homedir(), '.nettrades', 'backups');
    const backups = [];

    try {
        if (fs.existsSync(backupDir)) {
            const files = fs.readdirSync(backupDir);
            for (const file of files) {
                if (file.startsWith('nettrades-backup-') && file.endsWith('.tar.gz')) {
                    const fullPath = path.join(backupDir, file);
                    const stats = fs.statSync(fullPath);
                    backups.push({
                        name: file,
                        path: fullPath,
                        size: stats.size,
                        created: stats.mtime,
                    });
                }
            }
        }
    } catch (error) {
        logError(`Error listing backups: ${error.message}`);
    }

    return backups.sort((a, b) => b.created - a.created);
});

registerSafe('restore-backup', async (event, backupPath) => {
    if (!fs.existsSync(backupPath)) {
        return { success: false, error: `Backup file not found: ${backupPath}` };
    }

    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'restore.sh');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: `Restore script not found: ${scriptPath}` };
    }

    return new Promise((resolve) => {
        // SECURITY: validate that backupPath is under the backups directory.
        const backupRoot = path.join(os.homedir(), '.nettrades', 'backups');
        const resolved = path.resolve(backupPath);
        if (!resolved.startsWith(backupRoot + path.sep)) {
            return resolve({
                success: false,
                error: `Backup path is outside the backups directory: ${resolved}`,
            });
        }
        if (!resolved.endsWith('.tar.gz')) {
            return resolve({ success: false, error: 'Backup file must end in .tar.gz' });
        }

        logInfo(`Starting restore: bash ${scriptPath} ${resolved} --auto`);

        const proc = spawn('bash', [scriptPath, resolved, '--auto'], {
            cwd: PROJECT_ROOT,
            shell: false,
        });

        let output = '';
        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('backup-output', { type: 'stdout', data: text });
        });

        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('backup-output', { type: 'stderr', data: text });
        });

        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess('Restore completed successfully');
                resolve({ success: true, output });
            } else {
                logError(`Restore failed with code ${code}`);
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });
    });
});

// ─────────────────────────────────────────────────────────────────────────────
// Container Management (Docker)
// ─────────────────────────────────────────────────────────────────────────────

// Helper: Get container status using docker compose
async function getContainerStatus() {
    try {
        const result = await execCommand(
            `docker compose -f ${COMPOSE_FILE} ps --format json`
        );
        return JSON.parse(result);
    } catch (error) {
        // Fallback to docker ps if compose fails
        const result = await execCommand(
            `docker ps -a --format json`
        );
        return result.split('\n').filter(line => line.trim()).map(line => JSON.parse(line));
    }
}

// List all containers
registerSafe('list-containers', async () => {
    try {
        // Use docker compose ps for detailed info
        const cmd = `docker compose -f ${COMPOSE_FILE} ps --format json --all`;
        const result = await execCommand(cmd);
        if (!result || result.trim() === '') {
            return { success: true, containers: [] };
        }
        // Parse JSON array
        const containers = JSON.parse(result);
        // Enhance with health status
        for (const container of containers) {
            // Get health status
            try {
                const healthCmd = `docker inspect ${container.Name || container.ID} --format '{{.State.Health.Status}}'`;
                const health = await execCommand(healthCmd);
                container.Health = health.trim() || 'none';
            } catch (e) {
                container.Health = 'none';
            }
            // Get age
            try {
                const ageCmd = `docker inspect ${container.Name || container.ID} --format '{{.Created}}'`;
                const created = await execCommand(ageCmd);
                const createdDate = new Date(created.trim());
                container.Age = timeAgo(createdDate);
            } catch (e) {
                container.Age = 'unknown';
            }
            // Get image
            try {
                const imageCmd = `docker inspect ${container.Name || container.ID} --format '{{.Config.Image}}'`;
                const image = await execCommand(imageCmd);
                container.Image = image.trim() || 'unknown';
            } catch (e) {
                container.Image = 'unknown';
            }
        }
        return { success: true, containers };
    } catch (error) {
        // Fallback: use docker ps
        try {
            const cmd = `docker ps -a --format json`;
            const result = await execCommand(cmd);
            if (!result || result.trim() === '') {
                return { success: true, containers: [] };
            }
            const lines = result.split('\n').filter(line => line.trim());
            const containers = lines.map(line => JSON.parse(line));
            return { success: true, containers };
        } catch (e) {
            return { success: false, error: e.message };
        }
    }
});

function _validateContainerId(id) {
    // Docker container names: [a-zA-Z0-9][a-zA-Z0-9_.-]*
    if (typeof id !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(id)) {
        return false;
    }
    return true;
}

function _spawnDockerCompose(args, cwd = path.dirname(COMPOSE_FILE)) {
    return new Promise((resolve) => {
        const proc = spawn('docker', ['compose', ...composeFiles(), ...args], {
            cwd,
            env: composeEnvVars(),
            shell: false,
        });
        let output = '';
        proc.stdout.on('data', d => { output += d.toString(); });
        proc.stderr.on('data', d => { output += d.toString(); });
        proc.on('close', code => resolve({ code, output }));
        proc.on('error', err => resolve({ code: -1, output: err.message }));
    });
}

registerSafe('start-container', async (event, containerId) => {
    if (!_validateContainerId(containerId)) {
        return { success: false, error: `Invalid container id: ${containerId}` };
    }
    const result = await _spawnDockerCompose(['start', containerId]);
    return result.code === 0
        ? { success: true, output: result.output }
        : { success: false, error: result.output };
});

registerSafe('stop-container', async (event, containerId) => {
    if (!_validateContainerId(containerId)) {
        return { success: false, error: `Invalid container id: ${containerId}` };
    }
    const result = await _spawnDockerCompose(['stop', containerId]);
    return result.code === 0
        ? { success: true, output: result.output }
        : { success: false, error: result.output };
});

registerSafe('restart-container', async (event, containerId) => {
    if (!_validateContainerId(containerId)) {
        return { success: false, error: `Invalid container id: ${containerId}` };
    }
    const result = await _spawnDockerCompose(['restart', containerId]);
    return result.code === 0
        ? { success: true, output: result.output }
        : { success: false, error: result.output };
});

// Containers page: Start All / Stop All / Restart All. The preload exposed
// these channels but nothing handled them ("No handler registered").
// Fixed argument lists, no shell.
async function _composeAll(args) {
    const result = await _spawnDockerCompose(args);
    return result.code === 0
        ? { success: true, output: result.output }
        : { success: false, error: result.output };
}
registerSafe('start-all-containers', () => _composeAll(['up', '-d']));
registerSafe('stop-all-containers', () => _composeAll(['stop']));
registerSafe('restart-all-containers', () => _composeAll(['restart']));

registerSafe('container-logs', async (event, containerId, lines = 100) => {
    if (!_validateContainerId(containerId)) {
        return { success: false, error: `Invalid container id: ${containerId}` };
    }
    const safeLines = parseInt(lines, 10) || 100;
    const result = await _spawnDockerCompose(['logs', '--tail', String(safeLines), containerId]);
    return { success: result.code === 0, logs: result.output };
});

// Helper: Time ago formatter
function timeAgo(date) {
    const seconds = Math.floor((new Date() - date) / 1000);
    const intervals = [
        { label: 'year', seconds: 31536000 },
        { label: 'month', seconds: 2592000 },
        { label: 'day', seconds: 86400 },
        { label: 'hour', seconds: 3600 },
        { label: 'minute', seconds: 60 },
        { label: 'second', seconds: 1 },
    ];
    for (const interval of intervals) {
        const count = Math.floor(seconds / interval.seconds);
        if (count >= 1) {
            return `${count} ${interval.label}${count > 1 ? 's' : ''} ago`;
        }
    }
    return 'just now';
}

// ─────────────────────────────────────────────────────────────────────────────
// VPN Management (WireGuard)
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('vpn-add-peer', async (event, username, ip) => {
    // Run with sudo only from the root-owned helper folder (#191).
    const helper = resolvePrivilegedHelper('wireguard-manager.sh');
    if (!helper.ok) {
        return { success: false, error: helper.error };
    }

    // SECURITY: validate username and IP before passing to the script.
    if (typeof username !== 'string' || !/^[A-Za-z0-9._-]{1,32}$/.test(username)) {
        return { success: false, error: `Invalid username: ${username}` };
    }
    if (ip) {
        const ipv4 = /^(\d{1,3}\.){3}\d{1,3}$/;
        const ipv6 = /^[0-9a-fA-F:]+$/;
        if (!ipv4.test(ip) && !ipv6.test(ip)) {
            return { success: false, error: `Invalid IP: ${ip}` };
        }
    }

    const args = ['add', username];
    if (ip) args.push(ip);

    return new Promise((resolve) => {
        const proc = spawn('sudo', [helper.path, ...args], {
            cwd: PROJECT_ROOT,
            shell: false,
        });
        let output = '';
        proc.stdout.on('data', d => { output += d.toString(); });
        proc.stderr.on('data', d => { output += d.toString(); });
        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess(`WireGuard peer added: ${username}`);
                resolve({ success: true, output });
            } else {
                logError(`WireGuard peer add failed: ${output}`);
                resolve({ success: false, error: output });
            }
        });
    });
});

registerSafe('vpn-remove-peer', async (event, username) => {
    // Run with sudo only from the root-owned helper folder (#191).
    const helper = resolvePrivilegedHelper('wireguard-manager.sh');
    if (!helper.ok) {
        return { success: false, error: helper.error };
    }
    if (typeof username !== 'string' || !/^[A-Za-z0-9._-]{1,32}$/.test(username)) {
        return { success: false, error: `Invalid username: ${username}` };
    }
    return new Promise((resolve) => {
        const proc = spawn('sudo', [helper.path, 'remove', username], {
            cwd: PROJECT_ROOT,
            shell: false,
        });
        let output = '';
        proc.stdout.on('data', d => { output += d.toString(); });
        proc.stderr.on('data', d => { output += d.toString(); });
        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess(`WireGuard peer removed: ${username}`);
                resolve({ success: true, output });
            } else {
                logError(`WireGuard peer removal failed: ${output}`);
                resolve({ success: false, error: output });
            }
        });
    });
});

// `wg show` needs root. -n: if sudo would ask for a password, fail at once
// instead of prompting in the terminal that ran the Launcher (the prompt
// appeared on every start). Works when the user has a NOPASSWD sudoers rule
// for wg; otherwise the VPN tab shows the error. Argument array, no shell.
function wgShow(callback) {
    execFile('sudo', ['-n', 'wg', 'show'], { cwd: PROJECT_ROOT, timeout: 10000 }, callback);
}

registerSafe('vpn-list-peers', () => {
    return new Promise((resolve) => {
        wgShow((error, stdout) => {
            if (error) {
                resolve({ success: false, error: error.message });
            } else {
                resolve({ success: true, output: stdout });
            }
        });
    });
});

registerSafe('vpn-status', () => {
    return new Promise((resolve) => {
        wgShow((error, stdout) => {
            if (error) {
                resolve({ running: false, error: error.message });
            } else {
                resolve({ running: true, output: stdout });
            }
        });
    });
});

// ─────────────────────────────────────────────────────────────────────────────
// "Ask Someone" Expert System Integration
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('ask-someone', async (event, data) => {
    const { question, category, urgency, expertId } = data || {};
    const serverUrl = await getServerUrlInternal();

    // Call the LangGraph Good Answer agent
    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/runs/stream'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                input: { question, category, urgency, expert_id: expertId, action: 'ask_someone' },
                config: { configurable: { thread_id: crypto.randomUUID() } }
            }),
        });

        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        logError(`Ask Someone error: ${error.message}`);
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// "Good Answer" Training Data Management
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('good-answer', async (event, data) => {
    const { question, answer, rating, userId } = data || {};
    const serverUrl = await getServerUrlInternal();

    // Call the LangGraph Good Answer agent
    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/runs/stream'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                input: { question, answer, rating, user_id: userId, action: 'good_answer' },
                config: { configurable: { thread_id: crypto.randomUUID() } }
            }),
        });

        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        logError(`Good Answer error: ${error.message}`);
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Training & Fine-Tuning
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('start-training', async (event, data) => {
    const { dataset, model, method, params } = data || {};
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/runs/stream'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                input: { dataset, model, method: method || 'unsloth', params: params || {}, action: 'start_training' },
                config: { configurable: { thread_id: crypto.randomUUID() } }
            }),
        });

        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        logError(`Training error: ${error.message}`);
        return { success: false, error: error.message };
    }
});

registerSafe('training-status', async () => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/training/status'));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Agent Management
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('list-agents', async () => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/agents/list'));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

registerSafe('agent-status', async (event, agentId) => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/agents/', seg(agentId), '/status'));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Queue Management
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('list-queue', async () => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/queue/list'));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

registerSafe('cancel-task', async (event, taskId) => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/queue/', seg(taskId), '/cancel'), { method: 'POST' });
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

registerSafe('retry-task', async (event, taskId) => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/queue/', seg(taskId), '/retry'), { method: 'POST' });
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// GPU Marketplace
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('marketplace-listings', async () => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8090, '/api/v1/gpu/listings'));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

registerSafe('marketplace-list-gpu', async (event, data) => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8090, '/api/v1/gpu/list'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data),
        });
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

registerSafe('marketplace-book-gpu', async (event, data) => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8090, '/api/v1/gpu/book'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data),
        });
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Node Discovery
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-discovered-nodes', () => {
    return Array.from(discoveredNodes.values());
});

// ─────────────────────────────────────────────────────────────────────────────
// System Health & Monitoring
// ─────────────────────────────────────────────────────────────────────────────

async function computeSystemHealth() {
    const serverUrl = await getServerUrlInternal();
    const health = { services: {}, gpus: [], models: [], uptime: process.uptime() };

    // Check Odoo
    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8069, '/web/health'));
        health.services.odoo = response.ok ? 'healthy' : 'unhealthy';
    } catch { health.services.odoo = 'unhealthy'; }

    // Check LangGraph
    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/health'));
        health.services.langgraph = response.ok ? 'healthy' : 'unhealthy';
    } catch { health.services.langgraph = 'unhealthy'; }

    // Check Dynamo
    try {
        const env = _readEnvFile();
        const dynamoKey = env.DYNAMO_API_KEY || 'dummy';
        const response = await fetch(coordinatorUrl(serverUrl, 8001, '/v1/models'), {
            headers: { 'Authorization': `Bearer ${dynamoKey}` }
        });
        health.services.dynamo = response.ok ? 'healthy' : 'unhealthy';
    } catch { health.services.dynamo = 'unhealthy'; }

    // ── NEW: Check PostgreSQL ──
    try {
        const { stdout } = await execPromise(
            `docker compose -f ${COMPOSE_FILE} exec -T postgres pg_isready -U odoo -d odoo`
        );
        health.services.postgres = stdout.includes('accepting connections')
            ? 'healthy'
            : 'unhealthy';
    } catch {
        health.services.postgres = 'unhealthy';
    }

    health.gpus = detectGPUs();
    health.models = listModels();
    return health;
}

registerSafe('system-health', async () => {
    return computeSystemHealth();
});

// =============================================================================
// CLUSTER, ROUTING, HEALTH, TOKENS — 2026-10 handlers
// =============================================================================
// These handlers surface state that the backend produces:
//   - The RPC scheduler's layer assignment (Cluster tab)
//   - The health monitor's live node state (enhanced Nodes tab)
//   - The supervisor's routing decisions and failover events (Routing tab)
//   - Coordinator enrolment tokens for NODEs (Tokens tab, #337)
//
// The four helpers below (fetchHealthNodes, fetchRoutingEvents,
// fetchClusterState, fetchActiveTrack) are plain functions. They are
// called by the IPC handlers below. Never call ipcMain.handle from inside a
// handler: a second registration of the same channel throws.
// =============================================================================

// -----------------------------------------------------------------------------
// Helper: Get the LangGraph base URL from the hub config or the default
// -----------------------------------------------------------------------------
function getLangGraphUrl() {
    const hub = loadHubConfig();
    return (hub.langgraph_url || 'http://localhost:8000').replace(/\/+$/, '');
}

// -----------------------------------------------------------------------------
// Helper: Get the LANGGRAPH_API_KEY from the .env file
// -----------------------------------------------------------------------------
function getLangGraphApiKey() {
    // _readEnvFile() already handles quotes, spaces, and line endings correctly.
    const env = _readEnvFile();
    return env.LANGGRAPH_API_KEY || '';
}

// -----------------------------------------------------------------------------
// ─── Plain async helpers (extracted from the ipcMain.handle wrappers) ───
// -----------------------------------------------------------------------------

// The Dashboard polls these; log a failure once, not on every poll.
const pollLog = makeChangeLogger({ logError: (m) => logError(m), logInfo: (m) => logInfo(m) });

async function fetchHealthNodes() {
    try {
        const resp = await fetch(`${getLangGraphUrl()}/nodes`, {
            headers: { 'X-API-Key': getLangGraphApiKey() },
            signal: AbortSignal.timeout(5000)
        });
        if (!resp.ok) return { success: false, error: `HTTP ${resp.status}`, nodes: [] };
        const data = await resp.json();
        pollLog.ok('fetchHealthNodes');
        return { success: true, nodes: data.nodes || [] };
    } catch (e) {
        pollLog.fail('fetchHealthNodes', e.message);
        return { success: false, error: e.message, nodes: [] };
    }
}

async function fetchRoutingEvents(limit = 100) {
    try {
        const resp = await fetch(`${getLangGraphUrl()}/routing/events?limit=${limit}`, {
            headers: { 'X-API-Key': getLangGraphApiKey() },
        });
        if (!resp.ok) return { success: false, error: `HTTP ${resp.status}`, events: [] };
        const data = await resp.json();
        return { success: true, events: data.events || [] };
    } catch (e) {
        return { success: false, error: e.message, events: [] };
    }
}

async function fetchClusterState(clusterId = 1) {
    try {
        const resp = await fetch(`${getLangGraphUrl()}/cluster/${clusterId}`, {
            headers: { 'X-API-Key': getLangGraphApiKey() },
            signal: AbortSignal.timeout(5000)
        });
        if (!resp.ok) return { success: false, error: `HTTP ${resp.status}` };
        const data = await resp.json();
        pollLog.ok('fetchClusterState');
        return { success: true, data };
    } catch (e) {
        pollLog.fail('fetchClusterState', e.message);
        return { success: false, error: e.message };
    }
}

async function fetchActiveTrack() {
    try {
        const resp = await fetch(`${getLangGraphUrl()}/routing/events?limit=1`, {
            headers: { 'X-API-Key': getLangGraphApiKey() },
            signal: AbortSignal.timeout(5000)
        });
        if (!resp.ok) return { success: false, error: `HTTP ${resp.status}` };
        const data = await resp.json();
        const events = data.events || [];
        if (events.length === 0) return { success: true, track: null, event: null };
        const last = events[events.length - 1];
        return { success: true, track: last.track, event: last };
    } catch (e) {
        return { success: false, error: e.message };
    }
}

// ─── Thin IPC wrappers around the plain functions ───

registerSafe('get-health-nodes', async () => fetchHealthNodes());
registerSafe('get-routing-events', async (_evt, limit = 100) => fetchRoutingEvents(limit));
registerSafe('get-cluster-state', async (_evt, clusterId = 1) => fetchClusterState(clusterId));
registerSafe('get-active-track', async () => fetchActiveTrack());

// -----------------------------------------------------------------------------
// relaunch-cluster
// -----------------------------------------------------------------------------
// Triggers RPCScheduler.launch_cluster() or restart_without_node() via
// POST /rpc/relaunch. The options object may carry:
//   - cluster_id (required)
//   - exclude_node_id (optional; triggers restart_without_node)
//   - exclude_port (optional; per-GPU failure)
registerSafe('relaunch-cluster', async (_evt, opts = {}) => {
    const url = `${getLangGraphUrl()}/rpc/relaunch`;
    const body = {
        cluster_id: opts.cluster_id || 1,
    };
    if (opts.exclude_node_id != null) body.exclude_node_id = opts.exclude_node_id;
    if (opts.exclude_port != null) body.exclude_port = opts.exclude_port;

    try {
        const resp = await fetch(url, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-API-Key': getLangGraphApiKey(),
            },
            body: JSON.stringify(body),
        });
        const data = await resp.json().catch(() => ({}));
        return { success: resp.ok, data, status: resp.status };
    } catch (e) {
        logError(`relaunch-cluster failed: ${e.message}`);
        return { success: false, error: e.message };
    }
});

// -----------------------------------------------------------------------------
// get-node-health
// -----------------------------------------------------------------------------
registerSafe('get-node-health', async (_evt, nodeId) => {
    const url = `${getLangGraphUrl()}/nodes/${encodeURIComponent(nodeId)}/health`;
    try {
        const resp = await fetch(url, {
            headers: { 'X-API-Key': getLangGraphApiKey() },
        });
        if (!resp.ok) return { success: false, error: `HTTP ${resp.status}` };
        return { success: true, data: await resp.json() };
    } catch (e) {
        return { success: false, error: e.message };
    }
});

// -----------------------------------------------------------------------------
// get-inference-config
// -----------------------------------------------------------------------------
// Returns the LLM_BASE_URL, MODEL_NAME, and model sizing env vars so the
// Routing tab can show which endpoint the "dynamo" track is currently
// pointing at (Contabo, V100, or a local mock).
registerSafe('get-inference-config', () => {
    try {
        const envContent = fs.existsSync(ENV_FILE)
            ? fs.readFileSync(ENV_FILE, 'utf8')
            : '';
        const pick = (key, fallback = '') => {
            const m = envContent.match(new RegExp(`^${key}=['"]?([^'"\\n]+)['"]?`, 'm'));
            return m ? m[1] : fallback;
        };
        return {
            success: true,
            data: {
                llm_base_url: pick('LLM_BASE_URL', '(not set)'),
                model_name: pick('MODEL_NAME', '(not set)'),
                model_size_bytes: parseInt(pick('MODEL_SIZE_BYTES', '0')) || 0,
                model_layers: parseInt(pick('MODEL_LAYERS', '0')) || 0,
                rpc_master_model: pick('RPC_MASTER_MODEL', '(not set)'),
                rpc_backends: pick('RPC_BACKENDS', ''),
                rpc_split: pick('RPC_SPLIT', ''),
            },
        };
    } catch (e) {
        return { success: false, error: e.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Tokens tab: Coordinator enrolment tokens (#337, enrolment-tokens.js)
// ─────────────────────────────────────────────────────────────────────────────
// A NODE, such as a GPU worker, joins this Coordinator with a single-use
// enrolment token. Every call is made here with the service key; the page
// gets only the Coordinator's answer, never the key. A new token is shown
// once on the page and kept in tokenVault (memory only, a few minutes) so
// "Save to file" can write it: the page asks for it by id, so the token is
// never an IPC argument. Log lines name a token by its id, never its value.
const tokenVault = new enrolmentTokens.TokenVault();

function enrolmentTokenDeps() {
    return {
        fetch,
        baseUrl: getLangGraphUrl(),
        apiKey: getLangGraphApiKey(),
        vault: tokenVault,
        fs,
        logf: logInfo,
    };
}

// The open tokens, or with { includeClosed: true } every one.
registerSafe('list-tokens', async (_evt, opts) => {
    return enrolmentTokens.listTokens(enrolmentTokenDeps(), {
        includeClosed: Boolean(opts && opts.includeClosed),
    });
});

// { role, ttlSeconds }: checked against the tab's choices before any call.
registerSafe('create-token', async (_evt, opts) => {
    return enrolmentTokens.createToken(enrolmentTokenDeps(), opts || {});
});

registerSafe('revoke-token', async (_evt, tokenId) => {
    return enrolmentTokens.revokeToken(enrolmentTokenDeps(), tokenId);
});

// Writes a token made in this session to a new file (mode 0600) that the
// administrator chooses here, in the main process. Only the id comes from
// the page.
registerSafe('save-enrolment-token', async (_evt, tokenId) => {
    const id = enrolmentTokens.validId(tokenId);
    if (id === null) return { success: false, error: 'Unknown token.' };
    if (tokenVault.get(id) === null) {
        return enrolmentTokens.saveTokenFile(enrolmentTokenDeps(), id, '');
    }
    const choice = await dialog.showSaveDialog(mainWindow, {
        title: 'Save the enrolment token',
        defaultPath: path.join(app.getPath('home'), `nettrades-join-token-${id}.txt`),
        buttonLabel: 'Save',
        // An existing file is never overwritten (saveTokenFile refuses it),
        // so there is no overwrite question to ask.
        properties: ['createDirectory'],
    });
    if (choice.canceled || !choice.filePath) return { success: false, canceled: true };
    return enrolmentTokens.saveTokenFile(enrolmentTokenDeps(), id, choice.filePath);
});

// The page closed the token's window: forget the token at once.
registerSafe('forget-enrolment-token', async (_evt, tokenId) => {
    const id = enrolmentTokens.validId(tokenId);
    if (id !== null) tokenVault.forget(id);
    return { success: true };
});

// ─────────────────────────────────────────────────────────────────────────────
// Logs
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-logs', async (event, options) => {
    const { service, lines = 100 } = options || {};
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/logs/', seg(service), '?lines=', seg(lines)));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Alerts & Notifications
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-alerts', async () => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/alerts'));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

registerSafe('get-notifications', async () => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/notifications'));
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

registerSafe('mark-notification-read', async (event, notificationId) => {
    const serverUrl = await getServerUrlInternal();

    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8000, '/notifications/', seg(notificationId), '/read'), { method: 'POST' });
        if (response.ok) {
            const result = await response.json();
            return { success: true, data: result };
        } else {
            return { success: false, error: `HTTP error: ${response.status}` };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Developer Tools – Wine Installer
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('install-wine', async (event) => {
    // Check if wine is already installed
    try {
        execSync('wine --version', { stdio: 'ignore' });
        return { success: true, alreadyInstalled: true, message: 'Wine is already installed.' };
    } catch (e) { /* Not installed, proceed */ }

    return new Promise((resolve) => {
        const commands = [
            'sudo dpkg --add-architecture i386',
            'sudo apt update',
            `sudo apt install -y wine wine64 wine32 libasound2t64 libasound2t64:i386 libnspr4 libnss3 libxss1 libatk-bridge2.0-0t64 libgtk-3-0t64 libgbm1 libnspr4:i386 libnss3:i386 libgtk-3-0t64:i386`
        ];
        const fullCmd = commands.join(' && ');
        logInfo(`Installing Wine with: ${fullCmd}`);

        const proc = spawn('bash', ['-c', fullCmd], { stdio: 'pipe', shell: true });
        let output = '';

        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('wine-output', { type: 'stdout', data: text });
        });

        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('wine-output', { type: 'stderr', data: text });
        });

        proc.on('close', (code) => {
            if (code === 0) {
                logSuccess('Wine installation completed successfully');
                resolve({ success: true, output });
            } else {
                logError(`Wine installation failed with code ${code}`);
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });

        proc.on('error', (err) => {
            logError(`Wine installation error: ${err.message}`);
            resolve({ success: false, error: err.message });
        });
    });
});

// ─────────────────────────────────────────────────────────────────────────────
// Utilities
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('open-external', async (event, url) => {
    if (!isSafeExternalUrl(url)) {
        logError(`Refused to open external URL: ${String(url).slice(0, 200)}`);
        return { success: false, error: 'Only http and https links can be opened.' };
    }
    await shell.openExternal(url);
    return { success: true };
});

// ─────────────────────────────────────────────────────────────────────────────
// System Check
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('system-check', async () => {
    const checks = {
        wsl: { name: 'WSL2', status: 'unknown', details: '' },
        docker: { name: 'Docker', status: 'unknown', details: '' },
        gpu: { name: 'GPU Drivers', status: 'unknown', details: '' },
        python: { name: 'Python 3.10+', status: 'unknown', details: '' },
        node: { name: 'Node.js 20+', status: 'unknown', details: '' },
        backend: { name: 'Enterprise Backend', status: 'unknown', details: '' },
        proxy: { name: 'Proxy URL', status: 'unknown', details: '' },
    };

    // Check WSL2 (on Windows) or Linux
    if (process.platform === 'win32') {
        try {
            const result = execSync('wsl --list --verbose', { encoding: 'utf8', stdio: 'pipe' });
            checks.wsl.status = result.includes('Ubuntu') ? 'ok' : 'warning';
            checks.wsl.details = result.includes('Ubuntu') ? 'Ubuntu distribution found' : 'No Ubuntu distribution found';
        } catch (e) {
            checks.wsl.status = 'error';
            checks.wsl.details = 'WSL2 not installed or not configured';
        }
    } else {
        // On Linux, WSL check is not applicable
        checks.wsl.status = 'ok';
        checks.wsl.details = 'Native Linux (no WSL needed)';
    }

    // Check Docker
    try {
        const result = execSync('docker info', { encoding: 'utf8', stdio: 'pipe' });
        checks.docker.status = result.includes('Server Version') ? 'ok' : 'error';
        checks.docker.details = result.includes('Server Version') ? 'Docker daemon is running' : 'Docker daemon not responding';
    } catch (e) {
        checks.docker.status = 'error';
        checks.docker.details = 'Docker not installed or not running';
    }

    // Check GPU (nvidia-smi)
    try {
        const result = execSync('nvidia-smi', { encoding: 'utf8', stdio: 'pipe' });
        checks.gpu.status = 'ok';
        checks.gpu.details = 'NVIDIA GPU detected';
    } catch (e) {
        checks.gpu.status = 'warning';
        checks.gpu.details = 'No NVIDIA GPU or nvidia-smi not found';
    }

    // Check Python
    try {
        const result = execSync('python3 --version', { encoding: 'utf8', stdio: 'pipe' });
        const version = result.match(/\d+\.\d+/)?.[0];
        if (version && parseFloat(version) >= 3.10) {
            checks.python.status = 'ok';
            checks.python.details = `Python ${version} found`;
        } else {
            checks.python.status = 'error';
            checks.python.details = `Python ${version || 'unknown'} (need 3.10+)`;
        }
    } catch (e) {
        checks.python.status = 'error';
        checks.python.details = 'Python 3 not found';
    }

    // Check Node.js
    try {
        const result = execSync('node --version', { encoding: 'utf8', stdio: 'pipe' });
        const version = result.match(/\d+\.\d+\.\d+/)?.[0];
        if (version && parseFloat(version) >= 20.0) {
            checks.node.status = 'ok';
            checks.node.details = `Node.js ${version} found`;
        } else {
            checks.node.status = 'error';
            checks.node.details = `Node.js ${version || 'unknown'} (need 20+)`;
        }
    } catch (e) {
        checks.node.status = 'error';
        checks.node.details = 'Node.js not found';
    }

    // Check Enterprise Backend
    try {
        const backend = ENTERPRISE_BACKEND || 'odoo';
        checks.backend.status = 'ok';
        checks.backend.details = `Using ${backend} backend`;
    } catch (e) {
        checks.backend.status = 'warning';
        checks.backend.details = 'Could not determine backend';
    }

    // Check Proxy URL
    try {
        const proxy = PROXY_URL || 'http://localhost:8090';
        checks.proxy.status = 'ok';
        checks.proxy.details = proxy;
    } catch (e) {
        checks.proxy.status = 'warning';
        checks.proxy.details = 'Could not determine proxy URL';
    }

    return checks;
});

// ─────────────────────────────────────────────────────────────────────────────
// Credentials (Secrets)
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('get-credentials', async () => {
    // Get the server URL
    const serverUrl = await getServerUrlInternal();
    // Call Odoo API to get secret list (metadata only)
    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8069, '/api/secrets/list'), {
            headers: { 'Authorization': `Bearer ${await getOdooAuthToken()}` }
        });
        if (response.ok) {
            const data = await response.json();
            return { success: true, data };
        } else {
            return { success: false, error: 'Failed to fetch credentials' };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// No handler returns a secret's value to the page (#166): the page lists
// names only (get-credentials) and can ask for a rotation.

// Rotate one secret. The new value is made here, in the main process (32
// random bytes, base64url), sent to the Coordinator and then dropped: it is
// never returned to the page, so script in the page cannot read it (#166).
registerSafe('rotate-credential', async (event, key) => {
    if (!ipcValidate.isSafeCredentialKey(key)) return { success: false, error: 'Invalid credential name' };
    const newValue = crypto.randomBytes(32).toString('base64url');
    const serverUrl = await getServerUrlInternal();
    try {
        const response = await fetch(coordinatorUrl(serverUrl, 8069, `/api/secrets/${encodeURIComponent(key)}/rotate`), {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${await getOdooAuthToken()}`
            },
            body: JSON.stringify({ value: newValue })
        });
        if (response.ok) {
            return { success: true };
        } else {
            const error = await response.json();
            return { success: false, error: error.error };
        }
    } catch (error) {
        return { success: false, error: error.message };
    }
});

// ─────────────────────────────────────────────────────────────────────────────
// Modular Installation
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('install-modules', async (event, modules) => {
    const scriptPath = path.join(PROJECT_ROOT, 'scripts', 'install-modules.sh');
    if (!fs.existsSync(scriptPath)) {
        return { success: false, error: 'install-modules.sh not found' };
    }
    if (!Array.isArray(modules) || modules.length === 0) {
        return { success: false, error: 'modules must be a non-empty array' };
    }

    // SECURITY: Odoo module names are ^[a-z][a-z0-9_]*$
    const safeModules = modules.filter(m =>
        typeof m === 'string' && /^[a-z][a-z0-9_]*$/.test(m)
    );
    if (safeModules.length !== modules.length) {
        return { success: false, error: 'One or more module names were invalid' };
    }

    const args = [scriptPath, '--force', '--auto', `--modules=${safeModules.join(',')}`];

    return new Promise((resolve) => {
        const proc = spawn('bash', args, {
            cwd: PROJECT_ROOT,
            env: { ...process.env, VIRTUAL_ENV: VENV_DIR },
            shell: false,
        });

        let output = '';
        proc.stdout.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stdout', data: text });
        });

        proc.stderr.on('data', (data) => {
            const text = data.toString();
            output += text;
            mainWindow?.webContents.send('install-output', { type: 'stderr', data: text });
        });

        proc.on('close', (code) => {
            if (code === 0) {
                resolve({ success: true, output });
            } else {
                resolve({ success: false, error: output || `Process exited with code ${code}` });
            }
        });
    });
});

// Credentials for the Coordinator's secrets API (Odoo, port 8069), as
// base64 "login:password". Interim until ADR-034 sign-in replaces it with
// the user's own token. Throws when ODOO_ADMIN_PASSWORD is missing or a
// placeholder; every caller is inside a try and returns the error to the
// page. The login is ODOO_ADMIN_LOGIN, or Odoo's administrator login
// 'admin' (a user name, not a password).
async function getOdooAuthToken() {
    const env = _readEnvFile();
    const password = requiredSetting(env, 'ODOO_ADMIN_PASSWORD');
    const login = (env.ODOO_ADMIN_LOGIN || 'admin').trim();
    return Buffer.from(`${login}:${password}`).toString('base64');
}

// Helper to get internal server URL
async function getServerUrlInternal() {
    try {
        const configPath = path.join(app.getPath('userData'), 'config.json');
        if (fs.existsSync(configPath)) {
            const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
            if (config.proxyUrl) {
                return config.proxyUrl;
            }
        }
    } catch (error) {
        logError(`Error reading config: ${error.message}`);
    }
    return 'http://localhost';
}


// =============================================================================
// EMERGENCY ACCESS (SQL injection fix)
// =============================================================================
// SECURITY: no user-supplied string is pasted into SQL. Create and revoke
// send their SQL on stdin with psql variables (see emergency-access.js):
// psql does not expand :'var' inside -c, so those statements used to fail
// with a syntax error every time.
// =============================================================================

// input: optional psql script written to stdin.
function _psql(args, input) {
    return new Promise((resolve) => {
        const proc = spawn('docker', [
            'compose', '-f', COMPOSE_FILE, 'exec', '-T', 'postgres',
            'psql', '-U', 'odoo', '-d', 'odoo', ...args,
        ], {
            cwd: path.dirname(COMPOSE_FILE),
            shell: false,
        });
        let output = '';
        proc.stdout.on('data', d => { output += d.toString(); });
        proc.stderr.on('data', d => { output += d.toString(); });
        proc.on('error', err => resolve({ code: -1, output: err.message }));
        proc.on('close', code => resolve({ code, output }));
        proc.stdin.on('error', () => {});
        proc.stdin.end(input || '');
    });
}

registerSafe('list-emergency-audit', async () => {
    const result = await _psql([
        '-t', '-c',
        'SELECT login, action, ip_address, performed_at FROM nettrades_emergency_audit ORDER BY performed_at DESC LIMIT 50;',
    ]);
    return result.code === 0
        ? { success: true, data: result.output }
        : { success: false, error: result.output };
});

registerSafe('list-emergency-users', async () => {
    const result = await _psql([
        '-t', '-c',
        'SELECT login, valid_until, last_used FROM nettrades_emergency_users ORDER BY created_at DESC;',
    ]);
    return result.code === 0
        ? { success: true, data: result.output }
        : { success: false, error: result.output };
});

registerSafe('revoke-emergency-user', async (event, login) => {
    if (!emergencyAccess.validateLogin(login)) {
        return { success: false, error: `Invalid login: ${login}` };
    }
    const result = await _psql(['-X', '-q'], emergencyAccess.revokeScript(login));
    return result.code === 0
        ? { success: true }
        : { success: false, error: result.output };
});

registerSafe('create-emergency-user', async (event, duration) => {
    const password = emergencyAccess.generatePassword();
    const hours = emergencyAccess.clampHours(duration);
    const validUntil = new Date(Date.now() + hours * 3600000)
        .toISOString().replace('T', ' ').slice(0, 19);

    const result = await _psql(['-X', '-q'], emergencyAccess.createScript(password, validUntil));
    return result.code === 0
        ? { success: true, password, validUntil }
        : { success: false, error: result.output };
});


// ─────────────────────────────────────────────────────────────────────────────
// Window Controls
// ─────────────────────────────────────────────────────────────────────────────

registerSafe('minimize-window', () => {
    if (mainWindow) mainWindow.minimize();
});

registerSafe('maximize-window', () => {
    if (mainWindow) {
        if (mainWindow.isMaximized()) {
            mainWindow.unmaximize();
        } else {
            mainWindow.maximize();
        }
    }
});

registerSafe('close-window', () => {
    if (mainWindow) mainWindow.close();
});

// =============================================================================
// WINDOW CONTROLS — must use ipcMain.on because preload uses ipcRenderer.send
// =============================================================================

ipcMain.on('window-minimize', (event) => {
    if (!isTrustedSender(event)) return;
    if (mainWindow) mainWindow.minimize();
});

ipcMain.on('window-maximize', (event) => {
    if (!isTrustedSender(event)) return;
    if (mainWindow) {
        if (mainWindow.isMaximized()) mainWindow.unmaximize();
        else mainWindow.maximize();
    }
});

ipcMain.on('window-close', (event) => {
    if (!isTrustedSender(event)) return;
    if (mainWindow) mainWindow.close();
});

registerSafe('show-window', () => {
    if (mainWindow) mainWindow.show();
    return { success: true };
});

// =============================================================================
// PLATFORM GPUs (fixed 2026-10-30 to use httpWithRetry)
// =============================================================================
// Combines:
//   - Local GPUs (V100) via nvidia-smi / sysfs
//   - Spoke GPUs from Odoo `gpu.node.gpus` JSON, one entry per registered node
//
// The Odoo query now goes through httpWithRetry() so a 429 from the proxy
// does not blank the GPUs tab.
// =============================================================================

function _readEnvFile() {
    try {
        if (!fs.existsSync(ENV_FILE)) return {};
        const content = fs.readFileSync(ENV_FILE, 'utf8');
        const out = {};
        for (const line of content.split('\n')) {
            const m = line.match(/^([A-Z_][A-Z0-9_]*)=(.*)$/);
            if (!m) continue;
            let v = m[2].trim();
            if ((v.startsWith('"') && v.endsWith('"')) ||
                (v.startsWith("'") && v.endsWith("'"))) {
                v = v.slice(1, -1);
            }
            out[m[1]] = v;
        }
        return out;
    } catch {
        return {};
    }
}

registerSafe('get-platform-gpus', async () => {
    const result = { local: [], spokes: [], errors: [] };

    // ---- Local GPUs (V100 / host) ----
    try {
        const hardware = await (async () => {
            return detectGPUs();
        })();
        result.local = (hardware || []).map((g, i) => {
            const memMatch = String(g.memory || '').match(/(\d+)/);
            return {
                index: i,
                vendor: g.vendor || 'nvidia',
                model: g.name || 'Unknown',
                memory_mb: memMatch ? parseInt(memMatch[1]) : 0,
                compute_capability: g.computeCapability || null,
            };
        });
    } catch (e) {
        result.errors.push(`Local GPU detection: ${e.message}`);
    }

    // ---- Spoke GPUs (from Odoo) ----
    try {
        const proxyUrl = 'http://localhost:8090';
        // Throws (caught below, reported in result.errors) when a setting
        // is missing or a placeholder.
        const { db: odooDb, uid: odooUser, password: odooPass, apiKey: proxyKey } =
            odooProxyCall(_readEnvFile());

        const payload = {
            jsonrpc: '2.0', method: 'call', id: 1,
            params: {
                service: 'object', method: 'execute_kw',
                args: [
                    odooDb, odooUser, odooPass,
                    'gpu.node', 'search_read',
                    [[['state', '=', 'active']]],
                    {
                        fields: [
                            'id', 'hostname', 'endpoint', 'wireguard_ip',
                            'gpus', 'compute_profile',
                            'inference_capability', 'status',
                            'gpu_utilisation_pct', 'last_seen',
                        ]
                    },
                ],
            },
        };

        const resp = await httpWithRetry(`${proxyUrl}/jsonrpc`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-API-Key': proxyKey },
            body: JSON.stringify(payload),
        });
        if (!resp.ok) {
            result.errors.push(`Odoo GPU query: HTTP ${resp.status}`);
        } else {
            const body = await resp.json();
            if (body.error) {
                result.errors.push(`Odoo GPU query: ${JSON.stringify(body.error).slice(0, 200)}`);
            } else {
                for (const node of body.result || []) {
                    let gpus = node.gpus || [];
                    if (typeof gpus === 'string') {
                        try { gpus = JSON.parse(gpus); } catch { gpus = []; }
                    }
                    let profile = node.compute_profile || {};
                    if (typeof profile === 'string') {
                        try { profile = JSON.parse(profile); } catch { profile = {}; }
                    }
                    result.spokes.push({
                        node_id: node.id,
                        hostname: node.hostname || `node-${node.id}`,
                        endpoint: node.endpoint || '',
                        ip: node.wireguard_ip || '',
                        status: node.status || 'unknown',
                        inference_capability: node.inference_capability || 'rpc_worker',
                        gpu_utilisation_pct: node.gpu_utilisation_pct || 0,
                        last_seen: node.last_seen,
                        model_cached: !!profile.model_cached,
                        ram_gb: profile.ram_gb || 0,
                        cpu_model: profile.cpu_model || '',
                        cpu_cores: profile.cpu_cores || 0,
                        rpc_backends: profile.rpc_backends || [],
                        gpus: gpus.map((g, i) => ({
                            index: g.index ?? i,
                            vendor: g.vendor || 'unknown',
                            model: g.model || 'Unknown',
                            memory_mb: g.memory_mb || 0,
                            rpc_port: g.rpc_port || (50052 + i),
                            gfx_target: g.gfx_target || null,
                            hsa_override: g.hsa_override_gfx_version || null,
                            compute_capability: g.compute_capability || null,
                        })),
                    });
                }
            }
        }
    } catch (e) {
        result.errors.push(`Spoke GPU query: ${e.message}`);
    }

    return { success: true, data: result };
});

// =============================================================================
// CHAT INVOCATION (NEW 2026-10-22)
// =============================================================================
// Real POST to LangGraph /invoke. Replaces the mock proxyCreateJob /
// proxyGetJob for chat purposes. Preserves the thread_id across messages so
// the supervisor's session affinity works (RPC cluster stays pinned across
// turns, which is what makes Claim 2 a distributed session rather than one
// isolated request).
//
// Returns:
//   { success: true, data: {...}, status: 200, thread_id, active_track }
//   { success: false, status: 503, retryAfter: 30, error: "..." }   (ClusterRecovering)
//   { success: false, status: 401, error: "Invalid API key" }
//   { success: false, status: 500, error: "..." }
// =============================================================================

registerSafe('chat-invoke', async (_evt, opts) => {
    const { messages, threadId, modelOverride } = opts || {};
    if (!Array.isArray(messages) || messages.length === 0) {
        return { success: false, status: 400, error: 'messages is required' };
    }

    const env = _readEnvFile();
    const langgraphUrl = (loadHubConfig().langgraph_url || 'http://localhost:8000')
        .replace(/\/+$/, '');
    const apiKey = env.LANGGRAPH_API_KEY || '';

    const tid = threadId || crypto.randomUUID();

    // The supervisor expects state in `input`. It reads state["messages"]
    // to extract the last user message. It also reads state["thread_id"]
    // which /invoke sets from config.configurable.thread_id.
    const payload = {
        input: {
            messages: messages.map(m => ({ role: m.role, content: m.content })),
        },
        config: {
            configurable: { thread_id: tid },
        },
    };
    if (modelOverride) {
        payload.input.model_override = modelOverride;
    }

    try {
        const resp = await fetch(`${langgraphUrl}/invoke`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-API-Key': apiKey,
            },
            body: JSON.stringify(payload),
        });

        // 503 = ClusterRecovering — the supervisor raised it because the
        // pinned RPC cluster is unreachable and no fallback is permitted.
        // Return Retry-After so the UI can show a countdown.
        if (resp.status === 503) {
            let detail = 'The inference cluster is recovering. Please retry.';
            try {
                const body = await resp.json();
                if (body.detail) detail = body.detail;
            } catch {}
            const retryAfter = parseInt(resp.headers.get('Retry-After') || '30', 10);
            return {
                success: false,
                status: 503,
                retryAfter,
                thread_id: tid,
                error: detail,
            };
        }

        if (!resp.ok) {
            let detail = `HTTP ${resp.status}`;
            try {
                const body = await resp.json();
                if (body.detail) detail = body.detail;
                else if (body.error) detail = body.error;
            } catch {
                try { detail = (await resp.text()).slice(0, 300); } catch {}
            }
            return { success: false, status: resp.status, error: detail, thread_id: tid };
        }

        const data = await resp.json();

        // Extract the response text and the routing decision.
        // LangGraph returns: { intent, messages, analysis, inference_track, ... }
        const reply = data.analysis || '(empty response)';
        const activeTrack = data.inference_track || null;

        return {
            success: true,
            status: 200,
            data,
            reply,
            thread_id: tid,
            intent: data.intent || null,
            active_track: activeTrack,
            route_source: data.route_source || null,
        };
    } catch (e) {
        // Network error — LangGraph container down or network blocked.
        return {
            success: false,
            status: 0,
            error: `Cannot reach LangGraph at ${langgraphUrl}: ${e.message}`,
            thread_id: tid,
        };
    }
});

// =============================================================================
// MODEL UPLOAD (NEW 2026-10-22)
// =============================================================================
// Opens a native file dialog, then copies the selected file into MODELS_DIR.
// Supports .gguf (llama.cpp), .safetensors (HF single file), and directories
// containing config.json (HF model). For directories, the user must select
// any file inside and we copy the whole directory.
// =============================================================================

registerSafe('upload-model', async () => {
    if (!mainWindow) {
        return { success: false, error: 'No main window' };
    }

    const result = await dialog.showOpenDialog(mainWindow, {
        title: 'Select a model file or a HuggingFace model directory',
        properties: ['openFile', 'openDirectory'],
        filters: [
            { name: 'GGUF / Safetensors', extensions: ['gguf', 'safetensors', 'bin'] },
            { name: 'HuggingFace config', extensions: ['json'] },
            { name: 'All files', extensions: ['*'] },
        ],
    });

    if (result.canceled || !result.filePaths || result.filePaths.length === 0) {
        return { success: false, canceled: true };
    }

    const srcPath = result.filePaths[0];
    const stat = fs.statSync(srcPath);
    let destPath;

    try {
        if (!fs.existsSync(MODELS_DIR)) {
            fs.mkdirSync(MODELS_DIR, { recursive: true });
        }

        if (stat.isDirectory()) {
            // HuggingFace model directory — copy the whole directory.
            const dirname = path.basename(srcPath);
            destPath = path.join(MODELS_DIR, dirname);
            if (fs.existsSync(destPath)) {
                return {
                    success: false,
                    error: `A model named "${dirname}" already exists in ${MODELS_DIR}. Delete it first.`,
                };
            }
            // Recursive copy
            fs.cpSync(srcPath, destPath, { recursive: true });
        } else {
            // Single file (GGUF, safetensors, bin).
            const filename = path.basename(srcPath);
            destPath = path.join(MODELS_DIR, filename);
            if (fs.existsSync(destPath)) {
                return {
                    success: false,
                    error: `A model named "${filename}" already exists in ${MODELS_DIR}. Delete it first.`,
                };
            }
            fs.copyFileSync(srcPath, destPath);
        }

        logSuccess(`Model uploaded: ${destPath}`);
        return { success: true, path: destPath };
    } catch (error) {
        logError(`Model upload failed: ${error.message}`);
        return { success: false, error: error.message };
    }
});

// =============================================================================
// WSL HELPERS (NEW 2026-10-22)
// =============================================================================
// The Launcher's Dashboard shows a WSL status banner on Windows. These
// handlers detect WSL2, its Ubuntu distro, and offer install buttons.
// On Linux (the V100 demo host) they return "not applicable" without error.
// =============================================================================

registerSafe('check-wsl', async () => {
    if (process.platform !== 'win32') return true; // N/A on Linux/macOS
    try {
        await execPromise('wsl --status');
        return true;
    } catch {
        return false;
    }
});

registerSafe('check-wsl-distro', async () => {
    if (process.platform !== 'win32') return true;
    try {
        const { stdout } = await execPromise('wsl --list --quiet');
        return /ubuntu/i.test(stdout);
    } catch {
        return false;
    }
});

registerSafe('install-wsl', async () => {
    if (process.platform !== 'win32') {
        return { success: false, error: 'Not on Windows' };
    }
    // Elevate: prompt for admin and run wsl --install
    return new Promise((resolve) => {
        const cmd = 'powershell -NoProfile -Command "Start-Process wsl -ArgumentList \'--install --no-distribution\' -Verb RunAs -Wait"';
        exec(cmd, (error, _stdout, stderr) => {
            if (error) resolve({ success: false, error: stderr || error.message });
            else resolve({ success: true, message: 'WSL2 installation started. Restart may be required.' });
        });
    });
});

registerSafe('install-ubuntu', async () => {
    if (process.platform !== 'win32') {
        return { success: false, error: 'Not on Windows' };
    }
    return new Promise((resolve) => {
        const cmd = 'powershell -NoProfile -Command "Start-Process wsl -ArgumentList \'--install -d Ubuntu-24.04\' -Verb RunAs -Wait"';
        exec(cmd, (error, _stdout, stderr) => {
            if (error) resolve({ success: false, error: stderr || error.message });
            else resolve({ success: true, message: 'Ubuntu 24.04 install started.' });
        });
    });
});

registerSafe('open-wsl-terminal', async () => {
    if (process.platform !== 'win32') {
        // On Linux just open the user's default terminal in the project root
        shell.openPath(PROJECT_ROOT);
        return { success: true };
    }
    return new Promise((resolve) => {
        exec('cmd.exe /c start wsl.exe', (error) => {
            if (error) resolve({ success: false, error: error.message });
            else resolve({ success: true });
        });
    });
});

// =============================================================================
// End of main.js
// =============================================================================
