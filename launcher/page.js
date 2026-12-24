// =============================================================================
// FILE: launcher/page.js
// PURPOSE:
//   The Launcher page's script: tab switching, IPC calls through window.api,
//   rendering and state. It was an inline <script> block in index.html and
//   moved here unchanged, so the page can run under a Content Security
//   Policy that allows only scripts loaded from files (script-src 'self',
//   issue #195). Loaded by index.html after page-actions.js and modules.js.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
        // =========================================================================
        // NETTRADES Launcher – Full Renderer Logic
        // =========================================================================
        // This file implements all UI logic, tab switching, API calls, and state management.
        // All Odoo nettrades_* module functionality is exposed via the Electron API.
        // =========================================================================

        // ─── State ───
        let state = {
            viewLevel: 'simple', // #300: set from config.json by loadViewLevel()
            currentView: 'dashboard',
            isAuthenticated: false,
            backend: null,
            platform: null,
            featureFlags: {},
            gpuNodes: [],
            models: [],
            jobs: [],
            containers: [],
            messages: [],
            // '' until fillChatModels() picks one: 'node:<file>.gguf' (this
            // computer's Node) or 'coordinator' (the Coordinator's agent).
            selectedModel: '',
            temperature: 0.7,
            isLoading: false,
            chatStreamId: null, // the streamed answer being written (#347)
            setupProgress: 0,
            setupRunning: false,
            nodes: [],
            wireguardRunning: false,
            wireguardPeers: 0,
            wireguardPeersList: [],
            proxyUrl: 'http://localhost:8080',
            enterpriseBackend: 'odoo',
            deploymentMode: 'hub',
            version: '1.0.0',
            logs: '',
            isPlatformSetup: false,
            selectedProfile: null,
            selectedPhases: [],
            selectedTenantType: 'enterprise',
            isInstalling: false,
            wslStatus: { installed: false, distro: false },
            mode: 'hub', // 'hub', 'spoke', 'development'
            // NEW (2026-10): consumed by the Cluster, Routing, and Tokens views.
            activeTrack: null,           // last known inference track, or null
            selectedClusterId: 1,        // default cluster for the Tokens/Cluster tabs
            hubConfig: {                 // populated on DOMContentLoaded from IPC
                dynamo_url: '', langgraph_url: '', odoo_url: '',
            },
        };

        // ─── Safe DOM Helpers ───
        // "1.2.0" -> "v1.2.0"; a dev build's git describe ("f2d74f2",
        // "327adbe", "dev") is shown as it is, not as "vf2d74f2".
        // Tested in test/version-label.test.js.
        function versionLabel(v) { v = String(v || '').trim(); return !v ? '?' : /^\d+\.\d+/.test(v) ? `v${v}` : v; }

        function safeSetText(id, value) {
            const el = document.getElementById(id);
            if (el) el.textContent = value;
        }

        function safeSetDisplay(id, display) {
            const el = document.getElementById(id);
            if (el) el.style.display = display;
        }

        function safeSetInnerHTML(id, html) {
            const el = document.getElementById(id);
            if (el) el.innerHTML = html;
        }

        function safeSetValue(id, value) {
            const el = document.getElementById(id);
            if (el) el.value = value;
        }

        function safeAddClass(id, className) {
            const el = document.getElementById(id);
            if (el) el.classList.add(className);
        }

        function safeRemoveClass(id, className) {
            const el = document.getElementById(id);
            if (el) el.classList.remove(className);
        }

        // ─── Global: NETTRADES Networking Service repair handler ───
        //
        // This is defined at the top level because the service status panel
        // (created inside views.dashboard) calls it via its onclick attribute.
        // The panel itself is created inside views.dashboard() so it has
        // access to the `container` variable; this handler does not need
        // any scope beyond `window`, so it stays global.
        //
        // Part of the code for the NETTRADES Networking Service, a Go-based
        // Windows service using the official Go extended standard library
        // golang.org/x/sys/windows/svc for NETTRADES WSL Port Forwarding.
        //
        // The problem it solves:
        // WSL2 runs in NAT mode. The WSL distro has a different IP address
        // on a private virtual subnet that only the Windows host can route
        // to. The Windows host's vEthernet (WSL) adapter is the only thing
        // that can reach WSL. Other machines cannot reach it directly —
        // that is why ping works from the LAN but TCP to WSL does not.
        // After WSL restarts (e.g., after `wsl --shutdown`) the WSL IP
        // changes.
        //
        // Windows 10 does not support mirrored networking mode.
        // networkingMode=mirrored — the single-line fix that makes WSL2
        // share the Windows host's IP — is only available on Windows 11
        // 22H2 and later. It does not exist on Windows 10. On Windows 10,
        // WSL2 is locked into NAT mode.
        //
        // The service runs as LocalSystem, starts at boot, and maintains
        // netsh portproxy rules for the ports listed in the Go service's
        // PortsToForward constant (8069, 8000, 3002).
        // (repairNetSvc() was removed with the WSL port-forwarding service, issue #70.)

        // ─── DOM Ready ───
        document.addEventListener('DOMContentLoaded', async () => {
            // Get platform info
            try {
                const platform = await window.api.getPlatform();
                state.platform = platform;
                state.proxyUrl = platform.proxyUrl || 'http://localhost:8080';
                state.backend = platform.backend || 'odoo';
                state.deploymentMode = platform.deploymentMode || 'hub';
                state.version = platform.version || '1.0.0';
                document.getElementById('app-version').textContent = versionLabel(state.version);
                updateBackendIndicator(state.backend);
                updateDeploymentModeBadge(state.deploymentMode);
                const _settingsUrlInput = document.getElementById('settings-server-url');
                if (_settingsUrlInput) _settingsUrlInput.value = state.proxyUrl;
            } catch (e) { console.error('Failed to get platform:', e); }

            // Check WSL status (Windows only).
            //
            // NOTE: The NETTRADES Networking Service status panel is
            // rendered inside views.dashboard() so that it has access to
            // the dashboard's `container` element. It is NOT created here
            // because this scope has no `container` variable.
            if (state.platform && state.platform.os === 'win32') {
                // Intentionally empty. The panel is created in views.dashboard.
            }

            // Get feature flags
            try {
                const flags = await window.api.getFeatureFlags();
                state.featureFlags = flags;
                applyFeatureFlags(flags);
            } catch (e) { console.error('Failed to get feature flags:', e); }

            // Get enterprise backend
            try {
                const backend = await window.api.getEnterpriseBackend();
                if (backend) {
                    state.enterpriseBackend = backend;
                    updateBackendIndicator(backend);
                    const select = document.getElementById('settings-enterprise-backend');
                    if (select) select.value = backend;
                }
            } catch (e) { console.error('Failed to get enterprise backend:', e); }

            // Get deployment mode
            try {
                const mode = await window.api.getDeploymentMode();
                if (mode) {
                    state.deploymentMode = mode;
                    updateDeploymentModeBadge(mode);
                    state.mode = mode;
                }
            } catch (e) { console.error('Failed to get deployment mode:', e); }

            // Check if platform is set up
            try {
                state.isPlatformSetup = await window.api.isPlatformSetup();
                if (state.isPlatformSetup) {
                    const btn = document.getElementById('btn-quick-setup');
                    if (btn) {
                        btn.textContent = '✅ Already Set Up';
                        btn.style.background = 'linear-gradient(135deg, #22c55e, #16a34a)';
                        btn.disabled = true;
                    }
                }
            } catch (e) { console.error('Failed to check platform setup:', e); }

            // Load initial data
            await refreshModels();
            await refreshGPUs();
            await refreshContainers();

            // Setup IPC listeners
            setupIpcListeners();

            // Render deployment cards
            renderDeploymentCards();

            // Tab navigation
            document.querySelectorAll('.nav-item[data-tab]').forEach(item => {
                item.addEventListener('click', () => {
                    switchTab(item.dataset.tab);
                });
            });

            // Deployment navigation
            document.getElementById('btn-deploy-next')?.addEventListener('click', () => {
                if (!state.selectedProfile) return;
                document.getElementById('deploy-step-1').style.display = 'none';
                document.getElementById('deploy-step-2').style.display = 'block';
                updateModuleRecommendations();
                updateDeploySummary();
            });

            document.getElementById('btn-deploy-back')?.addEventListener('click', () => {
                document.getElementById('deploy-step-2').style.display = 'none';
                document.getElementById('deploy-step-1').style.display = 'block';
            });

            document.getElementById('btn-deploy-start')?.addEventListener('click', () => {
                // SPOKE MODE: delegate to the Launcher's IPC handler for
                // install-spoke.sh. This bypasses the generic run-install
                // path entirely, because the spoke installer is a different
                // script with a different contract.
                if (state.mode === 'spoke') {
                    // A GPU worker (#322): the Coordinator's address and the
                    // join token from configure-hub-for-spokes.sh. The token
                    // goes to the installer's standard input (main.js).
                    const coordinator = document.getElementById('spoke-hub-host')?.value?.trim();
                    const token = document.getElementById('spoke-token')?.value?.trim();
                    const nodeName = document.getElementById('spoke-node-name')?.value?.trim();

                    if (!coordinator || !token) {
                        showToast('The Coordinator address and the enrolment token are required for a GPU worker', 'warning');
                        return;
                    }

                    document.getElementById('deploy-step-3').style.display = 'block';
                    document.getElementById('install-status-badge').textContent = '⏳ Installing spoke...';
                    document.getElementById('install-status-badge').className = 'status-badge status-unknown';

                    window.api.runSpokeInstall({ coordinator, token, nodeName })
                        .then((result) => {
                            if (result.success) {
                                showToast('✅ Spoke installed successfully', 'success');
                                document.getElementById('install-status-badge').textContent = '✅ Complete';
                                document.getElementById('install-status-badge').className = 'status-badge status-running';
                                document.getElementById('install-progress-fill').style.width = '100%';
                                document.getElementById('install-progress-label').textContent = '✅ Spoke installation complete';
                            } else {
                                showToast(`❌ Spoke install failed: ${result.error}`, 'error');
                                document.getElementById('install-status-badge').textContent = '❌ Failed';
                                document.getElementById('install-status-badge').className = 'status-badge status-stopped';
                            }
                        });
                    return;
                }

                // HUB / DEVELOPMENT / CUSTOM: existing behaviour.
                startDeployment();
            });

            document.getElementById('btn-install-cancel')?.addEventListener('click', cancelInstallation);

            // Tenant selection
            document.querySelectorAll('.select-tenant').forEach(btn => {
                btn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    const type = this.dataset.type;
                    const option = this.closest('.tenant-option');
                    document.querySelectorAll('.tenant-option').forEach(el => el.classList.remove('selected'));
                    option.classList.add('selected');
                    document.getElementById('tenant-details').style.display = 'block';
                    const typeNames = { enterprise: 'Enterprise', freelancer: 'Freelancer', home: 'Home User' };
                    document.getElementById('selected-tenant-type').textContent = typeNames[type] || type;
                    document.getElementById('selected-tenant-description').textContent =
                        option.querySelector('.desc')?.textContent || '';
                    state.selectedTenantType = type;
                });
            });

            document.getElementById('deploy-tenant-btn')?.addEventListener('click', deployWithTenantConfig);
            document.getElementById('btn-quick-setup')?.addEventListener('click', runQuickSetup);

            // WSL Install button
            document.getElementById('btn-install-wsl')?.addEventListener('click', installWSL);
            document.getElementById('btn-install-ubuntu')?.addEventListener('click', installUbuntu);

            // Mode selector
            document.querySelectorAll('.mode-btn').forEach(btn => {
                btn.addEventListener('click', () => {
                    document.querySelectorAll('.mode-btn').forEach(b => b.classList.remove('active'));
                    btn.classList.add('active');
                    state.mode = btn.dataset.mode;
                    updateModeUI(state.mode);
                });
            });

            const backendSelect = document.getElementById('settings-enterprise-backend');
            if (backendSelect) {
                backendSelect.addEventListener('change', saveEnterpriseBackend);
            }

            // Environment toggle
            document.querySelectorAll('input[name="env"]').forEach(radio => {
                radio.addEventListener('change', () => {
                    const isProduction = radio.value === 'production';
                    const domainInput = document.getElementById('domain-input');
                    if (domainInput) {
                        domainInput.style.display = isProduction ? 'inline-block' : 'none';
                    }
                    document.getElementById('config-env').textContent = isProduction ? 'Production' : 'Development';
                });
            });

            // Load server URL
            const urlInput = document.getElementById('settings-server-url');
            if (urlInput) {
                const url = await window.api.getServerUrl();
                urlInput.value = url || 'http://localhost';
            }

            // Simple or Advanced view (#300), then its start screen.
            await loadViewLevel();
            switchTab(ViewLevel.startTab(state.viewLevel));
            // First start: the welcome (#302). Not awaited: the page is usable
            // while the NODE reports its hardware.
            maybeShowWelcome();

            // Auto-refresh
            setInterval(() => {
                refreshModels();
                refreshGPUs();
                refreshContainers();
            }, 30000);

            // ─── UI polling (moved from views.dashboard) ───
            // These used to be setInterval() calls inside the view functions,
            // so every tab switch added another interval (leak). They now run
            // once, guarded by state.currentView so inactive tabs do nothing.
            setInterval(() => {
                if (state.currentView === 'dashboard') {
                    refreshActiveTrack();
                    refreshDemoStatus();
                }
            }, 10000);

            // Start container auto-refresh
            startContainerAutoRefresh();

            // Show the window (in case it wasn't already)
            window.api.showWindow?.();
        });

        // ─── WSL Status Check ───
        async function checkWSLStatus() {
            try {
                const installed = await window.api.checkWSL();
                const distro = await window.api.checkWSLDistro();
                state.wslStatus.installed = installed;
                state.wslStatus.distro = distro;
                updateWSLBanner();
            } catch (e) {
                console.error('Failed to check WSL status:', e);
                state.wslStatus.installed = false;
                state.wslStatus.distro = false;
                updateWSLBanner();
            }
        }

        function updateWSLBanner() {
            const banner = document.getElementById('wsl-banner');
            if (!banner) return;
            const dot = banner.querySelector('.dot');
            const statusText = banner.querySelector('.status-text');
            const actions = banner.querySelector('.wsl-actions');

            if (state.wslStatus.installed && state.wslStatus.distro) {
                dot.className = 'dot green';
                statusText.textContent = '✅ WSL2 with Ubuntu 24.04 is ready';
                actions.innerHTML = `<button class="btn btn-sm btn-primary" data-action="openWSLTerminal">Open WSL</button>`;
            } else if (state.wslStatus.installed && !state.wslStatus.distro) {
                dot.className = 'dot yellow';
                statusText.textContent = '⚠️ WSL2 installed, but Ubuntu 24.04 is missing';
                actions.innerHTML = `<button class="btn btn-sm btn-primary" id="btn-install-ubuntu" data-action="installUbuntu">Install Ubuntu</button>`;
            } else {
                dot.className = 'dot red';
                statusText.textContent = '❌ WSL2 is not installed';
                actions.innerHTML = `<button class="btn btn-sm btn-primary" id="btn-install-wsl" data-action="installWSL">Install WSL2</button>`;
            }
        }

        // ─── WSL Installation Functions ───
        async function installWSL() {
            showModal(`
                <h2 style="margin-bottom:12px;">🔧 Install WSL2</h2>
                <p>This will install Windows Subsystem for Linux 2 (WSL2) with Ubuntu 24.04.</p>
                <p style="color:#ffbd2e;margin:12px 0;"><strong>⚠️ Administrator privileges required.</strong></p>
                <p>You will be prompted for administrator password during installation.</p>
                <div style="display:flex;gap:12px;margin-top:16px;">
                    <button class="btn btn-primary" data-action="confirmInstallWSL">Install WSL2</button>
                    <button class="btn btn-secondary" data-action="closeModal">Cancel</button>
                </div>
            `);
        }

        async function confirmInstallWSL() {
            closeModal();
            showToast('Installing WSL2... This may take several minutes.', 'info');
            try {
                const result = await window.api.installWSL();
                if (result.success) {
                    showToast('✅ WSL2 installed successfully! Please restart your computer.', 'success');
                    await checkWSLStatus();
                } else {
                    showToast(`❌ WSL2 installation failed: ${result.error}`, 'error');
                }
            } catch (e) {
                showToast(`❌ WSL2 installation failed: ${e.message}`, 'error');
            }
        }

        async function installUbuntu() {
            showToast('Installing Ubuntu 24.04... This may take several minutes.', 'info');
            try {
                const result = await window.api.installUbuntu();
                if (result.success) {
                    showToast('✅ Ubuntu 24.04 installed successfully!', 'success');
                    await checkWSLStatus();
                } else {
                    showToast(`❌ Ubuntu installation failed: ${result.error}`, 'error');
                }
            } catch (e) {
                showToast(`❌ Ubuntu installation failed: ${e.message}`, 'error');
            }
        }

        async function openWSLTerminal() {
            await window.api.openWSLTerminal();
        }

        // ─── Feature Flags ───
        function applyFeatureFlags(flags) {
            const map = {
                askSomeone: 'ask-someone',
                goodAnswer: 'good-answer',
                training: 'training',
                gpuMarketplace: 'marketplace',
            };
            for (const [key, tab] of Object.entries(map)) {
                const item = document.querySelector(`.nav-item[data-tab="${tab}"]`);
                if (item) {
                    item.style.display = flags[key] ? '' : 'none';
                }
            }
            refreshNavSections();
        }

        // ─── Simple and Advanced views (#300, view-level.js) ───
        // Simple hides sidebar entries and "advanced-only" parts of screens;
        // it turns nothing off, and a link to another screen still opens it.
        function refreshNavSections() {
            document.querySelectorAll('.sidebar .nav-section').forEach(section => {
                const shown = [...section.querySelectorAll('.nav-item[data-tab]')].some(
                    item => !item.classList.contains('hidden-by-view') && item.style.display !== 'none');
                section.classList.toggle('hidden-by-view', !shown);
            });
        }

        function applyViewLevel(level) {
            state.viewLevel = ViewLevel.normaliseLevel(level);
            const simple = state.viewLevel === 'simple';
            document.body.classList.toggle('view-simple', simple);
            document.querySelectorAll('.nav-item[data-tab]').forEach(item => {
                item.classList.toggle('hidden-by-view', !ViewLevel.isVisible(state.viewLevel, item.dataset.tab));
            });
            refreshNavSections();
            const toggle = document.getElementById('view-level-toggle');
            if (toggle) toggle.textContent = simple ? 'Show advanced screens' : 'Simple view';
            const select = document.getElementById('settings-view-level');
            if (select) select.value = state.viewLevel;
        }

        async function loadViewLevel() {
            let level = 'simple';
            try {
                const r = await window.api.viewLevelGet();
                if (r && r.success) level = r.level;
            } catch (_) { /* the Simple view */ }
            applyViewLevel(level);
        }

        async function setViewLevel(level) {
            const r = await window.api.viewLevelSet(level);
            if (!r || !r.success) {
                showToast(`❌ ${r && r.error ? r.error : 'Could not save the view'}`, 'error');
                applyViewLevel(state.viewLevel);
                return;
            }
            // main.js accepted it (and checked it): show the level asked for.
            applyViewLevel(level);
            // The screen on show may be hidden now: go to the level's start.
            const current = document.querySelector('.nav-item.active[data-tab]');
            if (!current || current.classList.contains('hidden-by-view')) {
                switchTab(ViewLevel.startTab(state.viewLevel));
            }
            showToast(state.viewLevel === 'simple' ? 'Simple view' : 'All screens shown', 'info');
        }

        function toggleViewLevel() {
            return setViewLevel(state.viewLevel === 'advanced' ? 'simple' : 'advanced');
        }

        // ─── Backend Indicator ───
        function updateBackendIndicator(backend) {
            const indicator = document.getElementById('backend-indicator');
            if (!indicator) return;
            const icons = { odoo: '🔷', salesforce: '☁️', sap: '💼', oracle: '🟠' };
            indicator.textContent = `${icons[backend] || '🔗'} ${backend.charAt(0).toUpperCase() + backend.slice(1)}`;
            state.enterpriseBackend = backend;
        }

        function updateDeploymentModeBadge(mode) {
            const badge = document.getElementById('deployment-mode-badge');
            if (!badge) return;
            const labels = { hub: '🌐 Hub', spoke: '🔄 Spoke', addon: '📦 Add-on' };
            badge.textContent = labels[mode] || mode;
            badge.className = `deployment-mode-badge advanced-only ${mode}`;
            badge.style.display = 'inline-block';
        }

        // ─── Mode UI ───
        function updateModeUI(mode) {
            const deployStep2 = document.getElementById('deploy-step-2');
            const deployStep3 = document.getElementById('deploy-step-3');
            const tenantSection = document.querySelector('.tenant-section');

            if (mode === 'spoke') {
                // Spoke mode: lightweight, no admin required
                if (deployStep2) deployStep2.style.display = 'none';
                if (deployStep3) deployStep3.style.display = 'none';
                if (tenantSection) tenantSection.style.display = 'none';
                showToast('🔄 Spoke mode selected – lightweight agent installation (no admin required)', 'info');
            } else if (mode === 'hub') {
                // Hub/Sub-Hub mode: full stack
                if (deployStep2) deployStep2.style.display = 'block';
                if (tenantSection) tenantSection.style.display = 'block';
                showToast('🌐 Hub mode selected – full stack deployment (admin required)', 'info');
            } else if (mode === 'development') {
                // Development mode
                if (deployStep2) deployStep2.style.display = 'block';
                if (tenantSection) tenantSection.style.display = 'block';
                showToast('🛠️ Development mode selected – setup development environment', 'info');
            }
        }

        // ─── Tab Switching ───
        function switchTab(tabName) {
            state.currentView = tabName;
            document.querySelectorAll('.nav-item[data-tab]').forEach(el => {
                el.classList.toggle('active', el.dataset.tab === tabName);
            });
            document.querySelectorAll('.tab-content').forEach(el => {
                el.classList.toggle('active', el.id === `tab-${tabName}`);
            });
            // Render the view if not already rendered
            const container = document.getElementById(`tab-${tabName}`);
            if (container) {
                container.innerHTML = '';
                const renderFn = views[tabName] || views.dashboard;
                container.appendChild(renderFn());
            }
            // Refresh data for specific tabs
            const refreshMap = {
			    dashboard: refreshDashboard,
			    gpus: refreshGPUs,
			    models: refreshModels,
			    nodes: refreshNodesFromHealth,   // changed from discoverNodes
			    cluster: refreshCluster,         // NEW
			    routing: refreshRouting,         // NEW
			    tokens: refreshTokens,           // NEW
			    vpn: refreshVPN,
			    queue: refreshQueue,
			    monitor: refreshMonitor,
			    logs: refreshLogs,
			    backup: refreshBackups,
			    marketplace: refreshMarketplace,
			    deploy: detectHardware,
			    containers: refreshContainers,
			    settings: loadSettings,
			    'system-check': runSystemCheck,
			    'install-log': refreshInstallLog,
			    credentials: refreshCredentials,
			    modules: renderModules,
			    emergency: loadEmergencyUsers,
            };
            if (refreshMap[tabName]) refreshMap[tabName]();
        }

        // ─── Views ───
        const views = {};

        // ─── Dashboard ───
        views.dashboard = function() {
            const container = document.createElement('div');
            const stats = [
			    { label: 'Active Track', value: state.activeTrack || '—', icon: '🎯', colored: true },
			    { label: 'GPUs Available', value: state.gpuNodes.filter(n => n.status === 'available').length, icon: '🎮' },
			    { label: 'Models Installed', value: state.models.length + (state.nodeModelCount || 0), icon: '🧠', id: 'dashboard-model-count' },
			    { label: 'Network Nodes', value: state.nodes.length, icon: '🖥️', id: 'dashboard-node-count' },
			    { label: 'Active Jobs', value: state.jobs.filter(j => j.status === 'running').length, icon: '⚡' },
            ];
            // ─── WSL Status Banner (Windows only) ───
            if (state.platform && state.platform.os === 'win32') {
                const banner = document.createElement('div');
                banner.id = 'wsl-banner';
                banner.className = 'wsl-banner';
                banner.innerHTML = `
                    <div class="wsl-status">
                        <span class="dot ${state.wslStatus.installed && state.wslStatus.distro ? 'green' : state.wslStatus.installed ? 'yellow' : 'red'}"></span>
                        <span class="status-text">${state.wslStatus.installed && state.wslStatus.distro ? '✅ WSL2 with Ubuntu 24.04 is ready' : state.wslStatus.installed ? '⚠️ WSL2 installed, but Ubuntu 24.04 is missing' : '❌ WSL2 is not installed'}</span>
                    </div>
                    <div class="wsl-actions">
                        ${state.wslStatus.installed && state.wslStatus.distro ? `<button class="btn btn-sm btn-primary" data-action="openWSLTerminal">Open WSL</button>` :
                        state.wslStatus.installed && !state.wslStatus.distro ? `<button class="btn btn-sm btn-primary" data-action="installUbuntu">Install Ubuntu</button>` :
                        `<button class="btn btn-sm btn-primary" data-action="installWSL">Install WSL2</button>`}
                    </div>
                `;
                container.appendChild(banner);
            }

            // ─── NETTRADES Node status (all platforms) ───
            //
            // History: this panel used to show the Windows-only "NETTRADES
            // Networking Service", which kept WSL2 port-forwarding rules
            // alive (WSL2 NAT mode, no mirrored networking on Windows 10) and
            // was queried over a named pipe. Issue #70 removed WSL from the
            // Node: the same Go binary is now the native Node daemon on
            // Windows, macOS and Linux, and the panel shows the daemon.
            //
            // Everything dynamic is written with textContent (never
            // innerHTML) because error text can come from the daemon.
            {
                const nodePanel = document.createElement('div');
                nodePanel.className = 'card';
                nodePanel.style.marginBottom = '20px';
                nodePanel.innerHTML = `
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
                        <div>
                            <h4>⚙️ NETTRADES Node</h4>
                            <p id="node-status" style="font-size:13px;color:#8a9bb5;">Checking...</p>
                        </div>
                        <button class="btn btn-secondary" id="node-install-service" style="display:none;">Run at startup</button>
                    </div>
                    <div id="node-detail" style="font-size:12px;color:#6a7f9a;"></div>
                    <div id="node-mode" style="font-size:12px;color:#c8d3e0;margin-top:6px;"></div>
                    <div id="node-warning" style="font-size:12px;color:#ffbd2e;margin-top:6px;"></div>
                `;
                container.appendChild(nodePanel);

                const setText = (id, text, color) => {
                    const el = document.getElementById(id);
                    if (!el) return;
                    el.textContent = text || '';
                    if (color) el.style.color = color;
                };
                const refreshNode = () => window.api.nodeStatus().then((s) => {
                    const btn = document.getElementById('node-install-service');
                    if (s.success && s.data) {
                        const eng = s.data.engine || {};
                        setText('node-status', `✅ Running (${versionLabel(s.data.version)})` + (s.data.model ? ` — model ${s.data.model}` : ' — no model loaded'), '#28c840');
                        setText('node-detail', s.service ? 'Runs as a background service.' :
                            (s.spawnedByLauncher ? 'Started by the Launcher; stops when the Launcher closes.' : 'Running.') +
                            (eng.state === 'failed' ? ` The inference engine stopped after repeated crashes (${eng.last_exit || ''}).` : ''));
                        if (btn) {
                            // Same idempotent install: copies the new bundle and restarts the service.
                            btn.textContent = s.updateAvailable ? 'Update service' : 'Run at startup';
                            btn.style.display = (s.service && !s.updateAvailable) ? 'none' : '';
                        }
                    } else {
                        setText('node-status', '⚠️ The Node is not running.', '#ffbd2e');
                        setText('node-detail', s.error || 'Unknown error.');
                        if (btn) btn.style.display = '';
                    }
                    // The operational mode in force (#185): the Coordinator's for an
                    // enrolled NODE, otherwise 100% Sovereign AI (mode-view.js).
                    const mv = ModeView.modeView(s);
                    setText('node-mode', `Operational mode: ${mv.label}. ${mv.detail}`);
                    // The daemon checks at startup that the inference engine can run
                    // on this OS; show its explanation instead of a silent crash loop.
                    const ec = s.data && s.data.engine_check;
                    const engineProblem = ec && ec.done && !ec.ok ? ec.error : '';
                    setText('node-warning', [engineProblem, s.tokenWarning].filter(Boolean).join(' '));
                }).catch((e) => {
                    setText('node-status', '⚠️ Could not reach the NETTRADES Node.', '#ffbd2e');
                    setText('node-detail', String(e && e.message || e));
                });
                refreshNode();

                const btn = document.getElementById('node-install-service');
                if (btn) btn.addEventListener('click', async () => {
                    btn.disabled = true;
                    setText('node-detail', state.platform && state.platform.os === 'win32'
                        ? 'Installing… Windows will ask for administrator permission.' : 'Installing…');
                    const r = await window.api.nodeInstallService();
                    btn.disabled = false;
                    if (!r.success) {
                        setText('node-warning', 'Could not install the service: ' + (r.error || 'unknown error'));
                    }
                    refreshNode();
                });
            }

            // Mode Selector
            const modeSelector = document.createElement('div');
            modeSelector.className = 'mode-selector';
            modeSelector.innerHTML = `
                <button class="mode-btn ${state.mode === 'hub' ? 'active' : ''}" data-mode="hub">
                    <span class="mode-icon">🌐</span> Hub
                </button>
                <button class="mode-btn ${state.mode === 'spoke' ? 'active' : ''}" data-mode="spoke">
                    <span class="mode-icon">🔄</span> Spoke
                </button>
                <button class="mode-btn ${state.mode === 'development' ? 'active' : ''}" data-mode="development">
                    <span class="mode-icon">🛠️</span> Development
                </button>
            `;
            container.appendChild(modeSelector);

            // Stats — uses the array declared at the top of this function.
            // The previous version redeclared `const stats` here, which is a
            // SyntaxError (duplicate const in the same scope) and made the entire
            // renderer fail to parse. The array at the top already contains the
            // Active Track card; we simply reuse it.
            const statsGrid = document.createElement('div');
            statsGrid.className = 'dashboard-grid';
            stats.forEach(s => {
                const card = document.createElement('div');
                card.className = 'stat-card';
                card.innerHTML = `
                    <span class="stat-icon">${s.icon}</span>
                    <div class="stat-label">${s.label}</div>
                    <div class="stat-value"${s.id ? ` id="${escapeHtml(s.id)}"` : ''}>${escapeHtml(s.value)}</div>
                    <div class="stat-sub">${s.value === 0 ? 'No activity' : 'Active'}</div>
                `;
                statsGrid.appendChild(card);
            });
            container.appendChild(statsGrid);

            // Quick actions
            const actions = document.createElement('div');
            actions.className = 'header-actions';
            actions.innerHTML = `
                <h2>Your Sovereign AI Control Centre</h2>
                <div class="actions">
                    <button class="btn btn-primary" data-action="switchTab" data-arg="models">Download Model</button>
                    <button class="btn btn-secondary" data-action="switchTab" data-arg="chat">Chat Now</button>
                </div>
            `;
            container.appendChild(actions);

            // Quick setup card
            if (!state.isPlatformSetup) {
                const setupCard = document.createElement('div');
                setupCard.className = 'card';
                setupCard.style.marginBottom = '20px';
                setupCard.innerHTML = `
                    <h3 style="margin-bottom:8px;">🚀 Set Up Your Development Environment</h3>
                    <p style="color:#8a9bb5;margin-bottom:12px;">One click installs everything you need — Docker, WSL, Python, Odoo, AI models, and more.</p>
                    <button class="btn btn-primary" data-action="runQuickSetup" id="quick-setup-btn">
                        ${state.setupRunning ? 'Setting up...' : 'Set Up Development Environment'}
                    </button>
                    <span style="margin-left:12px;font-size:12px;color:#6a7f9a;">Safe to run again — it will only install what's missing</span>
                `;
                container.appendChild(setupCard);
            }

            // Recent activity
            // ─── Active inference track + recent activity ───
			const activity = document.createElement('div');
			activity.className = 'card';
			activity.innerHTML = `
			    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
			        <h4>📋 Recent Activity</h4>
			        <span class="track-indicator track-none" id="dashboard-track-indicator">
			            <span class="dot"></span>
			            <span id="dashboard-track-label">checking…</span>
			        </span>
			    </div>
			    <p style="color:#6a7f9a;font-size:13px;">${state.jobs.length > 0 ? state.jobs.slice(0, 5).map(j => `${escapeHtml(j.type)}: ${escapeHtml(j.status)}`).join('<br>') : 'No recent activity'}</p>
			`;
			container.appendChild(activity);

			// Populate the track indicator asynchronously. Called once when the
			// dashboard renders, and refreshed every 5s by the dashboard's own
			// polling loop (see refreshActiveTrack below).
            refreshActiveTrack();

            // ─── Platform status panel ───
			// Shows the four things the operator wants to see at a glance:
			//   1. Sub Hub GPUs (V100) — count and total VRAM
			//   2. Spoke GPUs — count and total VRAM across all registered nodes
			//   3. Active inference track
			//   4. Last 5 failover events (if any)
			const demoPanel = document.createElement('div');
			demoPanel.className = 'card';
			demoPanel.id = 'demo-status-panel';
			demoPanel.style.marginTop = '16px';
			demoPanel.innerHTML = '<p style="color:#6a7f9a;">Loading platform status…</p>';
			container.appendChild(demoPanel);
			setTimeout(refreshDemoStatus, 100);

			// (Interval moved to top-level DOMContentLoaded — see "UI polling")

            // Bind mode selector events
            container.querySelectorAll('.mode-btn').forEach(btn => {
                btn.addEventListener('click', () => {
                    container.querySelectorAll('.mode-btn').forEach(b => b.classList.remove('active'));
                    btn.classList.add('active');
                    state.mode = btn.dataset.mode;

                    // Show/hide the spoke panel based on the selected mode.
                    const spokePanel = document.getElementById('spoke-config-panel');
                    if (spokePanel) {
                        spokePanel.style.display = (state.mode === 'spoke') ? 'block' : 'none';
                    }

                    updateModeUI(state.mode);
                });
            });

            return container;
        };

        // ─── Chat ───
        // The chat model list: the models on this computer's Node (A1), then
        // the Coordinator's agent. Default: the model the Node has loaded,
        // else the first local model, else the Coordinator. Options are built
        // with textContent (model names come from the file system).
        async function fillChatModels(select) {
            // Draw the last known list at once (the view is redrawn after
            // every message), then refresh it from the Node.
            if (state.chatModelList) drawChatModels(select, state.chatModelList);
            let r;
            try { r = await window.api.nodeModelAdmission(); } catch (e) { r = { success: false, models: [] }; }
            state.chatModelList = r;
            if (select.isConnected) drawChatModels(select, r);
        }

        function drawChatModels(select, r) {
            const local = (r && r.success && Array.isArray(r.models)) ? r.models : [];
            select.textContent = '';
            for (const m of local) {
                const o = document.createElement('option');
                o.value = `node:${m.id}`;
                o.textContent = `💻 ${m.id}${r.loaded === m.id ? ' (loaded)' : ''}${m.badge === 'red' ? ' (too large)' : ''}`;
                select.appendChild(o);
            }
            const coord = document.createElement('option');
            coord.value = 'coordinator';
            coord.textContent = '🤖 Coordinator agent';
            select.appendChild(coord);
            const values = [...select.options].map((o) => o.value);
            if (!values.includes(state.selectedModel)) {
                state.selectedModel = (r && r.loaded && values.includes(`node:${r.loaded}`))
                    ? `node:${r.loaded}`
                    : (local.length ? `node:${local[0].id}` : 'coordinator');
            }
            select.value = state.selectedModel;
        }

        views.chat = function() {
            const container = document.createElement('div');
            container.className = 'chat-container';

            const controls = document.createElement('div');
            controls.className = 'chat-controls';
            controls.innerHTML = `
                <label>Model:</label>
                <select id="chat-model">
                    <option value="">Loading models…</option>
                </select>
                <label>Temperature:</label>
                <input type="range" min="0" max="1" step="0.1" value="0.7" id="chat-temp">
                <span id="chat-temp-label">0.7</span>
                <button class="btn btn-secondary" data-action="clearChat">Clear</button>
            `;
            container.appendChild(controls);
            // Fill the model list now (from the last known list, then the Node).
            fillChatModels(controls.querySelector('#chat-model'));

            const messages = document.createElement('div');
            messages.className = 'chat-messages';
            messages.id = 'chat-messages';
            messages.style.overflowY = 'auto'; // Ensure scrollbar works

            if (state.messages.length === 0) {
                messages.innerHTML = `
                    <div class="welcome-message">
                        <p>👋 Hello! I'm the NETTRADES Sovereign AI Assistant. How can I help you today?</p>
                        <ul>
                            <li>Ask me anything about your data or your business.</li>
                            <li>Mark my answers as "Good" to help train me!</li>
                        </ul>
                    </div>
                `;
            } else {
                state.messages.forEach(msg => {
                    const div = document.createElement('div');
                    div.className = `message message-${msg.role}`;
                    if (msg.isError) div.style.borderColor = '#ff5f57';
                    const meta = msg.meta
                        ? `<div style="font-size:10px;color:#6a7f9a;margin-top:4px;">
                             track: <span style="color:#4a8aff;">${escapeHtml(msg.meta.track)}</span>
                             · intent: <span style="color:#8a9bb5;">${escapeHtml(msg.meta.intent)}</span>
                           </div>`
                        : '';
                    div.innerHTML = `<div class="message-text"></div>
                                     ${msg.note ? `<div class="message-note">${escapeHtml(msg.note)}</div>` : ''}
                                     <div class="time">${escapeHtml(msg.time || 'Just now')}</div>
                                     ${meta}`;
                    // A model's answer is shown with its formatting. The
                    // person's own words and error messages are shown exactly
                    // as they are.
                    const text = div.querySelector('.message-text');
                    if (msg.role === 'assistant' && !msg.isError) showAnswer(text, msg.content);
                    else text.textContent = msg.content;
                    // The answer being written (#347): showStreamText goes on
                    // here. Once it is finished, it can be copied.
                    if (msg.streaming) text.id = 'chat-stream-text';
                    else if (msg.role === 'assistant' && !msg.isError && msg.content) {
                        const copy = document.createElement('button');
                        copy.type = 'button';
                        copy.className = 'message-copy';
                        copy.textContent = 'Copy';
                        copy.title = 'Copy the whole answer';
                        copy.addEventListener('click', () => copyAnswer(msg.content, copy));
                        div.querySelector('.time').append(copy);
                    }
                    // A reasoning model's thinking, apart from the answer
                    // (#347): open while it thinks, folded once it answers.
                    // Built with DOM calls, and its text set as text.
                    if (msg.reasoning) {
                        const details = document.createElement('details');
                        details.className = 'message-thinking';
                        details.open = !!(msg.streaming && !msg.content);
                        const summary = document.createElement('summary');
                        summary.textContent = 'Thinking';
                        const thought = document.createElement('div');
                        thought.className = 'message-thinking-text';
                        thought.textContent = msg.reasoning;
                        if (msg.streaming) thought.id = 'chat-stream-thinking';
                        details.append(summary, thought);
                        div.prepend(details);
                    }
                    messages.appendChild(div);
                });
            }
            container.appendChild(messages);

            const inputArea = document.createElement('div');
            inputArea.className = 'chat-input-container';
            inputArea.innerHTML = `
                <input type="text" id="chat-input" placeholder="Type your message..." ${state.isLoading ? 'disabled' : ''}>
                ${state.chatStreamId
                    ? '<button data-action="stopMessage" id="chat-stop">Stop</button>'
                    : `<button data-action="sendMessage" ${state.isLoading ? 'disabled' : ''}>Send</button>`}
            `;
            container.appendChild(inputArea);

            setTimeout(() => {
                const input = document.getElementById('chat-input');
                if (input) {
                    input.addEventListener('keydown', (e) => {
                        if (e.key === 'Enter') sendMessage();
                    });
                }
                const modelSelect = document.getElementById('chat-model');
                if (modelSelect) {
                    modelSelect.addEventListener('change', (e) => {
                        state.selectedModel = e.target.value;
                    });
                }
                const tempInput = document.getElementById('chat-temp');
                if (tempInput) {
                    tempInput.addEventListener('input', (e) => {
                        state.temperature = parseFloat(e.target.value);
                        const label = document.getElementById('chat-temp-label');
                        if (label) label.textContent = state.temperature.toFixed(1);
                    });
                }

                // Force scroll to bottom when the view renders
                const msgContainer = document.getElementById('chat-messages');
                if (msgContainer) {
                    msgContainer.scrollTop = msgContainer.scrollHeight;
                }
            }, 50);

            return container;
        };

        // ─── Models ───
        views.models = function() {
		    const container = document.createElement('div');

		    const header = document.createElement('div');
		    header.className = 'header-actions';
		    header.innerHTML = `
		        <h2>📦 Model Library</h2>
		        <div class="actions">
		            <button class="btn btn-primary" id="btn-upload-model">📤 Upload Model</button>
		            <button class="btn btn-secondary" data-action="refreshModels">🔄 Refresh</button>
		        </div>
		    `;
		    container.appendChild(header);

		    // Models on this computer's Node, with a VRAM badge each (issue #28).
		    container.appendChild(renderNodeModelsSection());

		    // Application keys for this computer's local API (#178).
		    container.appendChild(renderNodeKeysSection());

		    // The operational mode and the API formats this NODE serves (#184).
		    container.appendChild(renderNodePolicySection());

		    // Models in the Coordinator's Docker stack folder (dynamo-data/models).
		    // Shown only when that folder has models: on a standalone Node the
		    // models are the ones "On this computer" above (A3).
		    const list = document.createElement('div');
		    list.className = 'model-list';
		    list.id = 'model-list';
		    if (state.models.length > 0) {
		        const dockerTitle = document.createElement('h3');
		        dockerTitle.style.margin = '20px 0 12px';
		        dockerTitle.textContent = '🐳 In the Docker stack (dynamo-data/models)';
		        dockerTitle.style.gridColumn = '1 / -1';
		        list.appendChild(dockerTitle);
		        list.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;';
		    }
		    if (state.models.length === 0) {
		        // nothing: see "On this computer" above
		    } else {
		        state.models.forEach(model => {
		            // Files in the Docker folder are downloaded: listModels() sets
		            // no status, so the label and the button share this default.
		            const status = model.status || 'downloaded';
		            const item = document.createElement('div');
		            item.className = 'card model-item';
		            item.style.cssText = 'padding:16px;display:flex;flex-direction:column;gap:12px;justify-content:space-between;';
		            item.innerHTML = `
		                <div class="model-info">
		                    <h4>${escapeHtml(model.name)}</h4>
		                    <div class="meta">
		                        <span class="tag">${escapeHtml(model.type || 'gguf')}</span>
		                        <span>${model.size ? (model.size / 1024 / 1024 / 1024).toFixed(2) + ' GB' : 'Unknown'}</span>
		                        <span>${escapeHtml(status)}</span>
		                    </div>
		                </div>
		                <div>
		                    ${status === 'downloaded'
		                        ? '<button class="btn btn-secondary btn-block" disabled>✅ Downloaded</button>'
		                        : status === 'downloading'
		                            ? '<button class="btn btn-secondary" disabled>⏳ Downloading...</button>'
		                            : `<button class="btn btn-primary" data-action="downloadModel" data-arg="${escapeHtml(model.name)}, ${jsArg(model.type || 'gguf')}">⬇️ Download</button>`
		                    }
		                </div>
		            `;
		            list.appendChild(item);
		        });
		    }
		    container.appendChild(list);

		    // Search Hugging Face (#308).
		    container.appendChild(renderModelSearch());

		    // Available models: the catalogue in model-catalog.js. "Download to this
		    // computer" goes through the Node daemon (verified download, issue #28
		    // badges); "Docker stack" runs scripts/download-model.sh as before.
		    const available = document.createElement('div');
		    const availTitle = document.createElement('h3');
		    availTitle.style.margin = '20px 0 12px';
		    availTitle.textContent = '📥 Available for download';
		    const availBody = document.createElement('div');
		    availBody.id = 'node-catalog-body';
		    availBody.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;';
		    availBody.textContent = 'Loading catalogue…';
		    // Where the organisation lets this NODE get models (#310), filled
		    // in by refreshCatalog; hidden when downloads are allowed.
		    const sourceNote = document.createElement('p');
		    sourceNote.id = 'node-catalog-source-note';
		    sourceNote.setAttribute('role', 'status');
		    sourceNote.style.cssText = 'display:none;font-size:13px;color:#e0b050;margin:0 0 12px;';
		    available.append(availTitle, sourceNote, availBody);
		    container.appendChild(available);
		    setTimeout(() => refreshCatalog(), 0);

		    // Whether this computer can be sold, and why not (#218). Last in
		    // the view: it is greyed out unless the NODE daemon says yes.
		    container.appendChild(renderNodeSellingSection());

		    // Bind Upload button AFTER appending (so the button exists in the DOM)
		    setTimeout(() => {
		        document.getElementById('btn-upload-model')?.addEventListener('click', async () => {
		            const btn = document.getElementById('btn-upload-model');
		            if (btn) { btn.disabled = true; btn.textContent = '⏳ Uploading…'; }
		            try {
		                const result = await window.api.uploadModel();
		                if (result.canceled) {
		                    showToast('Upload cancelled', 'info');
		                } else if (result.success) {
		                    showToast(`✅ Uploaded to ${result.path}`, 'success', 6000);
		                    await refreshModels();
		                } else {
		                    showToast(`❌ Upload failed: ${result.error}`, 'error', 8000);
		                }
		            } catch (e) {
		                showToast(`❌ Upload failed: ${e.message}`, 'error');
		            } finally {
		                if (btn) { btn.disabled = false; btn.textContent = '📤 Upload Model'; }
		            }
		        });
		    }, 0);

		    return container;
        };

        // ─── Node models + VRAM admission (issue #28) ───
        // Lists GET /v1/models from this computer's Node daemon with a
        // green / amber / red badge from the main process's admission check
        // (vram-admission.js). "Start" loads the model through the same check,
        // so a red model is refused unless Settings › "Allow models that may
        // not fit" is on. Model names are inserted with textContent only.
        const NODE_BADGES = {
            green:   { text: 'Fits',            bg: 'rgba(34,197,94,0.18)',  fg: '#22c55e' },
            amber:   { text: 'Reduced context', bg: 'rgba(245,158,11,0.18)', fg: '#f59e0b' },
            red:     { text: 'Too large',       bg: 'rgba(239,68,68,0.18)',  fg: '#ef4444' },
            unknown: { text: 'Not checked',     bg: 'rgba(148,163,184,0.18)', fg: '#94a3b8' },
        };

        function renderNodeModelsSection() {
            const section = document.createElement('div');
            section.id = 'node-models-section';
            section.style.marginBottom = '20px';
            const h = document.createElement('h3');
            h.style.margin = '0 0 12px';
            h.textContent = '🖥️ On this computer';
            section.appendChild(h);
            const body = document.createElement('div');
            body.id = 'node-models-body';
            body.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;';
            body.textContent = 'Checking models and GPU memory…';
            section.appendChild(body);
            setTimeout(() => refreshNodeModels(), 0);
            return section;
        }

        async function refreshNodeModels() {
            const body = document.getElementById('node-models-body');
            if (!body || !window.api.nodeModelAdmission) return;
            let r;
            try { r = await window.api.nodeModelAdmission(); } catch (e) { r = { success: false, error: e.message, models: [] }; }
            body.textContent = '';
            if (!r.success) {
                body.textContent = `Node models unavailable: ${r.error || 'unknown error'}`;
                return;
            }
            if (r.gpuError) {
                const warn = document.createElement('p');
                warn.style.cssText = 'font-size:12px;color:#f59e0b;margin:0;grid-column:1 / -1;';
                warn.textContent = `GPU memory could not be read (${r.gpuError}). Models can still be started; they are not checked.`;
                body.appendChild(warn);
            }
            if (!r.models.length) {
                body.textContent = 'No models downloaded to this computer yet.';
                return;
            }
            for (const m of r.models) {
                const badge = NODE_BADGES[m.badge] || NODE_BADGES.unknown;
                const item = document.createElement('div');
                item.className = 'card model-item';
                item.style.cssText = 'padding:16px;display:flex;flex-direction:column;gap:12px;justify-content:space-between;';
                const info = document.createElement('div');
                info.className = 'model-info';
                const name = document.createElement('h4');
                name.style.cssText = 'font-size:14px;margin:0 0 6px;word-break:break-all;';
                name.textContent = m.id;
                const meta = document.createElement('div');
                meta.className = 'meta';
                meta.style.cssText = 'display:flex;gap:8px;align-items:center;font-size:12px;color:#8a9bb5;';
                const size = document.createElement('span');
                size.textContent = m.size_bytes > 0 ? (m.size_bytes / 1024 / 1024 / 1024).toFixed(2) + ' GB' : 'size unknown';
                const pill = document.createElement('span');
                pill.className = 'tag node-vram-badge';
                pill.dataset.badge = m.badge;
                pill.style.cssText = `background:${badge.bg};color:${badge.fg};padding:2px 8px;border-radius:10px;font-weight:600;`;
                pill.textContent = badge.text;
                meta.append(size, pill);
                if (r.loaded === m.id) {
                    const loaded = document.createElement('span');
                    loaded.textContent = 'loaded';
                    meta.appendChild(loaded);
                }
                const msg = document.createElement('div');
                msg.style.cssText = 'font-size:12px;color:#b0b0c0;margin-top:8px;line-height:1.4;';
                msg.textContent = m.message;
                info.append(name, meta, msg);
                const btn = document.createElement('button');
                if (r.loaded === m.id) {
                    // The loaded model: stop it to free its memory (A4).
                    btn.className = 'btn btn-secondary btn-block';
                    btn.textContent = '⏹ Stop';
                    btn.title = 'Unload this model and free its memory. The next chat loads a model again.';
                    btn.addEventListener('click', () => stopNodeModel(m.id, btn));
                } else {
                    const blocked = m.decision === 'refuse';
                    btn.className = blocked ? 'btn btn-secondary btn-block' : 'btn btn-primary btn-block';
                    btn.textContent = blocked ? '⛔ Too large' : '▶️ Start';
                    btn.title = blocked ? 'Enable Settings › "Allow models that may not fit" to start it anyway' : '';
                    btn.addEventListener('click', () => startNodeModel(m.id, btn));
                }
                item.append(info, btn);
                body.appendChild(item);
            }
        }

        // ─── Model catalogue (download to this computer / Docker stack) ───
        // Running Node downloads survive re-rendering the tab: id -> job id.
        const nodeDownloads = {};

        // ─── Download sites (#313, download-sites.js) ───
        // The person's preferred site and automatic retry, read once from
        // main.js and refreshed when Settings change them. Until read, the
        // defaults: Hugging Face first, no automatic retry.
        let downloadPrefsCache = null;
        async function downloadPrefs() {
            if (downloadPrefsCache) return downloadPrefsCache;
            let r = null;
            try { r = window.api.downloadSitesGet ? await window.api.downloadSitesGet() : null; } catch (_) { r = null; }
            downloadPrefsCache = DownloadSites.normalisePrefs(r && r.success ? r : null);
            return downloadPrefsCache;
        }
        const siteLabel = (id) => DownloadSites.siteLabel(id);
        // Catalogue downloads, by entry id. nodeDownloadTried: the sites tried
        // by the running attempt, so a failure knows what is left.
        // catalogueFailures: the last failed attempt, shown on the card until
        // the next download of that model starts.
        const nodeDownloadTried = {};
        const catalogueFailures = {};

        // A catalogue download failed (it didn't start, or ended in "failed").
        // DownloadSites.afterFailure decides: start the next site now (only
        // with the automatic retry on, once), or remember the failure so the
        // card offers the next site, or nothing is left to try.
        async function catalogueFailed(e, tried, error) {
            const plan = DownloadSites.afterFailure({ sources: e.sources, tried, prefs: await downloadPrefs() });
            if (plan.action === 'auto') {
                showToast(`Trying ${siteLabel(plan.source.id)}: the same file, with the same SHA-256`, 'info', 8000);
                const next = [...tried, plan.source.id];
                let r;
                try { r = await window.api.nodeCatalogDownload(e.id, plan.source.id); } catch (err) { r = { success: false, error: err.message }; }
                if (r && r.success) {
                    nodeDownloads[e.id] = r.data.id;
                    nodeDownloadTried[e.id] = next;
                    return;
                }
                return catalogueFailed(e, next, (r && r.error) || 'unknown error');
            }
            delete nodeDownloadTried[e.id];
            catalogueFailures[e.id] = { tried, site: tried[tried.length - 1], error, next: plan.source };
        }

        function gbText(bytes) { return (bytes / 1024 / 1024 / 1024).toFixed(2) + ' GB'; }

        // ─── Model search on Hugging Face (#308, part of #296) ───
        // The page sends search words, a repository name and a file name;
        // the main process makes the requests, and downloads only a file it
        // listed itself, with its SHA-256 pinned. Everything from Hugging
        // Face is inserted with textContent.
        function renderModelSearch() {
            const section = document.createElement('div');
            section.className = 'card';
            section.id = 'model-search-section';
            section.style.cssText = 'margin:20px 0;padding:16px;';
            const h = document.createElement('h3');
            h.style.margin = '0 0 6px';
            h.textContent = '🔎 Search Hugging Face';
            const note = document.createElement('div');
            note.className = 'helper-text';
            note.textContent = 'Find GGUF models. Your search words are sent to Hugging Face; nothing else is. Every download is checked against the checksum Hugging Face publishes.';
            const row = document.createElement('div');
            row.style.cssText = 'display:flex;gap:8px;margin:10px 0;';
            const input = document.createElement('input');
            input.type = 'search';
            input.maxLength = 100;
            input.placeholder = 'For example: qwen3, llama, mistral';
            input.setAttribute('aria-label', 'Search Hugging Face for models');
            input.style.cssText = 'flex:1;padding:8px 12px;background:#1a2636;border:1px solid #1e2a3a;border-radius:6px;color:#e0e6ed;';
            const go = document.createElement('button');
            go.className = 'btn btn-primary';
            go.type = 'button';
            go.textContent = 'Search';
            const results = document.createElement('div');
            results.id = 'model-search-results';
            results.style.cssText = 'display:flex;flex-direction:column;gap:10px;';
            const run = () => runModelSearch(input.value, results, go);
            go.addEventListener('click', run);
            input.addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
            row.append(input, go);
            section.append(h, note, row, results);
            return section;
        }

        async function runModelSearch(words, results, go) {
            if (!words || !words.trim()) return;
            go.disabled = true;
            results.textContent = 'Searching…';
            let r;
            try { r = await window.api.hfSearch(words); } catch (e) { r = { success: false, error: e.message }; }
            go.disabled = false;
            results.textContent = '';
            if (!r || !r.success) { results.textContent = (r && r.error) || 'Search failed.'; return; }
            if (!r.results.length) { results.textContent = 'No GGUF models found.'; return; }
            for (const m of r.results) results.appendChild(modelSearchCard(m));
        }

        function modelSearchCard(m) {
            const card = document.createElement('div');
            card.className = 'card model-search-item';
            card.style.cssText = 'padding:12px 14px;';
            const title = document.createElement('div');
            title.style.cssText = 'display:flex;gap:10px;align-items:center;flex-wrap:wrap;';
            const name = document.createElement('strong');
            name.textContent = m.id;
            const stats = document.createElement('span');
            stats.style.cssText = 'font-size:12px;color:#8a9bb5;';
            stats.textContent = `⬇ ${Number(m.downloads).toLocaleString()} · ♥ ${Number(m.likes).toLocaleString()} · ${m.licence ? `licence ${m.licence}` : 'licence not stated: check before use'}`;
            const show = document.createElement('button');
            show.className = 'btn btn-secondary';
            show.type = 'button';
            show.textContent = 'Show files';
            const files = document.createElement('div');
            files.style.cssText = 'display:flex;flex-direction:column;gap:6px;margin-top:8px;';
            show.addEventListener('click', () => showModelFiles(m.id, files, show));
            title.append(name, stats, show);
            card.append(title, files);
            return card;
        }

        async function showModelFiles(repo, box, btn) {
            btn.disabled = true;
            box.textContent = 'Reading the file list…';
            let r;
            try { r = await window.api.hfFiles(repo); } catch (e) { r = { success: false, error: e.message }; }
            btn.disabled = false;
            box.textContent = '';
            if (!r || !r.success) { box.textContent = (r && r.error) || 'Could not read the file list.'; return; }
            if (!r.files.length) { box.textContent = 'No single-file GGUF models here (split and vision-projector files are not offered yet).'; return; }
            for (const f of r.files) {
                const line = document.createElement('div');
                line.style.cssText = 'display:flex;gap:10px;align-items:center;flex-wrap:wrap;font-size:13px;';
                const fname = document.createElement('span');
                fname.textContent = f.filename;
                const size = document.createElement('span');
                size.style.color = '#8a9bb5';
                size.textContent = `${f.quant || ''} ${gbText(f.size_bytes)}`.trim();
                const badge = NODE_BADGES[f.badge] || NODE_BADGES.unknown;
                const pill = document.createElement('span');
                pill.className = 'tag node-vram-badge';
                pill.dataset.badge = f.badge || 'unknown';
                pill.style.cssText = `background:${badge.bg};color:${badge.fg};padding:2px 8px;border-radius:10px;font-weight:600;`;
                pill.textContent = badge.text;
                if (f.message) pill.title = f.message;
                const pinned = document.createElement('span');
                pinned.textContent = '🔒 checksum pinned';
                const dl = document.createElement('button');
                dl.className = 'btn btn-primary';
                dl.type = 'button';
                dl.textContent = f.downloaded ? '✅ On this computer' : 'Download';
                dl.disabled = !!f.downloaded;
                // The other site, offered after a failure (#313); ModelScope is
                // asked only when the person downloads from it.
                const retry = document.createElement('button');
                retry.className = 'btn btn-secondary model-search-retry';
                retry.type = 'button';
                retry.hidden = true;
                let retryNext = null;
                retry.addEventListener('click', () => { if (retryNext) retryNext(); });
                const searchSites = () => Object.values(DownloadSites.SITES);
                const startFrom = async (siteId, tried) => {
                    retry.hidden = true;
                    dl.disabled = true;
                    dl.textContent = '⏳ Starting…';
                    const triedNow = [...tried, siteId];
                    let d;
                    try { d = await window.api.hfDownload(repo, f.filename, siteId); } catch (e) { d = { success: false, error: e.message }; }
                    let end = 'failed';
                    if (d && d.success) {
                        nodeDownloads[f.filename] = d.data.id;
                        end = await pollNodeDownload({ id: f.filename, name: f.filename }, dl, d.data.id);
                    } else {
                        showToast(`❌ Download from ${siteLabel(siteId)} failed: ${(d && d.error) || 'unknown error'}`, 'error', 10000);
                    }
                    dl.textContent = end === 'done' ? '✅ On this computer' : 'Download';
                    dl.disabled = end === 'done';
                    if (end !== 'failed' || (d && d.off)) return;
                    const plan = DownloadSites.afterFailure({ sources: searchSites(), tried: triedNow, prefs: await downloadPrefs() });
                    if (plan.action === 'auto') {
                        showToast(`Trying ${siteLabel(plan.source.id)}: the same file, with the same SHA-256`, 'info', 8000);
                        await startFrom(plan.source.id, triedNow);
                    } else if (plan.action === 'offer') {
                        retry.textContent = `Try ${siteLabel(plan.source.id)}`;
                        retry.title = 'The same file, with the same SHA-256';
                        retryNext = () => startFrom(plan.source.id, triedNow);
                        retry.hidden = false;
                    }
                };
                dl.addEventListener('click', async () => {
                    const prefs = await downloadPrefs();
                    await startFrom(prefs.preferred, []);
                });
                downloadPrefs().then((p) => { dl.title = `From ${siteLabel(p.preferred)}`; });
                line.append(fname, size, pill, pinned, dl, retry);
                box.appendChild(line);
            }
        }

        async function refreshCatalog() {
            const body = document.getElementById('node-catalog-body');
            if (!body || !window.api.nodeCatalog) return;
            await downloadPrefs();
            let r;
            try { r = await window.api.nodeCatalog(); } catch (e) { r = { success: false, error: e.message }; }
            body.textContent = '';
            if (!r.success) { body.textContent = `Catalogue unavailable: ${r.error || 'unknown error'}`; return; }
            // #310: the organisation's model source. Without a daemon answer
            // (modelSource undefined) the buttons stay: the download itself
            // is checked again in main.js and by the daemon.
            const nodeAllowed = r.modelSource === undefined || ModelSource.allows(r.modelSource, 'catalogue');
            const note = document.getElementById('node-catalog-source-note');
            if (note) {
                note.textContent = nodeAllowed ? '' : (r.modelSourceText || ModelSource.describe(r.modelSource));
                note.style.display = nodeAllowed ? 'none' : '';
            }
            for (const e of r.entries) body.appendChild(catalogCard({ ...e, nodeAllowed }, r.dockerAvailable));
            for (const e of r.dockerOnly || []) body.appendChild(catalogCard({ ...e, dockerOnly: true }, r.dockerAvailable));
        }

        // Who made a model and under which licence: "Google (United States), licence Apache-2.0".
        const modelBy = (e) => [e.maker, e.licence && `licence ${e.licence}`].filter(Boolean).join(', ');

        function catalogCard(e, dockerAvailable) {
            const card = document.createElement('div');
            card.className = 'card catalog-item';
            card.dataset.id = e.id;
            card.style.cssText = 'padding:16px;display:flex;flex-direction:column;gap:10px;justify-content:space-between;';
            const title = document.createElement('h4');
            title.style.cssText = 'font-size:14px;margin:0;';
            title.textContent = e.quant ? `${e.name} · ${e.quant}` : e.name;
            const meta = document.createElement('div');
            meta.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:12px;color:#8a9bb5;';
            const size = document.createElement('span');
            size.textContent = (e.approximate !== false ? '~' : '') + gbText(e.size_bytes || e.approx_size_bytes);
            meta.appendChild(size);
            if (!e.dockerOnly) {
                const badge = NODE_BADGES[e.badge] || NODE_BADGES.unknown;
                const pill = document.createElement('span');
                pill.className = 'tag node-vram-badge';
                pill.dataset.badge = e.badge || 'unknown';
                pill.style.cssText = `background:${badge.bg};color:${badge.fg};padding:2px 8px;border-radius:10px;font-weight:600;`;
                pill.textContent = badge.text;
                const ver = document.createElement('span');
                ver.className = 'catalog-verified';
                ver.textContent = e.verified ? '🔒 checksum pinned' : '⚠️ checksum not pinned';
                meta.append(pill, ver);
            } else {
                const fmt = document.createElement('span');
                fmt.textContent = 'Docker stack only (vLLM format)';
                meta.appendChild(fmt);
            }
            const msg = document.createElement('div');
            msg.className = 'catalog-message';
            msg.style.cssText = 'font-size:12px;color:#b0b0c0;line-height:1.4;';
            if (!e.dockerOnly) {
                const about = document.createElement('div');
                about.className = 'catalog-about';
                about.style.cssText = 'color:#e0e0e0;';
                about.textContent = e.about || '';
                const by = document.createElement('div');
                by.className = 'catalog-by';
                by.style.cssText = 'color:#8a9bb5;margin:2px 0 6px;';
                by.textContent = modelBy(e);
                const fit = document.createElement('div');
                fit.textContent = e.message || '';
                msg.append(about, by, fit);
            }
            const failure = !e.dockerOnly && !e.downloaded && !nodeDownloads[e.id] ? catalogueFailures[e.id] : null;
            if (failure) {
                const note = document.createElement('div');
                note.className = 'catalog-failure';
                note.style.cssText = 'color:#ff8a8a;margin-top:4px;';
                note.textContent = failure.next
                    ? `❌ The download from ${siteLabel(failure.site)} failed: ${failure.error}. The same file, with the same SHA-256, is on ${siteLabel(failure.next.id)}.`
                    : `❌ The download failed on every site. Last error: ${failure.error}`;
                msg.appendChild(note);
            }
            const actions = document.createElement('div');
            actions.style.cssText = 'display:flex;gap:8px;';
            if (!e.dockerOnly) {
                if (e.downloaded) {
                    const done = document.createElement('button');
                    done.className = 'btn btn-primary catalog-download';
                    done.style.flex = '1';
                    done.textContent = '✅ On this computer';
                    done.disabled = true;
                    actions.appendChild(done);
                } else if (e.nodeAllowed === false) {
                    // Set by the organisation (#310): no download button.
                    const off = document.createElement('span');
                    off.className = 'catalog-source-off';
                    off.style.cssText = 'font-size:12px;color:#8a9bb5;';
                    off.textContent = 'Set by your organisation';
                    actions.appendChild(off);
                } else if (nodeDownloads[e.id]) {
                    // A download started before this re-render: keep showing its progress.
                    const prog = document.createElement('button');
                    prog.className = 'btn btn-primary catalog-download';
                    prog.style.flex = '1';
                    actions.appendChild(prog);
                    pollNodeDownload(e, prog, nodeDownloads[e.id]);
                } else {
                    // One button per source; the user chooses where to download
                    // from. The preferred site comes first; after a failure, the
                    // site still to try comes first and says so (#313).
                    const group = [];
                    const prefs = downloadPrefsCache || DownloadSites.DEFAULTS;
                    const first = failure && failure.next ? failure.next.id : prefs.preferred;
                    for (const src of DownloadSites.orderSources(e.sources, first)) {
                        const btn = document.createElement('button');
                        btn.className = 'btn btn-primary catalog-download';
                        btn.dataset.source = src.id;
                        btn.style.flex = '1';
                        btn.textContent = failure && failure.next && failure.next.id === src.id ? `⬇️ Try ${siteLabel(src.id)}` : `⬇️ ${src.label}`;
                        btn.title = `Download to this computer from ${siteLabel(src.id)}`;
                        btn.addEventListener('click', () => downloadToNode(e, src, btn, group));
                        group.push(btn);
                        actions.appendChild(btn);
                    }
                }
            }
            if (e.docker && dockerAvailable) {
                const d = document.createElement('button');
                d.className = 'btn btn-secondary catalog-docker';
                d.textContent = '🐳 Docker stack';
                d.title = 'Download into the Docker stack models folder (scripts/download-model.sh)';
                d.addEventListener('click', async () => {
                    d.disabled = true; d.textContent = '⏳ Downloading…';
                    try { await window.downloadModel(e.docker.model, e.docker.format); }
                    finally { d.disabled = false; d.textContent = '🐳 Docker stack'; }
                });
                actions.appendChild(d);
            }
            card.append(title, meta, msg, actions);
            return card;
        }

        async function downloadToNode(e, src, btn, group) {
            const label = btn.textContent;
            group.forEach((b) => { b.disabled = true; });
            btn.textContent = '⏳ Starting…';
            // Continue the attempt after a failure, or start a new one.
            const prior = catalogueFailures[e.id];
            const tried = prior && !prior.tried.includes(src.id) ? [...prior.tried, src.id] : [src.id];
            delete catalogueFailures[e.id];
            let r;
            try { r = await window.api.nodeCatalogDownload(e.id, src.id); } catch (err) { r = { success: false, error: err.message }; }
            if (!r.success) {
                group.forEach((b) => { b.disabled = false; });
                btn.textContent = label;
                if (r.cancelled) return;
                showToast(`❌ Download from ${siteLabel(src.id)} failed: ${r.error}`, 'error', 10000);
                await catalogueFailed(e, tried, r.error || 'unknown error');
                refreshCatalog();
                return;
            }
            nodeDownloads[e.id] = r.data.id;
            nodeDownloadTried[e.id] = tried;
            group.filter((b) => b !== btn).forEach((b) => b.remove());
            pollNodeDownload(e, btn, r.data.id);
        }

        // Returns how the download ended: 'done', 'failed' or 'lost'.
        async function pollNodeDownload(e, btn, jobId) {
            btn.disabled = true;
            let end = 'lost';
            for (;;) {
                let r;
                try { r = await window.api.nodeModelDownloadStatus(jobId); } catch (err) { r = { success: false, error: err.message }; }
                const j = r && r.data;
                if (!r.success || !j) {
                    delete nodeDownloads[e.id];
                    showToast(`❌ Lost track of the ${e.name} download: ${r.error || (j && j.error && j.error.message) || 'unknown'}`, 'error', 10000);
                    break;
                }
                if (j.state === 'done') {
                    delete nodeDownloads[e.id];
                    delete nodeDownloadTried[e.id];
                    showToast(`✅ ${e.name} downloaded to this computer`, 'success', 6000);
                    end = 'done';
                    break;
                }
                if (j.state === 'failed') {
                    delete nodeDownloads[e.id];
                    showToast(`❌ ${e.name} download failed: ${j.error || 'unknown error'}`, 'error', 12000);
                    end = 'failed';
                    // A catalogue model: offer, or start, the next site (#313).
                    if (e.sources && nodeDownloadTried[e.id]) await catalogueFailed(e, nodeDownloadTried[e.id], j.error || 'unknown error');
                    break;
                }
                const pct = j.total_bytes > 0 ? ` ${Math.floor(100 * j.downloaded_bytes / j.total_bytes)}%` : ` ${gbText(j.downloaded_bytes)}`;
                if (document.body.contains(btn)) btn.textContent = `⏳ Downloading…${pct}`;
                await new Promise((res) => setTimeout(res, 1000));
            }
            // Re-render both lists from the daemon's view.
            if (document.getElementById('node-catalog-body')) { refreshCatalog(); refreshNodeModels(); }
            return end;
        }

        // ─── First-run welcome (#302, part of #296) ───
        // Three steps: this computer, the recommended model (first-run.js in
        // the main process), then download → start → AI Chat. The download
        // uses the catalogue path (an id and a source id; the main process
        // holds the URL and the SHA-256, the daemon checks it). Everything
        // from the main process is inserted with textContent.
        function welcomeEl(tag, text, className) {
            const n = document.createElement(tag);
            if (text !== undefined && text !== null) n.textContent = text;
            if (className) n.className = className;
            return n;
        }

        function welcomeButton(text, className, onClick) {
            const b = welcomeEl('button', text, `btn ${className}`);
            b.type = 'button';
            b.addEventListener('click', onClick);
            return b;
        }

        function closeWelcome() {
            const o = document.getElementById('welcome-overlay');
            if (o) o.remove();
        }

        async function finishWelcome() {
            try { await window.api.firstRunSet(true); } catch (_) { /* shown again next start */ }
            closeWelcome();
        }

        async function maybeShowWelcome() {
            let r;
            try { r = await window.api.firstRunGet(); } catch (e) { return; }
            if (r && r.success && r.done === false) openWelcome(r);
        }

        async function openWelcome(known) {
            closeWelcome();
            const overlay = welcomeEl('div', null, 'welcome-overlay');
            overlay.id = 'welcome-overlay';
            const card = welcomeEl('div', null, 'welcome-card');
            card.setAttribute('role', 'dialog');
            card.setAttribute('aria-label', 'Welcome to NETTRADES');
            overlay.appendChild(card);
            document.body.appendChild(overlay);
            card.appendChild(welcomeEl('p', 'Checking this computer…', 'welcome-muted'));
            let r = known && known.success ? known : null;
            if (!r) {
                try { r = await window.api.firstRunGet(); } catch (e) { r = { success: false, error: e.message }; }
            }
            await downloadPrefs(); // the preferred site is listed first
            renderWelcome(card, r);
        }

        function renderWelcome(card, r) {
            card.textContent = '';
            card.appendChild(welcomeEl('h2', 'Welcome to NETTRADES'));
            card.appendChild(welcomeEl('p', 'Your own AI assistant, running on this computer.', 'welcome-muted'));

            const hw = (r && r.hardware) || {};
            const step1 = welcomeEl('div', null, 'welcome-step');
            step1.appendChild(welcomeEl('h3', '1. This computer'));
            step1.appendChild(welcomeEl('p', `GPU: ${hw.gpu || 'unknown'}`));
            step1.appendChild(welcomeEl('p', `Memory: ${hw.ram || 'unknown'}`));
            if (r && r.privacy) step1.appendChild(welcomeEl('p', r.privacy));
            card.appendChild(step1);

            const rec = r && r.recommendation;
            const entry = rec && rec.entry;
            const step2 = welcomeEl('div', null, 'welcome-step');
            step2.appendChild(welcomeEl('h3', '2. Your model'));
            const actions = welcomeEl('div', null, 'welcome-actions');
            const status = welcomeEl('p', '', 'welcome-status');
            if (!r || !r.success || !entry) {
                step2.appendChild(welcomeEl('p', (r && (r.error || (rec && rec.reason))) || 'No model could be recommended.'));
                actions.append(
                    welcomeButton('Open Models', 'btn-primary', async () => { await finishWelcome(); switchTab('models'); }),
                    welcomeButton('Close', 'btn-secondary', finishWelcome));
                card.append(step2, actions);
                return;
            }
            step2.appendChild(welcomeEl('p', `${entry.name}, ${gbText(entry.approx_size_bytes)} download`, 'welcome-model'));
            step2.appendChild(welcomeEl('p', entry.about || ''));
            step2.appendChild(welcomeEl('p', `Made by ${modelBy(entry)}.`, 'welcome-muted'));
            step2.appendChild(welcomeEl('p', rec.reason, 'welcome-muted'));
            if (!rec.fits) step2.appendChild(welcomeEl('p', '⚠️ This computer may not have enough memory for it.', 'welcome-warning'));
            else if (rec.now) step2.appendChild(welcomeEl('p', `⚠️ ${rec.now}`, 'welcome-warning'));
            const source = document.createElement('select');
            source.className = 'welcome-source';
            source.setAttribute('aria-label', 'Download from');
            const prefs = downloadPrefsCache || DownloadSites.DEFAULTS;
            for (const src of DownloadSites.orderSources(entry.sources, prefs.preferred)) {
                const o = document.createElement('option');
                o.value = src.id;
                o.textContent = `Download from ${siteLabel(src.id)}`;
                source.appendChild(o);
            }
            step2.appendChild(source);
            const start = welcomeButton('Download and start', 'btn-primary', () => welcomeDownload(entry, source.value, card, status, [start, other, skip, source]));
            const other = welcomeButton('Choose another model', 'btn-secondary', async () => { await finishWelcome(); switchTab('models'); });
            const skip = welcomeButton('Skip', 'btn-secondary', finishWelcome);
            actions.append(start, other, skip);
            card.append(step2, actions, status);
        }

        // tried: the sites already tried in this attempt (#313). After a
        // failure from a site, DownloadSites.afterFailure decides: try the
        // next site now (automatic retry on, once), or offer it with a
        // button that names it, or nothing is left to try.
        async function welcomeDownload(entry, sourceId, card, status, controls, tried = []) {
            controls.forEach((c) => { c.disabled = true; });
            const triedNow = [...tried, sourceId];
            const fail = (msg) => {
                status.textContent = `❌ ${msg}`;
                controls.forEach((c) => { c.disabled = false; });
            };
            const siteFailed = async (msg) => {
                const plan = DownloadSites.afterFailure({ sources: entry.sources, tried: triedNow, prefs: await downloadPrefs() });
                if (plan.action === 'auto') {
                    status.textContent = `❌ ${msg} Trying ${siteLabel(plan.source.id)}…`;
                    return welcomeDownload(entry, plan.source.id, card, status, controls, triedNow);
                }
                fail(msg);
                if (plan.action === 'offer') {
                    const again = welcomeButton(`Try ${siteLabel(plan.source.id)}`, 'btn-primary welcome-other-site',
                        () => welcomeDownload(entry, plan.source.id, card, status, controls, triedNow));
                    status.append(' The same file, with the same SHA-256, is on another site. ', again);
                }
            };
            status.textContent = '3. Starting the download…';
            let r;
            try { r = await window.api.nodeCatalogDownload(entry.id, sourceId); } catch (e) { r = { success: false, error: e.message }; }
            if (!r || !r.success) {
                if (r && r.cancelled) { controls.forEach((c) => { c.disabled = false; }); status.textContent = ''; return; }
                await siteFailed(`The download from ${siteLabel(sourceId)} did not start: ${(r && r.error) || 'unknown error'}.`);
                return;
            }
            const jobId = r.data && r.data.id;
            nodeDownloads[entry.id] = jobId;
            for (;;) {
                let j;
                try { j = await window.api.nodeModelDownloadStatus(jobId); } catch (e) { j = { success: false, error: e.message }; }
                const d = j && j.data;
                if (!j || !j.success || !d) { delete nodeDownloads[entry.id]; fail(`Lost track of the download: ${(j && j.error) || 'unknown'}`); return; }
                if (d.state === 'failed') { delete nodeDownloads[entry.id]; await siteFailed(`The download from ${siteLabel(sourceId)} failed: ${d.error || 'unknown error'}.`); return; }
                if (d.state === 'done') break;
                const pct = d.total_bytes > 0 ? `${Math.floor(100 * d.downloaded_bytes / d.total_bytes)}%` : gbText(d.downloaded_bytes);
                status.textContent = `3. Downloading ${entry.name}… ${pct}`;
                await new Promise((res) => setTimeout(res, 1000));
            }
            delete nodeDownloads[entry.id];
            status.textContent = `3. Starting ${entry.name}…`;
            let l;
            try { l = await window.api.nodeLoadModel(entry.filename); } catch (e) { l = { success: false, error: e.message }; }
            if (!l || !l.success) { fail(`${entry.name} was downloaded but did not start: ${(l && l.error) || 'unknown error'}. You can start it from Models.`); return; }
            await finishWelcome();
            state.chatModelList = null;
            state.selectedModel = `node:${entry.filename}`;
            switchTab('chat');
            showToast(`✅ ${entry.name} is ready. Ask it anything.`, 'success', 6000);
        }

        // ─── Application keys for the NODE's local API (issue #178) ───
        // Applications on this computer (editors, agent tools) call the
        // NODE's OpenAI-compatible API at its local address with their own
        // key. Each key can only chat and list models, and can be revoked.
        // A new key is shown once, here, and never stored by the page.
        // Everything from the daemon is inserted with textContent.
        function renderNodeKeysSection() {
            const section = document.createElement('div');
            section.id = 'node-keys-section';
            section.className = 'card';
            section.style.cssText = 'margin-bottom:20px;padding:16px;';
            const h = document.createElement('h3');
            h.style.margin = '0 0 6px';
            h.textContent = '🔑 Application keys';
            const intro = document.createElement('p');
            intro.style.cssText = 'font-size:12px;color:#8a9bb5;margin:0 0 12px;line-height:1.5;';
            intro.textContent = 'Give each application on this computer its own key for the local API. '
                + 'A key can chat and list models, nothing else, and you can revoke it at any time.';

            // The create form.
            const form = document.createElement('div');
            form.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:12px;';
            const name = document.createElement('input');
            name.type = 'text';
            name.maxLength = 64;
            name.placeholder = 'Name, for example "Code editor"';
            name.id = 'node-key-name';
            name.style.cssText = 'flex:1 1 200px;';
            const scopeLabel = (value, text) => {
                const label = document.createElement('label');
                label.style.cssText = 'font-size:12px;display:flex;gap:4px;align-items:center;';
                const box = document.createElement('input');
                box.type = 'checkbox';
                box.checked = true;
                box.value = value;
                box.className = 'node-key-scope';
                const span = document.createElement('span');
                span.textContent = text;
                label.append(box, span);
                return label;
            };
            const expiry = document.createElement('select');
            expiry.id = 'node-key-expiry';
            for (const [days, text] of [[0, 'Never expires'], [30, 'Expires in 30 days'], [90, 'Expires in 90 days'], [365, 'Expires in 1 year']]) {
                const opt = document.createElement('option');
                opt.value = String(days);
                opt.textContent = text;
                expiry.appendChild(opt);
            }
            expiry.value = '90';
            const create = document.createElement('button');
            create.className = 'btn btn-primary';
            create.textContent = '➕ Create key';
            form.append(name, scopeLabel('inference', 'Chat'), scopeLabel('models:read', 'List models'), expiry, create);

            // Where a new key is shown, once.
            const shown = document.createElement('div');
            shown.id = 'node-key-shown';
            shown.style.cssText = 'display:none;margin-bottom:12px;padding:12px;border-radius:8px;background:rgba(34,197,94,0.12);';

            const list = document.createElement('div');
            list.id = 'node-keys-list';
            list.textContent = 'Loading keys…';

            create.addEventListener('click', async () => {
                const scopes = [...form.querySelectorAll('.node-key-scope')].filter((b) => b.checked).map((b) => b.value);
                create.disabled = true;
                try {
                    const r = await window.api.nodeKeyCreate({ name: name.value, scopes, expiresInDays: Number(expiry.value) });
                    if (!r || !r.success || !r.data || typeof r.data.key !== 'string') {
                        showToast(`❌ Key not created: ${(r && (r.error || (r.data && r.data.error && r.data.error.message))) || 'unknown error'}`, 'error', 8000);
                        return;
                    }
                    showNewKey(shown, r.data.key);
                    name.value = '';
                    refreshNodeKeys();
                } catch (e) {
                    showToast(`❌ Key not created: ${e.message}`, 'error');
                } finally {
                    create.disabled = false;
                }
            });

            section.append(h, intro, form, shown, list);
            setTimeout(() => refreshNodeKeys(), 0);
            return section;
        }

        // Show a new key once, with a copy button. It is shown once only:
        // the daemon keeps just its hash, and the page doesn't keep it.
        function showNewKey(box, key) {
            box.textContent = '';
            const note = document.createElement('p');
            note.style.cssText = 'margin:0 0 8px;font-size:12px;';
            note.textContent = 'Copy this key now. It is shown once only and can\'t be shown again.';
            const field = document.createElement('input');
            field.type = 'text';
            field.readOnly = true;
            field.value = key;
            field.style.cssText = 'width:100%;font-family:monospace;margin-bottom:8px;';
            const copy = document.createElement('button');
            copy.className = 'btn btn-secondary';
            copy.textContent = '📋 Copy';
            copy.addEventListener('click', async () => {
                try { await navigator.clipboard.writeText(field.value); showToast('Key copied', 'success'); }
                catch { field.select(); }
            });
            const done = document.createElement('button');
            done.className = 'btn btn-secondary';
            done.textContent = 'Done';
            done.style.marginLeft = '8px';
            done.addEventListener('click', () => { field.value = ''; box.textContent = ''; box.style.display = 'none'; });
            box.append(note, field, copy, done);
            box.style.display = 'block';
        }

        async function refreshNodeKeys() {
            const list = document.getElementById('node-keys-list');
            if (!list || !window.api.nodeKeysList) return;
            let r;
            try { r = await window.api.nodeKeysList(); } catch (e) { r = { success: false, error: e.message }; }
            list.textContent = '';
            if (!r || !r.success || !r.data || !Array.isArray(r.data.keys)) {
                list.textContent = `Keys unavailable: ${(r && r.error) || 'the NODE did not answer'}`;
                return;
            }
            if (!r.data.keys.length) {
                list.textContent = 'No application keys yet.';
                return;
            }
            const fmt = (t) => (t ? new Date(t).toLocaleString() : '—');
            for (const k of r.data.keys) {
                const row = document.createElement('div');
                row.style.cssText = 'display:flex;flex-wrap:wrap;gap:12px;align-items:center;padding:8px 0;border-top:1px solid rgba(148,163,184,0.2);font-size:12px;';
                const who = document.createElement('strong');
                who.textContent = String(k.name);
                const tail = document.createElement('code');
                tail.textContent = '…' + String(k.last4);
                const scopes = document.createElement('span');
                scopes.textContent = (Array.isArray(k.scopes) ? k.scopes : []).map((s) => (s === 'inference' ? 'Chat' : s === 'models:read' ? 'List models' : String(s))).join(', ');
                const used = document.createElement('span');
                used.style.color = '#8a9bb5';
                used.textContent = `Last used: ${fmt(k.last_used)} · Expires: ${k.expires_at ? fmt(k.expires_at) : 'never'}`;
                const revoke = document.createElement('button');
                revoke.className = 'btn btn-secondary';
                revoke.style.marginLeft = 'auto';
                revoke.textContent = 'Revoke';
                revoke.addEventListener('click', async () => {
                    if (!confirm(`Revoke the key "${k.name}"? Applications using it stop working at once.`)) return;
                    revoke.disabled = true;
                    const res = await window.api.nodeKeyRevoke(String(k.id));
                    if (!res || !res.success) showToast(`❌ Not revoked: ${(res && res.error) || 'unknown error'}`, 'error');
                    refreshNodeKeys();
                });
                row.append(who, tail, scopes, used, revoke);
                list.appendChild(row);
            }
        }
        // ─── end of application keys ───

        // ─── The NODE's operational mode and API formats (#184) ───
        // PolicyView (policy-view.js) turns the daemon's GET /v1/policy into
        // what is shown here. For an enrolled NODE the organisation's values
        // are a ceiling: what it switched off is greyed out with "Set by
        // your organisation". The daemon enforces the same rule (409).
        // Everything is inserted with textContent.
        function renderNodePolicySection() {
            const section = document.createElement('div');
            section.id = 'node-policy-section';
            section.className = 'card';
            section.style.cssText = 'margin-bottom:20px;padding:16px;';
            const h = document.createElement('h3');
            h.style.margin = '0 0 6px';
            h.textContent = '🧭 Mode and API formats';
            const intro = document.createElement('p');
            intro.style.cssText = 'font-size:12px;color:#8a9bb5;margin:0 0 12px;line-height:1.5;';
            intro.textContent = 'Applications built for the OpenAI or Anthropic APIs can use this computer\'s own models '
                + 'by changing only the base URL and the key. Nothing is sent to OpenAI or Anthropic.';
            const body = document.createElement('div');
            body.id = 'node-policy-body';
            body.textContent = 'Loading…';
            section.append(h, intro, body);
            setTimeout(() => refreshNodePolicy(), 0);
            return section;
        }

        async function refreshNodePolicy() {
            const body = document.getElementById('node-policy-body');
            if (!body || !window.api.nodePolicyGet) return;
            let r;
            try { r = await window.api.nodePolicyGet(); } catch (e) { r = { success: false, error: e.message }; }
            const v = PolicyView.policyView(r);
            body.textContent = '';
            if (!v.ok) {
                body.textContent = `Settings unavailable: ${v.error}`;
                return;
            }
            const now = document.createElement('p');
            now.style.cssText = 'margin:0 0 4px;font-size:13px;';
            now.textContent = `In force: ${v.mode.label}`;
            const detail = document.createElement('p');
            detail.style.cssText = 'margin:0 0 12px;font-size:12px;color:#8a9bb5;';
            detail.textContent = v.mode.detail;
            // Where models may come from (#310): set by the organisation on
            // an enrolled NODE, shown here with the mode.
            const models = document.createElement('p');
            models.id = 'node-policy-model-source';
            models.style.cssText = 'margin:0 0 12px;font-size:12px;color:#8a9bb5;';
            models.textContent = ModelSource.describe(ModelSource.inForce(r));

            const modeRow = document.createElement('label');
            modeRow.style.cssText = 'display:flex;gap:8px;align-items:center;margin-bottom:12px;font-size:13px;';
            modeRow.append('Operational mode on this computer: ');
            const select = document.createElement('select');
            select.id = 'node-policy-mode';
            for (const m of v.modes) {
                const o = document.createElement('option');
                o.value = m.value;
                o.textContent = m.label;
                o.disabled = m.disabled;
                select.appendChild(o);
            }
            select.value = v.selectedMode;
            modeRow.appendChild(select);

            const boxes = {};
            const list = document.createElement('div');
            for (const f of v.formats) {
                const row = document.createElement('label');
                row.style.cssText = 'display:flex;gap:8px;align-items:center;padding:4px 0;font-size:13px;';
                const box = document.createElement('input');
                box.type = 'checkbox';
                box.checked = f.on;
                box.disabled = f.locked;
                boxes[f.key] = box;
                const text = document.createElement('span');
                text.textContent = f.label;
                row.append(box, text);
                if (f.note) {
                    const note = document.createElement('span');
                    note.style.cssText = 'color:#8a9bb5;font-size:12px;';
                    note.textContent = `(${f.note})`;
                    row.appendChild(note);
                }
                list.appendChild(row);
            }

            const save = document.createElement('button');
            save.className = 'btn btn-primary';
            save.style.marginTop = '8px';
            save.textContent = 'Save';
            save.addEventListener('click', async () => {
                const formats = {};
                for (const k of Object.keys(boxes)) formats[k] = boxes[k].checked;
                const req = PolicyView.settingsBody(v, { mode: select.value, formats });
                if (!req) { showToast('❌ Those settings are not valid', 'error'); return; }
                save.disabled = true;
                let res;
                try { res = await window.api.nodePolicySet(req); } catch (e) { res = { success: false, error: e.message }; }
                if (res && res.success) showToast('✅ Saved', 'success');
                else {
                    const msg = (res && res.data && res.data.error && res.data.error.message) || (res && res.error) || 'unknown error';
                    showToast(`❌ Not saved: ${msg}`, 'error', 10000);
                }
                refreshNodePolicy();
            });
            body.append(now, detail, models, modeRow, list, save);
        }
        // ─── end of the NODE policy ───

        async function stopNodeModel(id, btn) {
            btn.disabled = true;
            btn.textContent = '⏳ Stopping…';
            try {
                const r = await window.api.nodeUnloadModel();
                if (r.success) showToast(`⏹ ${id} stopped; its memory is free`, 'success');
                else showToast(`❌ ${r.error || 'Could not stop the model'}`, 'error', 10000);
            } catch (e) {
                showToast(`❌ ${e.message}`, 'error', 10000);
            } finally {
                refreshNodeModels();
            }
        }

        async function startNodeModel(id, btn) {
            const label = btn.textContent;
            btn.disabled = true;
            btn.textContent = '⏳ Starting…';
            try {
                const r = await window.api.nodeLoadModel(id);
                if (r.success) showToast(`✅ ${id} is loaded`, 'success');
                else showToast(`❌ ${r.error || 'Could not start the model'}`, 'error', 10000);
            } catch (e) {
                showToast(`❌ ${e.message}`, 'error', 10000);
            } finally {
                btn.disabled = false;
                btn.textContent = label;
                refreshNodeModels();
            }
        }

        // ─── "Can this computer be sold?" (issue #218) ───
        // Shows the NODE daemon's answer (#214) through SellingView
        // (selling-view.js). By default the switch is greyed out; it is
        // never enabled here, because selling itself comes with #205.
        // Messages from the daemon are inserted with textContent.
        function renderNodeSellingSection() {
            const section = document.createElement('div');
            section.id = 'node-selling-section';
            section.className = 'card';
            section.style.cssText = 'margin-bottom:20px;padding:16px;';
            const h = document.createElement('h3');
            h.style.margin = '0 0 6px';
            h.textContent = '🏷️ Can this computer be sold?';
            const row = document.createElement('label');
            row.style.cssText = 'display:flex;gap:8px;align-items:center;font-size:13px;opacity:0.5;';
            const toggle = document.createElement('input');
            toggle.type = 'checkbox';
            toggle.id = 'node-selling-toggle';
            toggle.disabled = true;
            toggle.checked = false;
            const toggleText = document.createElement('span');
            toggleText.textContent = 'Sell spare capacity on the NETTRADES marketplace';
            row.append(toggle, toggleText);
            const title = document.createElement('p');
            title.id = 'node-selling-title';
            title.style.cssText = 'margin:10px 0 4px;font-weight:600;';
            title.textContent = 'Checking…';
            const detail = document.createElement('p');
            detail.id = 'node-selling-detail';
            detail.style.cssText = 'margin:0 0 6px;font-size:12px;color:#8a9bb5;line-height:1.5;';
            const list = document.createElement('ul');
            list.id = 'node-selling-reasons';
            list.style.cssText = 'margin:0;padding-left:18px;font-size:12px;line-height:1.6;';
            const note = document.createElement('p');
            note.style.cssText = 'margin:8px 0 0;font-size:11px;color:#8a9bb5;';
            note.textContent = 'Selling is off by default. Computers people use are never sold.';
            section.append(h, row, title, detail, list, note);
            setTimeout(() => refreshNodeSelling(), 0);
            return section;
        }

        async function refreshNodeSelling() {
            const title = document.getElementById('node-selling-title');
            if (!title) return;
            let r;
            try { r = window.api.nodeSellingEligibility ? await window.api.nodeSellingEligibility() : null; }
            catch (e) { r = { success: false, error: e.message }; }
            const v = SellingView.viewOf(r);
            const section = document.getElementById('node-selling-section');
            const toggle = document.getElementById('node-selling-toggle');
            // The switch stays off and disabled = true in every state (see above).
            toggle.disabled = true;
            toggle.checked = false;
            section.dataset.state = v.state;
            title.textContent = (v.state === 'yes' ? '✅ ' : v.state === 'not-yet' ? '⏳ ' : '⛔ ') + v.title;
            document.getElementById('node-selling-detail').textContent = v.detail;
            const list = document.getElementById('node-selling-reasons');
            list.textContent = '';
            for (const msg of v.reasons) {
                const li = document.createElement('li');
                li.textContent = msg;
                list.appendChild(li);
            }
        }
        // ─── end of selling eligibility ───

        // ═══════════════════════════════════════════════════════════════════════════
        // GPUs VIEW — Sub Hub (local V100) + Spokes (AMD rig + others)
        // ═══════════════════════════════════════════════════════════════════════════
        // Shows:
        //   - Sub Hub GPUs: the local machine (V100 in the demo), detected via
        //     nvidia-smi / rocminfo. Always visible even when the Docker stack is down.
        //   - Spoke GPUs: every registered gpu.node, with its full per-GPU list
        //     from the `gpus` JSON field. Each GPU shows vendor, model, VRAM, port,
        //     and (for AMD) gfx target + HSA override.
        //   - Active track: which inference track the supervisor is currently
        //     routing to (rpc / dynamo / local / remote). This is how the operator
        //     sees "what is being used".
        // ═══════════════════════════════════════════════════════════════════════════

        views.gpus = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="header-actions">
                    <h2>🎮 GPUs</h2>
                    <div class="actions">
                        <button class="btn btn-secondary" id="btn-gpus-refresh">🔄 Refresh</button>
                    </div>
                </div>
                <div id="active-track-strip" class="card" style="margin-bottom:16px;">
                    <span style="font-size:12px;color:#6a7f9a;text-transform:uppercase;letter-spacing:0.5px;">Active inference track</span>
                    <div id="active-track-value" style="font-size:20px;font-weight:700;margin-top:4px;color:#6a7f9a;">
                        checking…
                    </div>
                </div>
                <div id="subhub-gpus-section"></div>
                <div id="spoke-gpus-section" style="margin-top:24px;"></div>
            `;
            setTimeout(() => {
                document.getElementById('btn-gpus-refresh')?.addEventListener('click', () => refreshGPUs());
                refreshGPUs();
            }, 0);
            return container;
        };

        async function refreshGPUs() {
            const subhubEl = document.getElementById('subhub-gpus-section');
            const spokeEl = document.getElementById('spoke-gpus-section');
            const trackEl = document.getElementById('active-track-value');
            if (!subhubEl || !spokeEl) return;

            // ---- Active track (what is being used right now) ----
            try {
                const track = await window.api.getActiveTrack();
                if (trackEl) {
                    if (track && track.success && track.track) {
                        const map = {
                            rpc: { label: 'RPC Cluster (distributed)', color: '#4a8aff', icon: '🔗' },
                            dynamo: { label: 'Dynamo / vLLM (data centre)', color: '#28c840', icon: '⚡' },
                            local: { label: 'Local llama.cpp (CPU fallback)', color: '#ffbd2e', icon: '💻' },
                            remote: { label: 'Remote hub', color: '#a78bfa', icon: '☁️' },
                            remote_marketplace: { label: 'GPU marketplace', color: '#a78bfa', icon: '🌍' },
                            remote_external: { label: 'External API', color: '#ff5f57', icon: '🔌' },
                            cluster_recovering: { label: 'Cluster recovering (503)', color: '#ff5f57', icon: '⏳' },
                        };
                        const info = map[track.track] || { label: track.track, color: '#6a7f9a', icon: '→' };
                        trackEl.innerHTML = `<span style="color:${info.color};">${info.icon} ${escapeHtml(info.label)}</span>`;
                    } else {
                        trackEl.innerHTML = '<span style="color:#6a7f9a;">no activity yet — send a chat message</span>';
                    }
                }
            } catch (e) { /* ignore */ }

            // ---- Fetch platform GPUs (local + spokes) ----
            const result = await window.api.getPlatformGPUs();
            const data = (result && result.success) ? result.data : { local: [], spokes: [], errors: [] };

            // ---- Sub Hub section (V100) ----
            const localGpus = data.local || [];
            const localTotalMb = localGpus.reduce((s, g) => s + (g.memory_mb || 0), 0);
            const localTotalGb = (localTotalMb / 1024).toFixed(0);

            subhubEl.innerHTML = `
                <div class="header-actions" style="margin-bottom:12px;">
                    <h3 style="font-size:16px;">🖥️ Sub Hub (this machine)</h3>
                    <span style="font-size:13px;color:#8a9bb5;">
                        ${localGpus.length} GPU${localGpus.length === 1 ? '' : 's'} · ${escapeHtml(localTotalGb)} GB VRAM
                    </span>
                </div>
                ${localGpus.length === 0 ? `
                    <div class="card" style="padding:20px;color:#6a7f9a;">
                        No local GPUs detected. Run <code>nvidia-smi</code> on the host to verify.
                    </div>
                ` : `
                    <div class="gpu-grid">
                        ${localGpus.map(g => `
                            <div class="gpu-card">
                                <div class="gpu-name">GPU ${escapeHtml(g.index)} — ${escapeHtml(g.model)}</div>
                                <div class="gpu-details">
                                    <div><span style="color:#6a7f9a;">Vendor:</span> ${escapeHtml(g.vendor)}</div>
                                    <div><span style="color:#6a7f9a;">VRAM:</span> ${formatVram(g.memory_mb)}</div>
                                    ${g.compute_capability ? `<div><span style="color:#6a7f9a;">Compute Capability:</span> ${escapeHtml(g.compute_capability)}</div>` : ''}
                                </div>
                                <div class="gpu-status available">● Available (Sub Hub)</div>
                            </div>
                        `).join('')}
                    </div>
                `}
                ${data.errors && data.errors.length ? `
                    <div style="margin-top:8px;font-size:12px;color:#ffbd2e;">
                        ${data.errors.map(e => `⚠️ ${escapeHtml(e)}`).join('<br>')}
                    </div>
                ` : ''}
            `;

            // ---- Spokes section (AMD rig + any other registered nodes) ----
            const spokes = data.spokes || [];
            if (spokes.length === 0) {
                spokeEl.innerHTML = `
                    <div class="header-actions" style="margin-bottom:12px;">
                        <h3 style="font-size:16px;">🔗 Spokes</h3>
                        <span style="font-size:13px;color:#8a9bb5;">0 nodes</span>
                    </div>
                    <div class="card" style="padding:20px;color:#6a7f9a;">
                        No GPU workers yet. Create an enrolment token on the Coordinator with
                        <code>./scripts/configure-hub-for-spokes.sh</code>, copy the file to the worker, and run there:
                        <pre style="margin-top:8px;background:#0a0a0f;padding:8px;border-radius:4px;font-size:11px;color:#4a8aff;">sudo ./scripts/install-spoke.sh \\
            --coordinator=&lt;coordinator-address&gt; \\
            --token-file=&lt;the-token-file (chmod 600)&gt;</pre>
                    </div>
                `;
                return;
            }

            const spokeCards = spokes.map(node => {
                const healthy = node.status === 'online';
                const statusClass = healthy ? 'available' : 'offline';
                const statusLabel = healthy ? '● Online' : `● ${escapeHtml(node.status || 'unknown')}`;
                const util = Number(node.gpu_utilisation_pct || 0).toFixed(0);

                return `
                    <div class="card" style="margin-bottom:16px;padding:18px 20px;">
                        <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:12px;">
                            <div>
                                <div style="font-size:16px;font-weight:600;">
                                    ${escapeHtml(node.hostname)}
                                    ${node.model_cached ? '<span style="font-size:10px;background:rgba(255,189,46,0.2);color:#ffbd2e;padding:2px 8px;border-radius:8px;margin-left:8px;">warm spare</span>' : ''}
                                </div>
                                <div style="font-size:12px;color:#6a7f9a;margin-top:2px;">
                                    ${escapeHtml(node.inference_capability)}
                                    ${node.ip ? ` · ${escapeHtml(node.ip)}` : ''}
                                    ${node.ram_gb ? ` · ${Math.round(node.ram_gb)} GB RAM` : ''}
                                    ${node.cpu_cores ? ` · ${escapeHtml(node.cpu_cores)} cores` : ''}
                                </div>
                            </div>
                            <div style="text-align:right;">
                                <div class="gpu-status ${statusClass}" style="display:inline-block;">${statusLabel}</div>
                                <div style="font-size:12px;color:#6a7f9a;margin-top:4px;">
                                    ${node.gpus.length} GPU${node.gpus.length === 1 ? '' : 's'} ·
                                    ${formatVram(node.gpus.reduce((s, g) => s + (g.memory_mb || 0), 0))}
                                </div>
                            </div>
                        </div>
                        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:8px;">
                            ${node.gpus.map(g => `
                                <div style="background:rgba(255,255,255,0.03);border-radius:8px;padding:10px 12px;">
                                    <div style="font-size:12px;font-weight:600;">
                                        GPU ${escapeHtml(g.index)} — ${escapeHtml(g.model)}
                                    </div>
                                    <div style="font-size:11px;color:#6a7f9a;margin-top:2px;">
                                        ${formatVram(g.memory_mb)} · port ${escapeHtml(g.rpc_port)}
                                    </div>
                                    ${g.gfx_target ? `
                                        <div style="font-size:10px;color:#8a9bb5;margin-top:2px;">
                                            ${escapeHtml(g.gfx_target)}
                                            ${g.hsa_override ? ` · HSA_OVERRIDE=${escapeHtml(g.hsa_override)}` : ''}
                                        </div>
                                    ` : ''}
                                </div>
                            `).join('')}
                        </div>
                        ${node.gpu_utilisation_pct !== undefined ? `
                            <div style="margin-top:10px;font-size:12px;color:#8a9bb5;">
                                Utilisation: <strong>${escapeHtml(util)}%</strong>
                                ${node.last_seen ? ` · last seen ${escapeHtml(formatRelativeTime(node.last_seen))}` : ''}
                            </div>
                        ` : ''}
                    </div>
                `;
            }).join('');

            spokeEl.innerHTML = `
                <div class="header-actions" style="margin-bottom:12px;">
                    <h3 style="font-size:16px;">🔗 Spokes</h3>
                    <span style="font-size:13px;color:#8a9bb5;">
                        ${spokes.length} node${spokes.length === 1 ? '' : 's'}
                    </span>
                </div>
                ${spokeCards}
            `;
        }

        // ═══════════════════════════════════════════════════════════════════════════
		// NODES VIEW — live health monitor state
		// ═══════════════════════════════════════════════════════════════════════════
		// Shows:
		//   - Every node registered with the LangGraph health monitor
		//   - Per-node VRAM, GPU count, model cache, RPC backends
		//   - Consecutive failure count (which drives the drain threshold)
		//   - Per-GPU utilisation from the most recent heartbeat
		//
		// This replaces the previous mDNS-only view. mDNS discovery is still
		// useful (it is how a new spoke finds the hub), but it is not the
		// authoritative state. The health monitor is.
		// ═══════════════════════════════════════════════════════════════════════════

		// ─── Nodes ───
        views.nodes = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="header-actions">
                    <h2>🌐 Nodes</h2>
                    <div class="actions">
                        <button class="btn btn-secondary" id="btn-nodes-refresh">🔄 Refresh</button>
                        <button class="btn btn-outline" id="btn-nodes-mdns">🔍 mDNS scan</button>
                    </div>
                </div>
                <div id="nodes-content">
                    <div class="empty-state">
                        <div class="icon">⏳</div>
                        <h3>Loading node health…</h3>
                    </div>
                </div>
                <h3 style="margin-top:24px;margin-bottom:8px;font-size:14px;color:#8a9bb5;">
                    mDNS Discovered Peers
                </h3>
                <div id="mdns-nodes-list">
                    ${state.nodes.length === 0 ? `
                        <div class="empty-state" style="padding:20px;">
                            <div class="icon">🔍</div>
                            <p>No mDNS peers discovered. Click "mDNS scan" to search.</p>
                        </div>
                    ` : `
                        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;">
                            ${state.nodes.map(n => `
                                <div class="card" style="padding:12px 16px;">
                                    <h4 style="font-size:14px;">${escapeHtml(n.name || 'Unknown')}</h4>
                                    <p style="font-size:12px;color:#8a9bb5;margin-top:4px;">${escapeHtml(n.host || '')}:${escapeHtml(n.port || '')}</p>
                                </div>
                            `).join('')}
                        </div>
                    `}
                </div>
            `;

            setTimeout(() => {
                document.getElementById('btn-nodes-refresh')?.addEventListener('click', () => refreshNodesFromHealth());
                document.getElementById('btn-nodes-mdns')?.addEventListener('click', () => discoverNodes());
                refreshNodesFromHealth();
            }, 0);

            return container;
        };

        async function refreshNodesFromHealth() {
		    const content = document.getElementById('nodes-content');
		    if (!content) return;

		    const result = await window.api.getHealthNodes();
		    if (!result || !result.success) {
		        content.innerHTML = `
		            <div class="empty-state">
		                <div class="icon">⚠️</div>
		                <h3>Health monitor unavailable</h3>
		                <p>${escapeHtml(result?.error || 'langgraph-server unreachable')}</p>
		            </div>
		        `;
		        return;
		    }

		    const nodes = result.nodes || [];
		    safeSetText('node-count', nodes.length);

		    if (nodes.length === 0) {
		        content.innerHTML = `
		            <div class="empty-state">
		                <div class="icon">🔍</div>
		                <h3>No nodes registered</h3>
		                <p>Install a GPU worker and it appears here with its first heartbeat.</p>
		                <p style="font-size:12px;color:#6a6a7a;margin-top:8px;">
		                    Run <code>./scripts/configure-hub-for-spokes.sh</code> on the Coordinator to create its enrolment token.
		                </p>
		            </div>
		        `;
		        return;
		    }

		    const cards = nodes.map(n => {
		        // Determine staleness: the health monitor's own `is_healthy` flag
		        // covers the pull-probe case. For push-only nodes, staleness is
		        // derived from `last_heartbeat` and the monitor's threshold (30s
		        // in the default configuration).
		        let statusClass = 'healthy';
		        let statusLabel = 'Healthy';
		        if (!n.is_healthy) {
		            const age = n.last_heartbeat
		                ? (Date.now() - new Date(n.last_heartbeat).getTime()) / 1000
		                : Infinity;
		            if (age > 60) {
		                statusClass = 'unhealthy';
		                statusLabel = 'Unhealthy';
		            } else {
		                statusClass = 'stale';
		                statusLabel = 'Stale';
		            }
		        }

		        const warmSpare = n.model_cached
		            ? '<span class="warm-spare-badge">warm spare</span>'
		            : '';

		        const rpcList = (n.rpc_backends || []).length > 0
		            ? `<div class="rpc-list">${n.rpc_backends.map(b => escapeHtml(b)).join('<br>')}</div>`
		            : '<div class="rpc-list" style="color:#4a4a5a;">no RPC backends</div>';

		        // Per-GPU utilisation. The map is keyed by GPU index (integer).
		        const utilMap = n.gpu_utilization || {};
		        const utilEntries = Object.entries(utilMap);
		        const utilHtml = utilEntries.length > 0
		            ? utilEntries.map(([idx, util]) => `
		                <div><span class="k">GPU ${escapeHtml(idx)}</span> <span class="v">${Number(util).toFixed(0)}%</span></div>
		            `).join('')
		            : '<div><span class="k">GPU util</span> <span class="v">—</span></div>';

		        return `
		            <div class="health-node-card ${statusClass}">
		                <div class="node-header">
		                    <div>
		                        <div class="node-name">${escapeHtml(n.hostname || n.node_id)}${warmSpare}</div>
		                        <div class="node-role">${escapeHtml(n.role || 'unknown')} · id=${escapeHtml(String(n.node_id))}</div>
		                    </div>
		                    <span class="node-health-pill ${statusClass}">${statusLabel}</span>
		                </div>
		                <div class="node-metrics">
		                    <div><span class="k">VRAM</span> <span class="v">${formatVram(n.vram_total_mb)}</span></div>
		                    <div><span class="k">GPUs</span> <span class="v">${escapeHtml(n.gpu_count || 0)}</span></div>
		                    <div><span class="k">Last beat</span> <span class="v">${escapeHtml(formatRelativeTime(n.last_heartbeat))}</span></div>
		                    <div><span class="k">Failures</span> <span class="v">${escapeHtml(n.consecutive_failures || 0)}</span></div>
		                    ${utilHtml}
		                </div>
		                ${rpcList}
		            </div>
		        `;
		    }).join('');

		    content.innerHTML = `
		        <div class="health-nodes-grid">${cards}</div>
		    `;
        }

        // ─── VPN ───
        views.vpn = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="header-actions">
                    <h2>🔒 VPN Management</h2>
                    <div class="actions">
                        <button class="btn btn-primary" data-action="addVPNPeer">➕ Add Peer</button>
                        <button class="btn btn-secondary" data-action="refreshVPN">🔄 Refresh</button>
                    </div>
                </div>
                <div class="card vpn-status">
                    <p style="color:#8a9bb5;">${state.wireguardRunning ? '✅ WireGuard is running' : '❌ WireGuard is not running'}</p>
                    <p style="font-size:13px;color:#6a7f9a;margin-top:8px;">${escapeHtml(state.wireguardPeers || 0)} peers connected</p>
                </div>
                ${state.wireguardPeers === 0 ? `
                    <div class="empty-state">
                        <div class="icon">🔒</div>
                        <h3>No VPN Peers</h3>
                        <p>Add peers to establish secure VPN connections.</p>
                    </div>
                ` : `
                    <div style="margin-top:16px;">
                        ${state.wireguardPeersList ? state.wireguardPeersList.map(p => `
                            <div class="model-item" style="margin-bottom:8px;">
                                <span>${escapeHtml(p.name || 'Peer')}</span>
                                <span style="font-size:12px;color:#6a7f9a;">${escapeHtml(p.ip || 'Unknown IP')}</span>
                                <button class="btn btn-danger" style="padding:4px 12px;font-size:12px;" data-action="removeVPNPeer" data-arg="${escapeHtml(p.name)}">Remove</button>
                            </div>
                        `).join('') : ''}
                    </div>
                `}
            `;
            return container;
        };

        // ─── Cluster ───





        views.cluster = function() {
		    const container = document.createElement('div');

		    // Header
		    const header = document.createElement('div');
		    header.className = 'header-actions';
		    header.innerHTML = `
		        <div>
		            <h2>🕸️ RPC Cluster Topology</h2>
		            <p style="font-size:13px;color:#8a9bb5;margin-top:4px;">
		                Layer assignment and pipeline parallelism across spoke GPUs.
		            </p>
		        </div>
		        <div class="actions">
		            <button class="btn btn-secondary" data-action="refreshCluster">🔄 Refresh</button>
		            <button class="btn btn-primary" data-action="relaunchCluster">🚀 Relaunch Cluster</button>
		        </div>
		    `;
		    container.appendChild(header);

		    // Inference config banner
		    const configBanner = document.createElement('div');
		    configBanner.className = 'card';
		    configBanner.id = 'cluster-inference-config';
		    configBanner.innerHTML = `<p style="color:#6a7f9a;">Loading inference config...</p>`;
		    container.appendChild(configBanner);

		    // Cluster status banner
		    const statusBanner = document.createElement('div');
		    statusBanner.className = 'card';
		    statusBanner.id = 'cluster-status';
		    statusBanner.style.marginTop = '16px';
		    statusBanner.innerHTML = `<p style="color:#6a7f9a;">Loading cluster state...</p>`;
		    container.appendChild(statusBanner);

		    // Layer assignment table
		    const tableCard = document.createElement('div');
		    tableCard.className = 'card';
		    tableCard.style.marginTop = '16px';
		    tableCard.id = 'layer-assignment-card';
		    tableCard.innerHTML = `<p style="color:#6a7f9a;">Loading layer assignment...</p>`;
		    container.appendChild(tableCard);

		    // Live nodes preview
		    const nodesCard = document.createElement('div');
		    nodesCard.className = 'card';
		    nodesCard.style.marginTop = '16px';
		    nodesCard.id = 'cluster-live-nodes';
		    nodesCard.innerHTML = `<p style="color:#6a7f9a;">Loading live nodes...</p>`;
		    container.appendChild(nodesCard);

		    // Trigger initial load
		    setTimeout(refreshCluster, 50);

		    return container;
        };


        // Track the last routing event timestamp we've already shown toasts for.
		let lastRoutingEventTs = null;

		async function pollRoutingForToasts() {
		    try {
		        const res = await window.api.getRoutingEvents(5);
		        if (!res.success || !res.events || res.events.length === 0) return;
		        const latest = res.events[res.events.length - 1];
		        if (latest.ts === lastRoutingEventTs) return;
		        lastRoutingEventTs = latest.ts;

		        // Only toast on failover events, not on every selected event
		        if (latest.event && latest.event.startsWith('failover_tier')) {
		            const msg = {
		                'failover_tier2': '⚡ Failing over to Dynamo (data-centre tier)',
		                'failover_tier3': '🔗 Failing over to partial RPC cluster',
		                'failover_tier4': '🌍 Failing over to GPU marketplace',
		                'failover_tier5': '🔌 Failing over to external API',
		                'failover_tier6': '⏳ Cluster recovering — retry in 30s (HTTP 503)',
		            }[latest.event] || `Failover event: ${latest.event}`;
		            const type = latest.event === 'failover_tier6' ? 'warning' : 'info';
		            showToast(msg, type, 8000);
		        }
		    } catch (e) { /* ignore */ }
		}

		// Poll every 5 seconds
        setInterval(pollRoutingForToasts, 15000);


        // ═══════════════════════════════════════════════════════════════════════════
		// refreshDemoStatus — populates the Platform Status panel on the Dashboard
		// (the function and element names are kept from when it was the demo panel)
		// ═══════════════════════════════════════════════════════════════════════════
		async function refreshDemoStatus() {
		    const panel = document.getElementById('demo-status-panel');
		    if (!panel) return;

		    // 1. Platform GPUs
		    let localCount = 0, localVram = 0;
		    let spokeCount = 0, spokeVram = 0, spokeNodes = 0;
		    let errors = [];
		    try {
		        const r = await window.api.getPlatformGPUs();
		        if (r && r.success) {
		            localCount = (r.data.local || []).length;
		            localVram = (r.data.local || []).reduce((s, g) => s + (g.memory_mb || 0), 0);
		            spokeNodes = (r.data.spokes || []).length;
		            for (const node of (r.data.spokes || [])) {
		                spokeCount += (node.gpus || []).length;
		                spokeVram += (node.gpus || []).reduce((s, g) => s + (g.memory_mb || 0), 0);
		            }
		            errors = r.data.errors || [];
		        }
		    } catch (e) {
		        errors.push(e.message);
		    }

		    // 2. Active track
		    let track = null;
		    try {
		        const t = await window.api.getActiveTrack();
		        if (t && t.success && t.track) track = t.track;
		    } catch {}

		    // 3. Recent routing events
		    let events = [];
		    try {
		        const ev = await window.api.getRoutingEvents(50);
		        events = (ev.events || []).filter(e =>
		            e.event && (e.event.startsWith('failover') || e.event === 'preflight_fail')
		        ).slice(-5).reverse();
		    } catch {}

		    const trackColor = {
		        rpc: '#4a8aff', dynamo: '#28c840', local: '#ffbd2e',
		        remote: '#a78bfa', cluster_recovering: '#ff5f57',
		    }[track] || '#6a7f9a';

		    panel.innerHTML = `
		        <h4 style="margin-bottom:12px;">📊 Platform Status</h4>
		        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px 24px;font-size:13px;">
		            <div>
		                <div style="font-size:11px;color:#6a7f9a;text-transform:uppercase;letter-spacing:0.5px;">Sub Hub (V100)</div>
		                <div style="font-size:18px;font-weight:700;margin-top:2px;">
		                    ${escapeHtml(localCount)} GPU${localCount === 1 ? '' : 's'} · ${(localVram / 1024).toFixed(0)} GB
		                </div>
		            </div>
		            <div>
		                <div style="font-size:11px;color:#6a7f9a;text-transform:uppercase;letter-spacing:0.5px;">Spokes (${escapeHtml(spokeNodes)} node${spokeNodes === 1 ? '' : 's'})</div>
		                <div style="font-size:18px;font-weight:700;margin-top:2px;">
		                    ${escapeHtml(spokeCount)} GPU${spokeCount === 1 ? '' : 's'} · ${(spokeVram / 1024).toFixed(0)} GB
		                </div>
		            </div>
		            <div style="grid-column:1/-1;">
		                <div style="font-size:11px;color:#6a7f9a;text-transform:uppercase;letter-spacing:0.5px;">Active Inference Track</div>
		                <div style="font-size:18px;font-weight:700;margin-top:2px;color:${trackColor};">
		                    ${track ? escapeHtml(track) : '— (no requests yet)'}
		                </div>
		            </div>
		            <div style="grid-column:1/-1;">
		                <div style="font-size:11px;color:#6a7f9a;text-transform:uppercase;letter-spacing:0.5px;">Recent Failover Events</div>
		                ${events.length === 0
		                    ? '<div style="font-size:13px;color:#6a7f9a;margin-top:4px;">No failover events (all clean).</div>'
		                    : `<div style="margin-top:6px;font-family:monospace;font-size:11px;color:#b0b0c0;line-height:1.5;">
		                        ${events.map(e => `
		                            <div>
		                                <span style="color:#6a7f9a;">${escapeHtml((e.ts || '').slice(11, 19))}</span>
		                                <span style="color:${e.event === 'preflight_fail' ? '#ffbd2e' : '#ff5f57'};font-weight:600;">
		                                    ${escapeHtml(e.event)}
		                                </span>
		                                <span style="color:#8a9bb5;">${escapeHtml(e.detail || '')}</span>
		                            </div>
		                        `).join('')}
		                    </div>`
		                }
		            </div>
		        </div>
		        ${errors.length ? `
		            <div style="margin-top:8px;font-size:11px;color:#ffbd2e;">
		                ⚠️ ${errors.map(escapeHtml).join(' · ')}
		            </div>
		        ` : ''}
		    `;
        }

        // -----------------------------------------------------------------------------
		// refreshActiveTrack — updates the dashboard's track indicator
		// -----------------------------------------------------------------------------
		async function refreshActiveTrack() {
		    const ind = document.getElementById('dashboard-track-indicator');
		    const lbl = document.getElementById('dashboard-track-label');
		    if (!ind || !lbl) return;

		    const result = await window.api.getActiveTrack();
		    if (!result || !result.success || !result.track) {
		        ind.className = 'track-indicator track-none';
		        lbl.textContent = 'no activity';
		        return;
		    }

		    const track = result.track;
		    ind.className = `track-indicator ${trackClass(track)}`;
		    lbl.textContent = track.toUpperCase();
        }

        // ─── Refresh Cluster ───
        async function refreshCluster() {
		    // Inference config
		    try {
		        const cfg = await window.api.getInferenceConfig();
		        const el = document.getElementById('cluster-inference-config');
		        if (el && cfg.success) {
		            const d = cfg.data;
		            el.innerHTML = `
		                <h4 style="margin-bottom:12px;">🎯 Inference Configuration</h4>
		                <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 24px;font-size:13px;">
		                    <div><span style="color:#6a7f9a;">LLM_BASE_URL:</span>
		                         <code style="color:#4a8aff;">${escapeHtml(d.llm_base_url)}</code></div>
		                    <div><span style="color:#6a7f9a;">MODEL_NAME:</span> ${escapeHtml(d.model_name)}</div>
		                    <div><span style="color:#6a7f9a;">MODEL_SIZE_BYTES:</span>
		                         ${escapeHtml(d.model_size_bytes.toLocaleString())} B
		                         (${(d.model_size_bytes / 1024 / 1024 / 1024).toFixed(2)} GB)</div>
		                    <div><span style="color:#6a7f9a;">MODEL_LAYERS:</span> ${escapeHtml(d.model_layers)}</div>
		                    <div style="grid-column:1/-1;">
		                        <span style="color:#6a7f9a;">RPC_MASTER_MODEL:</span>
		                        <code style="font-size:12px;">${escapeHtml(d.rpc_master_model)}</code>
		                    </div>
		                </div>
		            `;
		        }
		    } catch (e) {
		        console.error('getInferenceConfig failed:', e);
		    }

		    // Cluster state
		    let clusterState = null;
		    try {
		        const res = await window.api.getClusterState(1);
		        if (res.success) {
		            clusterState = res.data;
		        } else {
		            const el = document.getElementById('cluster-status');
		            if (el) el.innerHTML = `<p style="color:#ffbd2e;">⚠️ ${escapeHtml(res.error || 'Cluster state unavailable')}</p>`;
		        }
		    } catch (e) {
		        console.error('getClusterState failed:', e);
		    }

		    if (clusterState) {
		        const c = clusterState.cluster;
		        const statusEl = document.getElementById('cluster-status');
		        if (statusEl) {
		            const fallbacks = [
		                c.allow_dynamo_fallback ? 'Dynamo' : null,
		                c.allow_rpc_partial_fallback ? 'Partial RPC' : null,
		                c.allow_marketplace_fallback ? 'Marketplace' : null,
		                c.allow_external_api_fallback ? 'External API' : null,
		            ].filter(Boolean);
		            statusEl.innerHTML = `
		                <h4 style="margin-bottom:12px;">🏢 Cluster: ${escapeHtml(c.name)}</h4>
		                <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 24px;font-size:13px;">
		                    <div><span style="color:#6a7f9a;">ID:</span> ${escapeHtml(c.id)}</div>
		                    <div><span style="color:#6a7f9a;">GPU workers:</span>
		                         <span style="color:#4a8aff;">${escapeHtml((c.members || []).length)}</span></div>
		                    <div><span style="color:#6a7f9a;">Status:</span> ${escapeHtml(c.health_status)}</div>
		                    <div><span style="color:#6a7f9a;">Enabled Fallbacks:</span>
		                         ${escapeHtml(fallbacks.length ? fallbacks.join(', ') : 'None (fail-loud only)')}</div>
		                </div>
		            `;
		        }

		        // Layer assignment table
		        const la = c.layer_assignment || {};
		        const entries = Object.entries(la);
		        const tableEl = document.getElementById('layer-assignment-card');
		        if (tableEl) {
		            if (entries.length === 0) {
		                tableEl.innerHTML = `
		                    <h4 style="margin-bottom:12px;">🧩 Layer Assignment</h4>
		                    <p style="color:#6a7f9a;">No layer assignment recorded. Launch the RPC cluster to populate this table.</p>
		                `;
		            } else {
		                tableEl.innerHTML = `
		                    <h4 style="margin-bottom:12px;">🧩 Layer Assignment
		                        <span style="font-size:12px;color:#6a7f9a;font-weight:400;">
		                            (${entries.length} worker${entries.length === 1 ? '' : 's'})
		                        </span>
		                    </h4>
		                    <div style="overflow-x:auto;">
		                        <table style="width:100%;border-collapse:collapse;font-size:13px;">
		                            <thead>
		                                <tr style="border-bottom:1px solid rgba(255,255,255,0.1);text-align:left;">
		                                    <th style="padding:8px 12px;">Key</th>
		                                    <th style="padding:8px 12px;">Hostname</th>
		                                    <th style="padding:8px 12px;">RPC Address</th>
		                                    <th style="padding:8px 12px;">Layers</th>
		                                    <th style="padding:8px 12px;">Share</th>
		                                </tr>
		                            </thead>
		                            <tbody>
		                                ${entries.map(([k, v]) => `
		                                    <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
		                                        <td style="padding:8px 12px;font-family:monospace;color:#6a7f9a;">${escapeHtml(k)}</td>
		                                        <td style="padding:8px 12px;">${escapeHtml(v.hostname || '—')}</td>
		                                        <td style="padding:8px 12px;font-family:monospace;color:#4a8aff;">
		                                            ${escapeHtml(v.wg_ip || '')}:${escapeHtml(v.rpc_port || '')}
		                                        </td>
		                                        <td style="padding:8px 12px;">${escapeHtml(v.start_layer ?? '?')} → ${escapeHtml(v.end_layer ?? '?')}</td>
		                                        <td style="padding:8px 12px;">${v.share != null ? (v.share * 100).toFixed(1) + '%' : '—'}</td>
		                                    </tr>
		                                `).join('')}
		                            </tbody>
		                        </table>
		                    </div>
		                `;
		            }
		        }

		        // Live nodes
		        const nodesEl = document.getElementById('cluster-live-nodes');
		        if (nodesEl) {
		            const nodes = clusterState.live_nodes || [];
		            nodesEl.innerHTML = `
		                <h4 style="margin-bottom:12px;">📡 Live Nodes
		                    <span style="font-size:12px;color:#6a7f9a;font-weight:400;">
		                        (${escapeHtml(nodes.filter(n => n.is_healthy).length)} healthy / ${nodes.length} total)
		                    </span>
		                </h4>
		                ${nodes.length === 0 ? '<p style="color:#6a7f9a;">No nodes registered with the health monitor.</p>' : `
		                    <div style="display:flex;flex-direction:column;gap:6px;">
		                        ${nodes.map(n => `
		                            <div style="display:flex;align-items:center;gap:12px;padding:6px 12px;background:rgba(255,255,255,0.03);border-radius:6px;">
		                                <span style="width:8px;height:8px;border-radius:50%;background:${n.is_healthy ? '#28c840' : '#6a6a7a'};"></span>
		                                <span style="flex:1;font-weight:500;">${escapeHtml(n.hostname)}</span>
		                                <span style="font-size:12px;color:#6a7f9a;">${escapeHtml(n.role)}</span>
		                                <span style="font-size:12px;color:#4a8aff;">${n.vram_total_mb ? (n.vram_total_mb / 1024).toFixed(0) + ' GB' : '—'}</span>
		                                <span style="font-size:12px;color:${n.model_cached ? '#28c840' : '#6a7f9a'};">
		                                    ${n.model_cached ? '✓ cached' : '✗ not cached'}
		                                </span>
		                            </div>
		                        `).join('')}
		                    </div>
		                `}
		            `;
		        }
		    }
		}

		async function relaunchCluster() {
		    if (!confirm('Relaunch the RPC cluster?\n\nThe master container will be recreated with the current layer assignment. In-flight requests will be interrupted.')) return;
		    showToast('Relaunching RPC cluster...', 'info');
		    try {
		        const res = await window.api.relaunchCluster({ cluster_id: 1 });
		        if (res.success) {
		            showToast('Cluster relaunched successfully.', 'success');
		            await refreshCluster();
		        } else {
		            showToast(`Relaunch failed: ${res.data?.error || res.error || res.status}`, 'error');
		        }
		    } catch (e) {
		        showToast(`Relaunch failed: ${e.message}`, 'error');
		    }
		}
		window.refreshCluster = refreshCluster;
        window.relaunchCluster = relaunchCluster;



        // ─── Routing ───
        views.routing = function() {
		    const container = document.createElement('div');

		    const header = document.createElement('div');
		    header.className = 'header-actions';
		    header.innerHTML = `
		        <div>
		            <h2>🧭 Routing & Failover</h2>
		            <p style="font-size:13px;color:#8a9bb5;margin-top:4px;">
		                Track selection and failover events from the LangGraph supervisor.
		            </p>
		        </div>
		        <div class="actions">
		            <button class="btn btn-secondary" data-action="refreshRouting">🔄 Refresh</button>
		        </div>
		    `;
		    container.appendChild(header);

		    // Active track indicator
		    const activeCard = document.createElement('div');
		    activeCard.className = 'card';
		    activeCard.id = 'routing-active';
		    activeCard.innerHTML = `<p style="color:#6a7f9a;">Loading active track...</p>`;
		    container.appendChild(activeCard);

		    // Failover policy card
		    const policyCard = document.createElement('div');
		    policyCard.className = 'card';
		    policyCard.id = 'routing-policy';
		    policyCard.style.marginTop = '16px';
		    policyCard.innerHTML = `<p style="color:#6a7f9a;">Loading policy...</p>`;
		    container.appendChild(policyCard);

		    // Event timeline
		    const eventsCard = document.createElement('div');
		    eventsCard.className = 'card';
		    eventsCard.id = 'routing-events';
		    eventsCard.style.marginTop = '16px';
		    eventsCard.innerHTML = `<p style="color:#6a7f9a;">Loading events...</p>`;
		    container.appendChild(eventsCard);

		    setTimeout(refreshRouting, 50);

		    return container;
		};

		async function refreshRouting() {
		    // Active track
		    try {
		        const active = await window.api.getActiveTrack();
		        const el = document.getElementById('routing-active');
		        if (el) {
		            if (!active.success || !active.track) {
		                el.innerHTML = `
		                    <h4 style="margin-bottom:8px;">🎯 Active Inference Track</h4>
		                    <p style="color:#6a7f9a;">No requests processed yet. Send a message in the Chat tab to populate this.</p>
		                `;
		            } else {
		                const track = active.track;
		                const colors = {
		                    'dynamo': '#28c840',
		                    'rpc': '#4a8aff',
		                    'local': '#ffbd2e',
		                    'remote': '#a78bfa',
		                    'remote_marketplace': '#a78bfa',
		                    'remote_external': '#ff5f57',
		                    'cluster_recovering': '#ff5f57',
		                };
		                const icons = {
		                    'dynamo': '⚡',
		                    'rpc': '🔗',
		                    'local': '💻',
		                    'remote': '☁️',
		                    'remote_marketplace': '🌍',
		                    'remote_external': '🔌',
		                    'cluster_recovering': '⏳',
		                };
		                el.innerHTML = `
		                    <h4 style="margin-bottom:12px;">🎯 Active Inference Track</h4>
		                    <div style="font-size:24px;font-weight:700;color:${colors[track] || '#fff'};">
		                        ${icons[track] || '→'} ${escapeHtml(track)}
		                    </div>
		                    <div style="font-size:13px;color:#8a9bb5;margin-top:8px;">
		                        ${escapeHtml(active.event?.detail || '')}
		                    </div>
		                    <div style="font-size:11px;color:#6a7f9a;margin-top:4px;">
		                        Last event: ${escapeHtml(active.event?.ts || '')}
		                    </div>
		                `;
		            }
		        }
		    } catch (e) {
		        console.error('getActiveTrack failed:', e);
		    }

		    // Failover policy from cluster state
		    try {
		        const cluster = await window.api.getClusterState(1);
		        const el = document.getElementById('routing-policy');
		        if (el && !cluster.success) {
		            el.innerHTML = `<p style="color:#6a7f9a;">The failover policy needs a Coordinator (${escapeHtml(cluster.error || 'not reachable')}).</p>`;
		        } else if (el) {
		            const c = cluster.data.cluster;
		            const policy = [
		                { tier: 1, name: 'Warm Spare',           enabled: true,  note: 'Automatic when a spare is available' },
		                { tier: 2, name: 'Dynamo Fallback',      enabled: c.allow_dynamo_fallback,        note: 'Route to the data-centre tier (vLLM on V100 / Blackwell)' },
		                { tier: 3, name: 'Partial RPC',          enabled: c.allow_rpc_partial_fallback,   note: 'Rebuild with fewer workers' },
		                { tier: 4, name: 'GPU Marketplace',      enabled: c.allow_marketplace_fallback,   note: 'Rent same-model compute' },
		                { tier: 5, name: 'External API',         enabled: c.allow_external_api_fallback,  note: 'OpenAI / Anthropic — leaves the network' },
		                { tier: 6, name: 'Fail Loud (HTTP 503)', enabled: true,                            note: 'Always on. Never silently downgrades.' },
		            ];
		            el.innerHTML = `
		                <h4 style="margin-bottom:12px;">🛡️ Failover Policy</h4>
		                <table style="width:100%;border-collapse:collapse;font-size:13px;">
		                    <thead>
		                        <tr style="border-bottom:1px solid rgba(255,255,255,0.1);text-align:left;">
		                            <th style="padding:6px 12px;">Tier</th>
		                            <th style="padding:6px 12px;">Name</th>
		                            <th style="padding:6px 12px;">Status</th>
		                            <th style="padding:6px 12px;">Notes</th>
		                        </tr>
		                    </thead>
		                    <tbody>
		                        ${policy.map(p => `
		                            <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
		                                <td style="padding:6px 12px;font-weight:600;">${escapeHtml(p.tier)}</td>
		                                <td style="padding:6px 12px;">${escapeHtml(p.name)}</td>
		                                <td style="padding:6px 12px;">
		                                    <span style="display:inline-block;padding:2px 10px;border-radius:10px;font-size:11px;
		                                        background:${p.enabled ? 'rgba(40,200,64,0.15)' : 'rgba(106,106,122,0.2)'};
		                                        color:${p.enabled ? '#28c840' : '#6a6a7a'};">
		                                        ${p.enabled ? '✓ enabled' : '✗ disabled'}
		                                    </span>
		                                </td>
		                                <td style="padding:6px 12px;color:#8a9bb5;">${escapeHtml(p.note)}</td>
		                            </tr>
		                        `).join('')}
		                    </tbody>
		                </table>
		            `;
		        }
		    } catch (e) {
		        console.error('Failed to load policy:', e);
		        const el = document.getElementById('routing-policy');
		        if (el) el.innerHTML = `<p style="color:#6a7f9a;">Could not load the failover policy.</p>`;
		    }

		    // Events timeline
		    try {
		        const ev = await window.api.getRoutingEvents(100);
		        const el = document.getElementById('routing-events');
		        if (el) {
		            const events = (ev.events || []).slice().reverse();
		            if (events.length === 0) {
		                el.innerHTML = `
		                    <h4 style="margin-bottom:8px;">📜 Recent Routing Events</h4>
		                    <p style="color:#6a7f9a;">No events recorded. Send a message in the Chat tab to see live decisions.</p>
		                `;
		            } else {
		                const colorFor = (e) => ({
		                    'selected': '#4a8aff',
		                    'pinned': '#4a8aff',
		                    'failover_tier2': '#28c840',
		                    'failover_tier3': '#ffbd2e',
		                    'failover_tier4': '#a78bfa',
		                    'failover_tier5': '#ff5f57',
		                    'failover_tier6': '#ff5f57',
		                    'preflight_ok': '#28c840',
		                    'preflight_fail': '#ffbd2e',
		                }[e] || '#8a9bb5');

		                el.innerHTML = `
		                    <h4 style="margin-bottom:12px;">📜 Recent Routing Events
		                        <span style="font-size:12px;color:#6a7f9a;font-weight:400;">(${events.length})</span>
		                    </h4>
		                    <div style="max-height:500px;overflow-y:auto;font-family:monospace;font-size:12px;">
		                        ${events.map(e => `
		                            <div style="display:grid;grid-template-columns:180px 180px 1fr;gap:12px;
		                                        padding:6px 8px;border-bottom:1px solid rgba(255,255,255,0.04);">
		                                <span style="color:#6a6a7a;">${escapeHtml(e.ts)}</span>
		                                <span style="color:${escapeHtml(colorFor(e.event))};font-weight:600;">${escapeHtml(e.event)}</span>
		                                <span style="color:#b0b0c0;">${escapeHtml(e.track || '')} ${e.detail ? '— ' + escapeHtml(e.detail) : ''}</span>
		                            </div>
		                        `).join('')}
		                    </div>
		                `;
		            }
		        }
		    } catch (e) {
		        console.error('getRoutingEvents failed:', e);
		    }
		}
        window.refreshRouting = refreshRouting;

        // ═══════════════════════════════════════════════════════════════════════════
		// TOKENS VIEW — Coordinator enrolment tokens (#337)
		// ═══════════════════════════════════════════════════════════════════════════
		// An enrolment token lets one NODE (a GPU worker, or an inference NODE)
		// join this Coordinator, once, before it expires. The main process makes
		// every call with the service key (enrolment-tokens.js); this page never
		// sees the key.
		//
		//   - The list shows the open tokens, or with "Show used, expired and
		//     revoked" every one, newest first. An open one can be revoked.
		//   - "Create token" asks for the role and how long it can be used. The
		//     new token is shown once, with Copy and "Save to file". The file is
		//     chosen and written by the main process, which is asked by the
		//     token's id, so the token is never sent back from this page.
		//   - Closing the window forgets the token in the main process too.
		// ═══════════════════════════════════════════════════════════════════════════

		const TOKEN_ROLES = { rpc_worker: 'GPU worker', inference_server: 'Inference NODE' };
		const TOKEN_STATES = { open: 'open', used: 'used', expired: 'expired', revoked: 'revoked' };
		let tokensShowClosed = false;

		views.tokens = function() {
		    const container = document.createElement('div');
		    container.innerHTML = `
		        <div class="header-actions">
		            <h2>🔑 Enrolment tokens</h2>
		            <div class="actions">
		                <button class="btn btn-primary" id="btn-create-token">➕ Create token</button>
		                <button class="btn btn-secondary" id="btn-tokens-refresh">🔄 Refresh</button>
		            </div>
		        </div>
		        <label class="tokens-closed-toggle">
		            <input type="checkbox" id="tokens-show-closed" ${tokensShowClosed ? 'checked' : ''} />
		            Show used, expired and revoked tokens
		        </label>
		        <div id="tokens-content">
		            <div class="empty-state">
		                <div class="icon">⏳</div>
		                <h3>Loading tokens…</h3>
		            </div>
		        </div>
		    `;

		    setTimeout(() => {
		        document.getElementById('btn-tokens-refresh')?.addEventListener('click', () => refreshTokens());
		        document.getElementById('btn-create-token')?.addEventListener('click', () => showCreateTokenModal());
		        document.getElementById('tokens-show-closed')?.addEventListener('change', (e) => {
		            tokensShowClosed = Boolean(e.currentTarget.checked);
		            refreshTokens();
		        });
		        refreshTokens();
		    }, 0);

		    return container;
        };

		function tokenTime(iso) {
		    if (!iso) return '—';
		    const d = new Date(iso);
		    return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString();
		}

		async function refreshTokens() {
		    const content = document.getElementById('tokens-content');
		    if (!content) return;

		    const result = await window.api.listTokens({ includeClosed: tokensShowClosed });
		    if (!result || !result.success) {
		        content.innerHTML = `
		            <div class="empty-state">
		                <div class="icon">⚠️</div>
		                <h3>Tokens unavailable</h3>
		                <p>${escapeHtml(result?.error || 'The Coordinator did not answer.')}</p>
		            </div>
		        `;
		        return;
		    }

		    const tokens = result.tokens || [];

		    content.innerHTML = `
		        <div class="card">
		            <p class="token-help">
		                An enrolment token lets <strong>one</strong> NODE join this Coordinator, once, before it expires.
		                It is shown <strong>once</strong>, when you create it: the Coordinator keeps only a hash, so it
		                can't be shown again. On a GPU worker, save it in a file only you can read and run
		                <code>sudo bash scripts/install-spoke.sh --coordinator=ADDRESS --token-file=FILE</code>.
		                Revoke a token you no longer need, or one that was sent to the wrong place.
		            </p>
		            ${tokens.length === 0 ? `
		                <div class="empty-state token-empty">
		                    <div class="icon">🔑</div>
		                    <h3>${tokensShowClosed ? 'No tokens yet' : 'No open tokens'}</h3>
		                    <p>Click <strong>Create token</strong> above to let a new NODE join.</p>
		                </div>
		            ` : `
		                <table class="token-table">
		                    <thead>
		                        <tr>
		                            <th>Role</th>
		                            <th>State</th>
		                            <th>Created by</th>
		                            <th>Created</th>
		                            <th>Expires</th>
		                            <th>Used by</th>
		                            <th>Actions</th>
		                        </tr>
		                    </thead>
		                    <tbody>${tokens.map(t => {
		        const stateLabel = TOKEN_STATES[t.state] || 'unknown';
		        const usedBy = t.state === 'used' ? (t.used_by_node_key || '—')
		            : t.state === 'revoked' ? `revoked by ${t.revoked_by || '—'}` : '—';
		        return `
		            <tr>
		                <td>${escapeHtml(TOKEN_ROLES[t.role] || t.role || '—')}</td>
		                <td><span class="token-state ${stateLabel}">${escapeHtml(stateLabel)}</span></td>
		                <td>${escapeHtml(t.created_by || '—')}</td>
		                <td class="mono">${escapeHtml(tokenTime(t.created_at))}</td>
		                <td class="mono">${escapeHtml(tokenTime(t.expires_at))}</td>
		                <td class="mono">${escapeHtml(usedBy)}</td>
		                <td>
		                    ${t.state === 'open'
		                        ? `<button class="btn btn-secondary token-revoke-btn btn-revoke-token"
		                                   data-token-id="${escapeForInlineHandler(String(t.id))}">Revoke</button>`
		                        : '<span class="token-no-action">—</span>'}
		                </td>
		            </tr>
		        `;
		    }).join('')}</tbody>
		                </table>
		            `}
		        </div>
		    `;

		    attachDynamicListeners(content, {
		        '.btn-revoke-token': (el) => {
		            const id = Number(el.dataset.tokenId);
		            if (!Number.isSafeInteger(id) || id <= 0) return;
		            if (!confirm('Revoke this token? A NODE that has not joined yet can no longer use it.')) return;
		            revokeTokenUI(id);
		        },
		    });
        }

		async function revokeTokenUI(tokenId) {
		    showToast('⏳ Revoking token…', 'info');
		    const result = await window.api.revokeToken(tokenId);
		    if (result && result.success) {
		        showToast('✅ Token revoked', 'success');
		    } else {
		        showToast(`❌ ${result?.error || 'The token was not revoked.'}`, 'error');
		    }
		    refreshTokens();
		}

		function showCreateTokenModal() {
		    showModal(`
		        <h2 class="token-modal-title">🔑 Create an enrolment token</h2>
		        <div class="form-group token-field">
		            <label for="token-role">The NODE that joins with it</label>
		            <select id="token-role">${Object.entries(TOKEN_ROLES).map(([v, label]) => `<option value="${escapeHtml(v)}">${escapeHtml(label)}</option>`).join('')}</select>
		        </div>
		        <div class="form-group token-field">
		            <label for="token-ttl">It can be used for</label>
		            <select id="token-ttl">
		                <option value="3600">1 hour</option>
		                <option value="86400" selected>24 hours</option>
		                <option value="604800">7 days</option>
		            </select>
		        </div>
		        <div id="token-modal-result"></div>
		        <div class="token-modal-actions">
		            <button class="btn btn-primary" id="btn-token-submit">Create</button>
		            <button class="btn btn-secondary" data-action="closeModal">Close</button>
		        </div>
		    `);

		    document.getElementById('btn-token-submit')?.addEventListener('click', async () => {
		        const role = document.getElementById('token-role')?.value || 'rpc_worker';
		        const ttlSeconds = Number(document.getElementById('token-ttl')?.value || 86400);
		        const submitBtn = document.getElementById('btn-token-submit');
		        submitBtn.disabled = true;
		        submitBtn.textContent = '⏳ Creating…';

		        const result = await window.api.createToken({ role, ttlSeconds });
		        const resultBox = document.getElementById('token-modal-result');
		        if (!resultBox) return;

		        if (!(result && result.success && result.token)) {
		            submitBtn.disabled = false;
		            submitBtn.textContent = 'Create';
		            resultBox.innerHTML = `<div class="token-error">❌ ${escapeHtml(result?.error || 'The token was not created.')}</div>`;
		            return;
		        }
		        // One token per window: the button stays off, so a second token
		        // can't replace the first before it is saved.
		        submitBtn.textContent = 'Created';
		        const tokenId = result.id;
		        // Closing the window removes the token from the page and from
		        // the main process's memory.
		        setModalCloseHook(() => {
		            const box = document.getElementById('token-modal-result');
		            if (box) box.innerHTML = '';
		            window.api.forgetEnrolmentToken(tokenId);
		        });

		        const remote = result.kind === 'join';
		        resultBox.innerHTML = `
		            <div class="token-created">
		                <div class="token-created-note">
		                    ✅ Token created. Copy it or save it to a file now: it is not shown again.
		                </div>
		                <div class="token-plaintext-box" id="token-plaintext">${escapeHtml(result.token)}</div>
		                <div class="token-modal-actions">
		                    <button class="btn btn-primary" id="btn-copy-token">📋 Copy</button>
		                    <button class="btn btn-primary" id="btn-save-token">💾 Save to file</button>
		                </div>
		                ${remote ? (result.ca_pin ? `
		                    <p class="token-pin">
		                        Coordinator fingerprint: <code>${escapeHtml(result.ca_pin)}</code><br>
		                        The NODE prints the fingerprint when it joins. Check that the two match.
		                    </p>` : '') : `
		                    <p class="token-warning">
		                        ⚠️ This Coordinator has no NODE TLS address set up, so this token works only for a
		                        NODE on this computer. A NODE on another computer needs a join token: set up the
		                        NODE TLS address first.
		                    </p>`}
		                <p class="token-help">Expires: ${escapeHtml(tokenTime(result.expires_at))}</p>
		            </div>
		        `;
		        document.getElementById('btn-copy-token')?.addEventListener('click', () => {
		            const text = document.getElementById('token-plaintext')?.textContent || '';
		            navigator.clipboard.writeText(text).then(() => showToast('Token copied', 'success'));
		        });
		        document.getElementById('btn-save-token')?.addEventListener('click', async () => {
		            const saved = await window.api.saveEnrolmentToken(tokenId);
		            if (saved && saved.success) showToast('✅ Token saved to a file only you can read', 'success');
		            else if (!(saved && saved.canceled)) showToast(`❌ ${saved?.error || 'The token was not saved.'}`, 'error');
		        });
		        refreshTokens();
		    });
        }

		window.refreshTokens = refreshTokens;

        // ─── Settings ───
        views.settings = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">⚙️ Settings</h2>
                <div class="card" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Welcome</h4>
                    <button class="btn btn-secondary" data-action="showWelcome">Run the welcome again</button>
                    <div class="helper-text">Checks this computer and recommends a model again.</div>
                </div>
                <div class="card" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Model search</h4>
                    <label style="display:flex;align-items:center;gap:8px;color:#b0b0c0;font-size:13px;">
                        <input type="checkbox" id="settings-model-search" checked /> Search Hugging Face for models in Models
                    </label>
                    <div class="helper-text">When on, your search words are sent to Hugging Face. When off, nothing is sent; the built-in catalogue still works.</div>
                </div>
                <div class="card" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Model downloads</h4>
                    <label for="settings-download-site" style="color:#b0b0c0;font-size:13px;">Download from</label>
                    <select id="settings-download-site" style="width:100%;padding:10px 14px;margin:6px 0 10px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);border-radius:8px;color:#e8e8e8;font-size:14px;outline:none;">
                        <option value="huggingface">${escapeHtml(DownloadSites.siteLabel('huggingface'))}</option>
                        <option value="modelscope">${escapeHtml(DownloadSites.siteLabel('modelscope'))}</option>
                    </select>
                    <label style="display:flex;align-items:center;gap:8px;color:#b0b0c0;font-size:13px;">
                        <input type="checkbox" id="settings-download-fallback" /> If a download fails, try the other site automatically
                    </label>
                    <div class="helper-text">Every model is checked against the same SHA-256, whichever site it comes from. A site sees this computer's internet address and which model it downloads; the country is where the company that runs the site is based. With the automatic retry off, the other site is used only when you click "Try".</div>
                </div>
                <div class="card" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Screens</h4>
                    <select id="settings-view-level" style="width:100%;padding:10px 14px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);border-radius:8px;color:#e8e8e8;font-size:14px;outline:none;">
                        <option value="simple">Simple: chat and models on this computer</option>
                        <option value="advanced">Advanced: every screen (Coordinator, network, operations)</option>
                    </select>
                    <div class="helper-text">Simple hides screens; it turns nothing off. You can switch at any time.</div>
                </div>
                <div class="card advanced-only" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Enterprise Backend</h4>
                    <select id="settings-enterprise-backend" style="width:100%;padding:10px 14px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);border-radius:8px;color:#e8e8e8;font-size:14px;outline:none;">
                        <option value="odoo">🔷 Odoo</option>
                        <option value="salesforce">☁️ Salesforce</option>
                        <option value="sap">💼 SAP</option>
                        <option value="oracle">🟠 Oracle</option>
                    </select>
                    <div class="helper-text">Select the enterprise backend to use for data storage and authentication.</div>
                </div>
                <div class="card advanced-only" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Proxy URL</h4>
                    <div style="display:flex;gap:8px;">
                        <input type="text" id="settings-server-url" placeholder="http://localhost:8080" style="flex:1;padding:8px 12px;background:#1a2636;border:1px solid #1e2a3a;border-radius:6px;color:#e0e6ed;">
                        <button class="btn btn-primary" data-action="saveSettings">Save</button>
                    </div>
                </div>
                <div class="card advanced-only" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Tenant Type</h4>
                    <p style="font-size:13px;color:#8a9bb5;">${escapeHtml(state.featureFlags?.tenantType || 'enterprise')}</p>
                    <p style="font-size:12px;color:#6a7f9a;">Controls runtime isolation (enterprise, freelancer, home)</p>
                </div>
                <div class="card" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Updates</h4>
                    <div id="settings-update-mode" style="font-size:13px;color:#b0b0c0;">Checking…</div>
                    <div id="settings-update-state" style="font-size:13px;color:#8a9bb5;margin-top:6px;"></div>
                    <button class="btn btn-primary" id="settings-update-restart" style="display:none;margin-top:8px;">Restart now</button>
                    <div class="helper-text">Updates download by themselves and install the next time NETTRADES closes or restarts. Only an administrator can turn them off.</div>
                </div>
                <div class="card" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Advanced: model size check</h4>
                    <label style="display:flex;align-items:center;gap:8px;color:#b0b0c0;font-size:13px;">
                        <input type="checkbox" id="settings-allow-oversized-models" /> Allow models that may not fit (I know what I am doing)
                    </label>
                    <div class="helper-text">Off by default. When on, a model larger than the free GPU memory can still be started; it may run out of memory or swap.</div>
                </div>
                <div class="card advanced-only">
                    <h4 style="margin-bottom:8px;">Node Discovery</h4>
                    <label style="display:flex;align-items:center;gap:8px;color:#b0b0c0;font-size:13px;">
                        <input type="checkbox" id="settings-node-discovery" checked /> Enable mDNS discovery
                    </label>
                </div>
                <div class="card advanced-only" style="margin-bottom:16px;">
                    <h4 style="margin-bottom:8px;">Hub Endpoints</h4>
                    <div class="form-group">
                        <label>Dynamo / vLLM base URL</label>
                        <input type="text" id="settings-dynamo-url" placeholder="http://192.168.28.10:8001/v1">
                    </div>
                    <div class="form-group">
                        <label>LangGraph base URL</label>
                        <input type="text" id="settings-langgraph-url" placeholder="http://192.168.28.10:8000">
                    </div>
                    <div class="form-group">
                        <label>Odoo base URL</label>
                        <input type="text" id="settings-odoo-url" placeholder="http://192.168.28.10:8069">
                    </div>
                    <button class="btn btn-primary" data-action="saveHubSettings">Save Hub Config</button>
                </div>
            `;
            // Model search (#308): saved as soon as it changes.
            setTimeout(async () => {
                const box = document.getElementById('settings-model-search');
                if (!box || !window.api.hfSearchSettingsGet) return;
                try {
                    const cur = await window.api.hfSearchSettingsGet();
                    box.checked = !(cur && cur.enabled === false);
                } catch (_) { /* leave the default */ }
                box.addEventListener('change', async () => {
                    const r = await window.api.hfSearchSettingsSet(box.checked);
                    if (r && r.success) {
                        showToast(box.checked ? 'Model search on Hugging Face is on' : 'Model search is off: nothing is sent to Hugging Face', 'info');
                    } else {
                        box.checked = !box.checked;
                        showToast(`❌ ${r && r.error ? r.error : 'Could not save the setting'}`, 'error');
                    }
                });
            }, 0);
            // Model downloads (#313): saved as soon as either changes.
            setTimeout(async () => {
                const site = document.getElementById('settings-download-site');
                const fallback = document.getElementById('settings-download-fallback');
                if (!site || !fallback || !window.api.downloadSitesGet) return;
                downloadPrefsCache = null;
                const cur = await downloadPrefs();
                site.value = cur.preferred;
                fallback.checked = cur.autoFallback;
                const save = async () => {
                    const prefs = { preferred: site.value, autoFallback: fallback.checked };
                    let r;
                    try { r = await window.api.downloadSitesSet(prefs); } catch (e) { r = { success: false, error: e.message }; }
                    if (r && r.success) {
                        downloadPrefsCache = DownloadSites.normalisePrefs(r);
                        showToast(`Models download from ${siteLabel(r.preferred)} first; automatic retry ${r.autoFallback ? 'on' : 'off'}`, 'info');
                    } else {
                        const back = downloadPrefsCache || DownloadSites.DEFAULTS;
                        site.value = back.preferred;
                        fallback.checked = back.autoFallback;
                        showToast(`❌ ${r && r.error ? r.error : 'Could not save the setting'}`, 'error');
                    }
                };
                site.addEventListener('change', save);
                fallback.addEventListener('change', save);
            }, 0);
            // Updates (ADR-041): the state, and Restart now when one is ready.
            setTimeout(() => {
                refreshUpdateState();
                const btn = document.getElementById('settings-update-restart');
                if (btn) btn.addEventListener('click', restartForUpdate);
            }, 0);
            // Screens (#300): saved as soon as it changes.
            setTimeout(() => {
                const select = document.getElementById('settings-view-level');
                if (!select) return;
                select.value = state.viewLevel;
                select.addEventListener('change', () => setViewLevel(select.value));
            }, 0);
            // Model-size override (issue #28): saved as soon as it changes.
            setTimeout(async () => {
                const box = document.getElementById('settings-allow-oversized-models');
                if (!box || !window.api.nodeAdmissionSettingsGet) return;
                try {
                    const cur = await window.api.nodeAdmissionSettingsGet();
                    box.checked = !!(cur && cur.allowOversizedModels);
                } catch (_) { /* leave it off */ }
                box.addEventListener('change', async () => {
                    const r = await window.api.nodeAdmissionSettingsSet({ allowOversizedModels: box.checked });
                    if (r && r.success) {
                        showToast(box.checked ? '⚠️ Models that may not fit can now be started' : '✅ Model size check enforced', box.checked ? 'warning' : 'success');
                    } else {
                        box.checked = !box.checked;
                        showToast(`❌ ${r && r.error ? r.error : 'Could not save the setting'}`, 'error');
                    }
                });
            }, 0);
            return container;
        };

        // ─── About ───
        views.about = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div style="text-align:center;padding:40px 0;">
                    <span style="font-size:80px;">🧠</span>
                    <h1 style="font-size:32px;font-weight:700;margin-top:16px;background:linear-gradient(135deg,#fff 0%,#4a8aff 100%);-webkit-background-clip:text;-webkit-text-fill-color:transparent;">NETTRADES</h1>
                    <div style="font-size:16px;color:#6a6a7a;margin-top:4px;">Sovereign AI Platform</div>
                    <div style="font-size:14px;color:#4a4a5a;margin-top:4px;">Version ${state.version}</div>
                    <div style="margin-top:24px;max-width:400px;margin-left:auto;margin-right:auto;color:#8a8a9a;font-size:14px;line-height:1.6;">
                        <p>Build your Sovereign AI Infrastructure using your spare GPU capacity.</p>
                        <p style="margin-top:8px;">🔒 Your data never leaves your network.</p>
                        <p>🚀 Deploy in minutes, not months.</p>
                        <p>📜 Source-available: you can read and audit the code.</p>
                    </div>
                    <div style="margin-top:24px;display:flex;gap:12px;justify-content:center;flex-wrap:wrap;">
                        <button class="btn btn-secondary" data-action="api.openExternal" data-arg="https://github.com/nettrades/nettrades-platform">GitHub</button>
                        <button class="btn btn-secondary" data-action="api.openExternal" data-arg="https://nettrades.ai">Website</button>
                        <button class="btn btn-secondary" data-action="api.openExternal" data-arg="https://docs.nettrades.ai">Documentation</button>
                    </div>
                    <div style="margin-top:32px;font-size:12px;color:#3a3a4a;">
                        © 2026 NETTRADES. All rights reserved. NETTRADES Source-Available License 1.0 or NETTRADES Commercial License.
                    </div>
                </div>
            `;
            return container;
        };

        // ─── Containers ───
        views.containers = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="header-actions">
                    <h2>🐳 Container Management</h2>
                    <div class="actions">
                        <button class="btn btn-primary" data-action="startAllContainers">▶️ Start All</button>
                        <button class="btn btn-secondary" data-action="stopAllContainers">⏹️ Stop All</button>
                        <button class="btn btn-secondary" data-action="restartAllContainers">🔄 Restart All</button>
                        <button class="btn btn-secondary" data-action="refreshContainers">🔄 Refresh</button>
                    </div>
                </div>
                <div id="containers-list" class="containers-grid">
                    ${state.containers.length === 0 ? `
                        <div class="empty-state" style="grid-column:1/-1;">
                            <div class="icon">🐳</div>
                            <h3>No containers</h3>
                            <p>Loading containers...</p>
                        </div>
                    ` : `
                        ${state.containers.map(c => `
                            <div class="container-card">
                                <div class="container-age">${escapeHtml(c.Age || 'unknown')}</div>
                                <div class="container-name">
                                    ${escapeHtml(c.Names ? c.Names.replace(/^\//, '') : c.Name || 'Container')}
                                    <span class="container-status ${c.State === 'running' ? 'running' : 'exited'}">${escapeHtml(c.State || 'unknown')}</span>
                                </div>
                                <div class="container-image">📦 ${escapeHtml(c.Image || 'unknown')}</div>
                                <div class="container-details">${escapeHtml(c.Status || '')}</div>
                                ${c.Ports ? `<div class="container-ports">🔌 ${escapeHtml(c.Ports)}</div>` : ''}
                                ${c.Health && c.Health !== 'none' ? `<div class="container-health ${escapeHtml(c.Health)}">❤️ ${escapeHtml(c.Health)}</div>` : ''}
                                <div class="container-actions">
                                    ${c.State === 'running' ?
                                        `<button class="btn-stop" data-action="stopContainer" data-arg="${escapeHtml(c.Id)}">⏹ Stop</button>` :
                                        `<button class="btn-start" data-action="startContainer" data-arg="${escapeHtml(c.Id)}">▶️ Start</button>`
                                    }
                                    <button class="btn-restart" data-action="restartContainer" data-arg="${escapeHtml(c.Id)}">🔄 Restart</button>
                                    <button class="btn-logs" data-action="viewContainerLogs" data-arg="${escapeHtml(c.Id)}">📄 Logs</button>
                                </div>
                            </div>
                        `).join('')}
                    `}
                </div>
            `;
            return container;
        };

        // ─── Training ───
        views.training = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">📚 Training</h2>
                <div class="card">
                    <h4 style="margin-bottom:8px;">Start a Training Job</h4>
                    <div class="form-group">
                        <label>Model to fine-tune</label>
                        <select id="train-model" style="width:100%;padding:8px 12px;background:#1a2636;border:1px solid #1e2a3a;border-radius:6px;color:#e0e6ed;">
                            ${state.models.map(m => `<option value="${escapeHtml(m.name)}">${escapeHtml(m.name)}</option>`).join('')}
                        </select>
                    </div>
                    <div class="form-group">
                        <label>Dataset</label>
                        <input type="text" id="train-dataset" placeholder="Path to dataset or 'good-answers'" style="width:100%;padding:8px 12px;background:#1a2636;border:1px solid #1e2a3a;border-radius:6px;color:#e0e6ed;">
                    </div>
                    <div class="form-group">
                        <label>Method</label>
                        <select id="train-method" style="width:100%;padding:8px 12px;background:#1a2636;border:1px solid #1e2a3a;border-radius:6px;color:#e0e6ed;">
                            <option value="unsloth">Unsloth (LoRA)</option>
                            <option value="axolotl">Axolotl</option>
                            <option value="full">Full Fine-Tuning</option>
                        </select>
                    </div>
                    <button class="btn btn-primary" data-action="startTraining">🚀 Start Training</button>
                </div>
                <div class="card" style="margin-top:16px;">
                    <h4 style="margin-bottom:8px;">Recent Training Jobs</h4>
                    ${state.jobs.filter(j => j.type === 'training').length === 0 ? '<p style="color:#6a7f9a;">No training jobs</p>' :
                        state.jobs.filter(j => j.type === 'training').map(j => `
                            <div class="model-item" style="margin-bottom:4px;padding:8px 12px;">
                                <span>${escapeHtml(j.model || 'Unknown')}</span>
                                <span style="font-size:12px;color:#6a7f9a;">${escapeHtml(j.status)}</span>
                            </div>
                        `).join('')
                    }
                </div>
            `;
            return container;
        };

        // ─── Marketplace ───
        views.marketplace = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">🏪 GPU Marketplace</h2>
                <div class="card">
                    <p style="color:#6a7f9a;">Buy and sell GPU compute on the NETTRADES network.</p>
                    <p style="font-size:13px;color:#8a9bb5;margin-top:8px;">🔒 Secure • 💰 Pay-per-use • 🌐 Global</p>
                </div>
                <div style="margin-top:16px;display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;">
                    ${state.gpuNodes.filter(n => n.status === 'available').map(n => `
                        <div class="card">
                            <h4>${escapeHtml(n.name || 'GPU Node')}</h4>
                            <p style="font-size:13px;color:#8a9bb5;">${escapeHtml(n.gpu_model || 'Unknown')} • ${escapeHtml(n.vram_gb || '?')} GB</p>
                            <p style="font-size:16px;font-weight:600;color:#00d4ff;">$${escapeHtml(n.price_per_hour || '0')}/hr</p>
                            <button class="btn btn-primary btn-block" style="margin-top:8px;" data-action="bookGPU" data-arg="${escapeHtml(n.id)}">Rent Now</button>
                        </div>
                    `).join('')}
                    ${state.gpuNodes.filter(n => n.status === 'available').length === 0 ? '<div class="empty-state" style="grid-column:1/-1;"><p>No GPU nodes available for booking.</p></div>' : ''}
                </div>
            `;
            return container;
        };

        // ─── Ask Someone ───
        views['ask-someone'] = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">🙋 Ask Someone</h2>
                <div class="card">
                    <p style="color:#8a9bb5;">Get help from AI experts and community members.</p>
                    <div style="margin-top:12px;display:flex;gap:8px;">
                        <input type="text" id="ask-question" placeholder="What do you need help with?" style="flex:1;padding:10px 14px;background:#1a2636;border:1px solid #1e2a3a;border-radius:6px;color:#e0e6ed;">
                        <button class="btn btn-primary" data-action="askQuestion">Ask</button>
                    </div>
                </div>
                <div class="card" style="margin-top:16px;">
                    <h4 style="margin-bottom:8px;">Recent Questions</h4>
                    <p style="color:#6a7f9a;">No questions yet. Be the first to ask!</p>
                </div>
            `;
            return container;
        };

        // ─── Good Answer ───
        views['good-answer'] = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">⭐ Good Answer</h2>
                <div class="card">
                    <p style="color:#8a9bb5;">Mark good answers to help train the AI.</p>
                    <p style="font-size:13px;color:#6a7f9a;margin-top:8px;">Your feedback helps improve the model for everyone.</p>
                    <div style="margin-top:12px;display:flex;gap:8px;">
                        <input type="text" id="good-answer-input" placeholder="Paste a good answer..." style="flex:1;padding:10px 14px;background:#1a2636;border:1px solid #1e2a3a;border-radius:6px;color:#e0e6ed;">
                        <button class="btn btn-primary" data-action="markGoodAnswer">⭐ Mark as Good</button>
                    </div>
                </div>
            `;
            return container;
        };

        // ─── Logs ───
        views.logs = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">📜 Logs</h2>
                <div class="card">
                    <div style="display:flex;justify-content:space-between;margin-bottom:8px;">
                        <span style="font-size:13px;color:#6a7f9a;">Installation Log</span>
                        <button class="btn btn-secondary" style="padding:2px 12px;font-size:12px;" data-action="refreshLogs">Refresh</button>
                    </div>
                    <pre id="log-output" style="background:#0a0e17;padding:12px;border-radius:4px;font-size:12px;color:#8a9bb5;max-height:400px;overflow-y:auto;font-family:monospace;">${escapeHtml(state.logs || 'No logs available')}</pre>
                </div>
            `;
            return container;
        };

        // ─── System Check ───
        views['system-check'] = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">✅ System Check</h2>
                <div class="card">
                    <h4 style="margin-bottom:8px;">System Status</h4>
                    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:13px;">
                        <div><span style="color:#6a7f9a;">Platform:</span> ${escapeHtml(state.platform?.platform || 'Unknown')}</div>
                        <div><span style="color:#6a7f9a;">Architecture:</span> ${escapeHtml(state.platform?.arch || 'Unknown')}</div>
                        <div><span style="color:#6a7f9a;">Hostname:</span> ${escapeHtml(state.platform?.hostname || 'Unknown')}</div>
                        <div><span style="color:#6a7f9a;">Backend:</span> ${escapeHtml(state.backend || 'Not configured')}</div>
                        <div><span style="color:#6a7f9a;">Proxy URL:</span> ${escapeHtml(state.proxyUrl || 'Not set')}</div>
                        <div><span style="color:#6a7f9a;">Setup:</span> ${state.isPlatformSetup ? '✅ Complete' : '❌ Not set up'}</div>
                    </div>
                </div>
                <button class="btn btn-primary" style="margin-top:16px;" data-action="runSystemCheck">🔍 Run Full System Check</button>
            `;
            return container;
        };

        // ─── Modules ───
        views.modules = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">🧩 Modules</h2>
                <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px;">
                    ${[
                        { id: 'core', name: 'Core Platform', status: 'installed' },
                        { id: 'gpu-inference', name: 'GPU Inference', status: 'available' },
                        { id: 'cpu-fallback', name: 'CPU Fallback', status: 'available' },
                        { id: 'ai-services', name: 'AI Services', status: 'available' },
                        { id: 'monitoring', name: 'Monitoring', status: 'available' },
                        { id: 'gpu-marketplace', name: 'GPU Marketplace', status: 'available' },
                        { id: 'bridge', name: 'Bridge Router', status: 'available' },
                        { id: 'node-agent', name: 'Node Agent', status: 'available' },
                    ].map(m => `
                        <div class="card" style="padding:16px;">
                            <h4 style="font-size:14px;">${escapeHtml(m.name)}</h4>
                            <p style="font-size:12px;color:${m.status === 'installed' ? '#00d4ff' : '#6a7f9a'};margin-top:4px;">${m.status === 'installed' ? '✅ Installed' : '📦 Available'}</p>
                            ${m.status === 'installed' ? '' : `<button class="btn btn-primary btn-block" style="margin-top:8px;font-size:12px;padding:4px;">Install</button>`}
                        </div>
                    `).join('')}
                </div>
            `;
            return container;
        };


        window.testBackupRemote = async function () {
            const el = document.getElementById('backup-remote-result');
            if (el) { el.textContent = 'Testing…'; el.style.color = '#8a9aab'; }
            const res = await window.api.backupTestRemote?.() ?? { ok: false, message: 'Not implemented' };
            if (el) {
                el.textContent = res.message || (res.ok ? 'Success' : 'Failed');
                el.style.color = res.ok ? '#28c840' : '#ff5f57';
            }
        };

        window.saveBackupConfig = async function () {
            const cfg = {
                repository: document.getElementById('backup-repository')?.value.trim() || '',
                schedule: document.getElementById('backup-schedule')?.value.trim() || '0 2 * * *',
            };
            const res = await window.api.backupConfigSave?.(cfg) ?? { success: false };
            showToast(res.success ? 'Saved' : 'Save failed', res.success ? 'success' : 'error');
        };

        window.runBackupRemote = async function () {
            const el = document.getElementById('backup-remote-result');
            if (el) { el.textContent = 'Running backup…'; el.style.color = '#8a9aab'; }
            const res = await window.api.backupRunRemote?.() ?? { success: false };
            if (el) {
                el.textContent = res.success ? 'Backup started. See install log.' : (res.error || 'Failed');
                el.style.color = res.success ? '#28c840' : '#ff5f57';
            }
        };

        // Load config when the backup view renders
        async function loadBackupConfig() {
            try {
                const cfg = await window.api.backupConfigGet?.();
                if (cfg) {
                    const r = document.getElementById('backup-repository');
                    const s = document.getElementById('backup-schedule');
                    if (r) r.value = cfg.repository || '';
                    if (s) s.value = cfg.schedule || '0 2 * * *';
                }
            } catch (e) { /* ignore */ }
        }

        // ─── Backup ───
        views.backup = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">💾 Backup & Restore</h2>
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;">
                    <div class="card">
                        <h4>📤 Backup</h4>
                        <p style="font-size:13px;color:#8a9bb5;margin:8px 0;">Create a full backup of all NETTRADES data.</p>
                        <button class="btn btn-primary btn-block" data-action="createBackup">💾 Create Backup</button>
                    </div>
                    <div class="card" style="grid-column:1/-1;">
                        <h4>☁️ Off-Host Backup (restic)</h4>
                        <p style="font-size:13px;color:#8a9aab;margin:8px 0 16px;">
                            Optional. Local backups always run. Leave repository empty to disable uploads.
                        </p>

                        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
                            <div>
                                <label style="display:block;font-size:12px;color:#8a9aab;margin-bottom:4px;">Repository URL</label>
                                <input type="text" id="backup-repository" placeholder="s3:... / sftp:... / /mnt/..."
                                       style="width:100%;padding:8px 12px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);border-radius:6px;color:#e8e8e8;font-size:13px;">
                            </div>
                            <div>
                                <label style="display:block;font-size:12px;color:#8a9aab;margin-bottom:4px;">Schedule (cron)</label>
                                <input type="text" id="backup-schedule" placeholder="0 2 * * *"
                                       style="width:100%;padding:8px 12px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);border-radius:6px;color:#e8e8e8;font-size:13px;">
                            </div>
                        </div>

                        <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;">
                            <button class="btn btn-primary" data-action="testBackupRemote">Test Connection</button>
                            <button class="btn btn-secondary" data-action="saveBackupConfig">Save</button>
                            <button class="btn btn-secondary" data-action="runBackupRemote">Backup Now (Remote)</button>
                            <button class="btn btn-outline" data-action="api.openExternal" data-arg="http://localhost:3002/admin">Open Web Admin</button>
                        </div>

                        <div id="backup-remote-result" style="margin-top:12px;font-size:13px;"></div>
                    </div>
                    <div class="card">
                        <h4>📥 Restore</h4>
                        <p style="font-size:13px;color:#8a9bb5;margin:8px 0;">Restore from a previous backup.</p>
                            <div class="form-group">
                                <label>Select Backup</label>
                                <select id="backup-select">
                                    <option value="">No backups found</option>
                                </select>
                            </div>
                            <button class="btn btn-warning btn-block" data-action="restoreBackup">↩️ Restore Selected</button>
                    </div>
                </div>
                <div style="margin-top:16px;">
                    <h4 style="font-size:16px;font-weight:600;margin-bottom:12px;">Available Backups</h4>
                    <div id="backup-list">
                        <div class="empty-state" style="padding:20px;">
                            <p>No backups found.</p>
                        </div>
                    </div>
                </div>
                <div id="backup-log" class="log-container" style="max-height:200px;margin-top:12px;">
                    <div class="log-line info">⏳ Ready</div>
                </div>
            `;
            return container;
        };

        // ─── Credentials ───
        views.credentials = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <h2 style="margin-bottom:20px;">🔑 Credentials</h2>
                <div class="card">
                    <p style="color:#6a7f9a;">Manage your NETTRADES credentials.</p>
                    <div style="margin-top:12px;">
                        <button class="btn btn-secondary" data-action="viewCredentials">View Credentials</button>
                        <button class="btn btn-danger" style="margin-left:8px;" data-action="regenerateCredentials">Regenerate All</button>
                    </div>
                    <p style="font-size:12px;color:#4a5f7a;margin-top:8px;">⚠️ Regenerating credentials will break running services.</p>
                </div>
            `;
            return container;
        };

        // ─── Deploy ───
        views.deploy = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="dashboard-header">
                    <div>
                        <h2>🚀 Deploy Platform</h2>
                        <div class="subtitle">One-click deployment with profile selection</div>
                    </div>
                </div>

                <!-- Mode Selection -->
                <div class="mode-selector">
                    <button class="mode-btn ${state.mode === 'hub' ? 'active' : ''}" data-mode="hub">
                        <span class="mode-icon">🌐</span> Hub (Full Stack)
                    </button>
                    <button class="mode-btn ${state.mode === 'spoke' ? 'active' : ''}" data-mode="spoke">
                        <span class="mode-icon">🔄</span> Spoke (Lightweight)
                    </button>
                    <button class="mode-btn ${state.mode === 'development' ? 'active' : ''}" data-mode="development">
                        <span class="mode-icon">🛠️</span> Development
                    </button>
                </div>

                <!-- SPOKE INPUTS — shown only when mode === 'spoke' -->
                <div id="spoke-config-panel" style="display:none;margin-bottom:16px;padding:16px;background:rgba(255,255,255,0.04);border-radius:12px;border:1px solid rgba(255,255,255,0.06);">
                    <h4 style="margin-bottom:12px;">🔄 GPU worker</h4>
                    <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
                        <div class="form-group">
                            <label for="spoke-hub-host">Coordinator address</label>
                            <input type="text" id="spoke-hub-host" placeholder="192.168.1.10 or https://coordinator.example.org:8443" />
                        </div>
                        <div class="form-group">
                            <label for="spoke-node-name">Name on the Coordinator (optional)</label>
                            <input type="text" id="spoke-node-name" placeholder="Defaults to the host name" />
                        </div>
                        <div class="form-group" style="grid-column:1 / -1;">
                            <label for="spoke-token">Enrolment token</label>
                            <textarea id="spoke-token" style="min-height:4.5em;width:100%;" spellcheck="false" autocomplete="off" placeholder="Paste the whole token (it starts with nte2.)"></textarea>
                        </div>
                    </div>
                    <p class="helper-text" style="margin-top:8px;">
                        On the Coordinator, run <code>./scripts/configure-hub-for-spokes.sh</code>: it writes a single-use token to a private file.
                        The token is passed to the installer on its standard input, never as an argument.
                    </p>
                </div>

                <div id="deploy-step-1">
                    <h3 style="margin-bottom:12px;">Step 1: Choose Your Deployment Type</h3>
                    <!-- =========================================================================
                         HARDWARE PROFILE PANEL
                         =========================================================================
                         Shows the detected hardware for this machine and the recommended
                         role. Populated by refreshHardwareProfile() in the script section.
                         Placed here (above the deployment cards) so the user sees their
                         machine's capabilities before choosing a deployment type.
                         ========================================================================= -->
                    <div class="card" id="hardware-profile-card" style="margin-bottom:16px;">
                        <div style="display:flex;justify-content:space-between;align-items:center;">
                            <h3 style="margin:0;">💻 Hardware Profile</h3>
                            <button class="btn btn-secondary" data-action="refreshHardwareProfile" style="padding:4px 12px;font-size:12px;">
                                🔄 Refresh
                            </button>
                        </div>
                        <div id="hardware-profile-content" style="margin-top:12px;">
                            <p style="color:#6a7f9a;">Click refresh to detect this machine's hardware capabilities.</p>
                        </div>
                    </div>
                    <div id="deployment-cards" class="deployment-cards"></div>
                    <div id="custom-phases" style="display:none;">
                        <h4 style="margin-top:16px;">Select Phases for Custom Deployment</h4>
                        <div id="phase-picker" class="phase-picker"></div>
                        <p style="font-size:12px;color:#6a6a7a;margin-top:8px;">⚠️ Phase 1 (venv) is mandatory and cannot be deselected.</p>
                    </div>
                    <div class="btn-group" style="display:flex;gap:12px;margin-top:16px;">
                        <button class="btn btn-primary" id="btn-deploy-next" disabled>Next →</button>
                    </div>
                </div>

                <div id="deploy-step-2" style="display:none;">
                    <h3 style="margin-bottom:12px;">Step 2: Select Optional Modules</h3>
                    <div class="module-options" style="margin:16px 0;padding:16px;background:rgba(255,255,255,0.04);border-radius:12px;border:1px solid rgba(255,255,255,0.06);">
                        <label style="display:block;padding:6px 0;font-size:14px;cursor:pointer;">
                            <input type="checkbox" name="module-finetune" value="finetune"> Fine‑Tuning (Unsloth/Axolotl)
                            <span style="display:block;font-size:12px;color:#6a6a7a;margin-left:24px;">Train and fine-tune models on your GPUs.</span>
                        </label>
                        <label style="display:block;padding:6px 0;font-size:14px;cursor:pointer;">
                            <input type="checkbox" name="module-grove" value="grove"> Grove Observability
                            <span style="display:block;font-size:12px;color:#6a6a7a;margin-left:24px;">Prometheus, Loki, Tempo monitoring stack.</span>
                        </label>
                        <label style="display:block;padding:6px 0;font-size:14px;cursor:pointer;">
                            <input type="checkbox" name="module-kai" value="kai"> KAI Scheduler
                            <span style="display:block;font-size:12px;color:#6a6a7a;margin-left:24px;">GPU scheduling for Kubernetes clusters.</span>
                        </label>
                        <label style="display:block;padding:6px 0;font-size:14px;cursor:pointer;">
                            <input type="checkbox" name="module-router" value="router"> Router Mode (Bridge Module)
                            <span style="display:block;font-size:12px;color:#6a6a7a;margin-left:24px;">Enable this node to route requests to other GPU nodes.</span>
                        </label>
                        <label style="display:block;padding:6px 0;font-size:14px;cursor:pointer;">
                            <input type="checkbox" name="module-cuvs" value="cuvs"> RAPIDS cuVS (GPU-Accelerated Vector Search)
                            <span style="display:block;font-size:12px;color:#6a6a7a;margin-left:24px;">Install cuVS for GPU-accelerated vector search. Requires NVIDIA GPU.</span>
                        </label>
                    </div>
                    <div style="margin:12px 0;">
                        <label style="font-size:14px;display:inline-flex;align-items:center;gap:8px;">
                            <input type="radio" name="env" value="development" checked> 🛠️ Development
                        </label>
                        <label style="font-size:14px;display:inline-flex;align-items:center;gap:8px;margin-left:16px;">
                            <input type="radio" name="env" value="production"> 🔒 Production
                        </label>
                    </div>
                    <div style="margin:8px 0;">
                        <label style="font-size:14px;display:inline-flex;align-items:center;gap:8px;">
                            <input type="text" id="domain-input" placeholder="Enter domain (e.g., ai.company.com)" style="display:none;padding:6px 12px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.1);border-radius:6px;color:#e8e8e8;width:260px;">
                        </label>
                    </div>
                    <div style="margin:8px 0;">
                        <label style="font-size:14px;display:inline-flex;align-items:center;gap:8px;margin-right:16px;">
                            <input type="checkbox" id="deploy-force"> ⚡ Force re-run
                        </label>
                        <label style="font-size:14px;display:inline-flex;align-items:center;gap:8px;margin-right:16px;">
                            <input type="checkbox" id="deploy-upgrade"> 🔄 Upgrade
                        </label>
                        <label style="font-size:14px;display:inline-flex;align-items:center;gap:8px;">
                            <input type="checkbox" id="deploy-auto" checked> 🤖 Auto
                        </label>
                    </div>
                    <div id="hardware-info" class="hardware-info"></div>
                    <h4 style="margin-top:16px;">Summary</h4>
                    <div id="config-summary" style="background:rgba(255,255,255,0.04);border-radius:12px;padding:16px 20px;margin:16px 0;border:1px solid rgba(255,255,255,0.06);">
                        <div class="config-row" style="padding:4px 0;font-size:14px;">
                            <strong>Profile:</strong> <span id="summary-profile">None selected</span>
                        </div>
                        <div class="config-row" style="padding:4px 0;font-size:14px;">
                            <strong>Phases:</strong> <span id="summary-phases">-</span>
                        </div>
                        <div class="config-row" style="padding:4px 0;font-size:14px;">
                            <strong>Environment:</strong> <span id="config-env">Development</span>
                        </div>
                        <div class="config-row" style="color:#6a6a7a;font-size:0.85rem;margin-top:0.5rem;">
                            Phase 1 (venv) is always included as it's required by all other phases.
                        </div>
                    </div>
                    <div style="display:flex;gap:12px;margin-top:16px;flex-wrap:wrap;">
                        <button class="btn btn-secondary" id="btn-deploy-back">← Back</button>
                        <button class="btn btn-primary" id="btn-deploy-start">🚀 Install</button>
                    </div>
                    <div class="tenant-section" style="margin-top:24px;border-top:1px solid rgba(255,255,255,0.05);padding-top:20px;">
                        <h3>Step 4: Tenant Configuration</h3>
                        <p class="subtitle">Select the type of tenant you are deploying. This determines runtime isolation and security settings.</p>
                        <div class="tenant-options">
                            <div class="tenant-option" data-type="enterprise">
                                <h3>🏢 Enterprise</h3>
                                <div class="desc">Full performance, trusted workload</div>
                                <ul>
                                    <li>Uses <code>runc</code> runtime for all services</li>
                                    <li>Maximum performance for production workloads</li>
                                    <li>Recommended for companies with trusted code</li>
                                </ul>
                                <button class="select-tenant" data-type="enterprise">Select</button>
                            </div>
                            <div class="tenant-option" data-type="freelancer">
                                <h3>💼 Freelancer</h3>
                                <div class="desc">gVisor isolation for untrusted code</div>
                                <ul>
                                    <li>Uses <code>runsc</code> (gVisor) for AI agents</li>
                                    <li>Isolates untrusted agent code from host</li>
                                    <li>Recommended for freelancers and contractors</li>
                                </ul>
                                <button class="select-tenant" data-type="freelancer">Select</button>
                            </div>
                            <div class="tenant-option" data-type="home">
                                <h3>🏠 Home User</h3>
                                <div class="desc">gVisor isolation for personal use</div>
                                <ul>
                                    <li>Uses <code>runsc</code> (gVisor) for AI agents</li>
                                    <li>Strong isolation for personal projects</li>
                                    <li>Recommended for home users and hobbyists</li>
                                </ul>
                                <button class="select-tenant" data-type="home">Select</button>
                            </div>
                        </div>
                        <div id="tenant-details" style="display:none;">
                            <div class="tenant-details">
                                <div class="selected-label">Selected Tenant: <strong id="selected-tenant-type"></strong></div>
                                <div class="selected-desc" id="selected-tenant-description"></div>
                                <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:16px;">
                                    <div class="form-group" style="margin-bottom:0;">
                                        <label for="tenant-name">Tenant Name</label>
                                        <input type="text" id="tenant-name" placeholder="My Company">
                                    </div>
                                    <div class="form-group" style="margin-bottom:0;">
                                        <label for="tenant-domain">Domain</label>
                                        <input type="text" id="tenant-domain" placeholder="ai.mycompany.com">
                                    </div>
                                </div>
                                <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:12px;">
                                    <div class="form-group" style="margin-bottom:0;">
                                        <label for="tenant-email">Admin Email</label>
                                        <input type="email" id="tenant-email" placeholder="admin@mycompany.com">
                                    </div>
                                    <div class="form-group" style="margin-bottom:0;">
                                        <label for="tenant-password">PostgreSQL Password</label>
                                        <input type="password" id="tenant-password" placeholder="Enter strong password">
                                    </div>
                                    <div class="form-group" style="margin-bottom:0;display:flex;align-items:center;padding-top:20px;">
                                        <label style="display:flex;align-items:center;gap:8px;font-size:14px;cursor:pointer;">
                                            <input type="checkbox" id="tenant-wireguard" checked> Enable WireGuard VPN
                                        </label>
                                    </div>
                                </div>
                                <div class="help-text" style="margin-top:8px;">Creates an isolated VPN subnet for this tenant</div>
                                <button id="deploy-tenant-btn" class="btn btn-primary" style="margin-top:16px;width:100%;justify-content:center;">🚀 Deploy Platform with Tenant Configuration</button>
                            </div>
                        </div>
                    </div>
                </div>

                <div id="deploy-step-3" style="display:none;">
                    <h3 style="margin-bottom:12px;">Installing...</h3>
                    <div id="install-status-badge" class="status-badge status-unknown" style="padding:4px 14px;border-radius:20px;font-size:13px;font-weight:600;background:rgba(255,149,0,0.2);color:#ff9500;">⏳ Installing...</div>
                    <div class="progress-container" style="margin-top:12px;">
                        <div class="progress-bar" id="install-progress-fill" style="width:0%;"></div>
                    </div>
                    <div style="font-size:13px;color:#8a8a9a;margin-top:8px;" id="install-progress-label">Starting installation...</div>
                    <div id="install-log-output" class="install-log">
                        <div class="log-placeholder">Waiting for output...</div>
                    </div>
                    <div style="display:flex;gap:12px;margin-top:12px;">
                        <button class="btn btn-danger" id="btn-install-cancel" style="display:none;">✖ Cancel</button>
                    </div>
                </div>
            `;

            // Render cards and phase picker after DOM
            setTimeout(() => {
                renderDeploymentCards();
                renderPhasePicker();

                // Bind mode selector events
                container.querySelectorAll('.mode-btn').forEach(btn => {
                    btn.addEventListener('click', () => {
                        container.querySelectorAll('.mode-btn').forEach(b => b.classList.remove('active'));
                        btn.classList.add('active');
                        state.mode = btn.dataset.mode;
                        updateModeUI(state.mode);
                    });
                });
            }, 50);

            return container;
        };

        // ─── Queue ───
        views.queue = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="header-actions">
                    <h2>📋 Task Queue</h2>
                    <div class="actions">
                        <button class="btn btn-secondary" data-action="refreshQueue">🔄 Refresh</button>
                    </div>
                </div>
                <div id="queue-list" class="queue-list">
                    <div class="empty-state">
                        <div class="icon">📋</div>
                        <h3>No Tasks in Queue</h3>
                        <p>Tasks will appear here when they are queued for execution.</p>
                    </div>
                </div>
            `;
            return container;
        };

        // ─── Monitor ───
        views.monitor = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="dashboard-header">
                    <div>
                        <h2>📈 System Monitor</h2>
                        <div class="subtitle">Real-time health and performance monitoring</div>
                    </div>
                    <div>
                        <button class="btn btn-secondary" data-action="refreshMonitor">🔄 Refresh</button>
                        <button class="btn btn-primary" data-action="openApp" data-arg="grafana">Open Grafana</button>
                    </div>
                </div>
                <div class="status-grid">
                    <div class="status-card">
                        <div class="label">Odoo</div>
                        <div class="value">
                            <span class="status-dot" id="monitor-odoo-dot"></span>
                            <span id="monitor-odoo-status">Checking...</span>
                        </div>
                    </div>
                    <div class="status-card">
                        <div class="label">LangGraph</div>
                        <div class="value">
                            <span class="status-dot" id="monitor-langgraph-dot"></span>
                            <span id="monitor-langgraph-status">Checking...</span>
                        </div>
                    </div>
                    <div class="status-card">
                        <div class="label">Dynamo</div>
                        <div class="value">
                            <span class="status-dot" id="monitor-dynamo-dot"></span>
                            <span id="monitor-dynamo-status">Checking...</span>
                        </div>
                    </div>
                    <div class="status-card">
                        <div class="label">PostgreSQL</div>
                        <div class="value">
                            <span class="status-dot" id="monitor-postgres-dot"></span>
                            <span id="monitor-postgres-status">Checking...</span>
                        </div>
                    </div>
                </div>
                <div class="section-header">
                    <h2>Alerts</h2>
                </div>
                <div id="alerts-container">
                    <div class="empty-state" style="padding:20px;">
                        <p>No active alerts</p>
                    </div>
                </div>
            `;
            return container;
        };

        // ─── Install Log ───
        views['install-log'] = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="header-actions">
                    <h2>📄 Installation Log</h2>
                    <div class="actions">
                        <button class="btn btn-secondary" data-action="clearInstallLog">🗑️ Clear</button>
                        <button class="btn btn-secondary" data-action="copyInstallLog">📋 Copy</button>
                    </div>
                </div>
                <div id="install-log-output" class="install-log" style="height:400px;">
                    ${state.logs ? escapeHtml(state.logs) : '<div class="log-placeholder">Waiting for installation output...</div>'}
                </div>
            `;
            return container;
        };

        // ─── Emergency Access ───
        views.emergency = function() {
            const container = document.createElement('div');
            container.innerHTML = `
                <div class="dashboard-header">
                    <h2>🔐 Emergency Access Management</h2>
                    <div class="subtitle">Manage break-glass emergency users for Odoo</div>
                </div>
                <div style="margin-bottom: 1rem;">
                    <button class="btn btn-primary" data-action="createEmergencyUser">➕ Create Emergency User</button>
                    <button class="btn btn-secondary" data-action="loadEmergencyUsers">🔄 Refresh</button>
                </div>
                <div id="emergency-users-list"><p>Loading...</p></div>
                <div style="margin-top: 24px;">
                    <button class="btn btn-secondary" data-action="loadEmergencyAudit">📋 View Audit Log</button>
                    <div id="emergency-audit-list" style="margin-top: 12px;"></div>
                </div>
            `;
            setTimeout(loadEmergencyUsers, 100);
            return container;
        };

        // ─── IPC Listeners ───
        function setupIpcListeners() {
            window.api.onInstallOutput((data) => {
                const logContainer = document.getElementById('install-log-output');
                if (logContainer) {
                    const placeholder = logContainer.querySelector('.log-placeholder');
                    if (placeholder) placeholder.remove();
                    const line = document.createElement('div');
                    line.className = `log-line ${data.type === 'stderr' ? 'error' : 'info'}`;
                    line.textContent = data.data.trim();
                    logContainer.appendChild(line);
                    logContainer.scrollTop = logContainer.scrollHeight;
                }
                // Update progress
                const progress = document.getElementById('install-progress-fill');
                const label = document.getElementById('install-progress-label');
                if (data.data.includes('Phase 0')) { progress.style.width = '10%'; label.textContent = 'Phase 0: System Preparation...'; }
                else if (data.data.includes('Phase 1')) { progress.style.width = '30%'; label.textContent = 'Phase 1: Environment Setup...'; }
                else if (data.data.includes('Phase 2')) { progress.style.width = '50%'; label.textContent = 'Phase 2: Deployment...'; }
                else if (data.data.includes('Phase 3')) { progress.style.width = '70%'; label.textContent = 'Phase 3: Kubernetes...'; }
                else if (data.data.includes('Phase 4')) { progress.style.width = '85%'; label.textContent = 'Phase 4: Module Installation...'; }
                else if (data.data.includes('Phase 5')) { progress.style.width = '95%'; label.textContent = 'Phase 5: Monitoring Setup...'; }
                else if (data.data.includes('Setup Complete')) {
                    progress.style.width = '100%';
                    label.textContent = '✅ Installation complete!';
                    document.getElementById('install-status-badge').textContent = '✅ Complete';
                    document.getElementById('install-status-badge').className = 'status-badge status-running';
                    state.isInstalling = false;
                    document.getElementById('btn-install-cancel').style.display = 'none';
                }
            });

            window.api.onInstallProgress((data) => {
                if (data.progress !== undefined) {
                    document.getElementById('install-progress-fill').style.width = `${data.progress}%`;
                }
            });

            window.api.onNodeDiscovered((node) => {
                showToast(`Node discovered: ${node.name}`, 'info');
                discoverNodes();
            });

            window.api.onBackupOutput((data) => {
                const logContainer = document.getElementById('backup-log');
                if (logContainer) {
                    const line = document.createElement('div');
                    line.className = `log-line ${data.type === 'stderr' ? 'error' : 'info'}`;
                    line.textContent = data.data.trim();
                    logContainer.appendChild(line);
                    logContainer.scrollTop = logContainer.scrollHeight;
                }
            });
        }

        // ─── Toast ───
        function showToast(message, type = 'info', duration = 4000) {
            const container = document.getElementById('toast-container');
            const toast = document.createElement('div');
            toast.className = `toast ${type}`;
            toast.textContent = message;
            container.appendChild(toast);
            setTimeout(() => {
                toast.style.opacity = '0';
                toast.style.transform = 'translateX(100px)';
                setTimeout(() => toast.remove(), 300);
            }, duration);
        }

        // ─── Restart to finish the update (ADR-041) ───
        // Updates download by themselves and install at the next quit or
        // restart; the Launcher never restarts by itself. Once an update
        // has waited a day, this non-blocking notice offers to restart now.
        // "Later" hides it until the Launcher starts again.
        function showUpdateBanner(version) {
            if (document.getElementById('update-banner')) return;
            const bar = document.createElement('div');
            bar.id = 'update-banner';
            bar.className = 'update-banner';
            bar.setAttribute('role', 'status');
            const text = document.createElement('span');
            text.textContent = `Restart to finish the update to NETTRADES ${version || '(new version)'}. It also installs when you close the app.`;
            const now = document.createElement('button');
            now.textContent = 'Restart now';
            now.addEventListener('click', async () => {
                now.disabled = true;
                try {
                    const r = await window.api.installUpdateNow();
                    if (!r || r.success === false) {
                        now.disabled = false;
                        showToast(`Cannot restart now: ${(r && r.error) || 'unknown error'}`, 'error');
                    }
                } catch (e) {
                    now.disabled = false;
                    showToast(`Cannot restart now: ${e.message}`, 'error');
                }
            });
            const later = document.createElement('button');
            later.className = 'update-later';
            later.textContent = 'Later';
            later.addEventListener('click', () => bar.remove());
            bar.append(text, now, later);
            document.body.appendChild(bar);
        }
        // What Settings shows about updates (update-state-get). Text only.
        function updateStateText(u) {
            if (!u || u.success === false) return { mode: 'The update state is not available.', state: '' };
            const mode = u.enabled
                ? `Automatic updates are on. This is version ${u.current || 'unknown'}.`
                : `Automatic updates are off: ${u.reason || 'unknown reason'}. This is version ${u.current || 'unknown'}.`;
            const when = u.checkedAt ? ` (checked ${new Date(u.checkedAt).toLocaleString()})` : '';
            let st = '';
            if (u.downloaded || u.status === 'downloaded') st = `Version ${u.version || '(new)'} is ready: it installs when NETTRADES closes or restarts.`;
            else if (u.status === 'downloading') st = `Downloading version ${u.version || '(new)'}${typeof u.percent === 'number' ? `: ${u.percent}%` : ''}…`;
            else if (u.status === 'checking') st = 'Checking for updates…';
            else if (u.status === 'uptodate') st = `Up to date${when}.`;
            else if (u.status === 'error') st = `The last update check failed: ${u.error || 'unknown error'}${when}.`;
            return { mode, state: st };
        }

        async function refreshUpdateState() {
            const modeEl = document.getElementById('settings-update-mode');
            if (!modeEl || !window.api.updateStateGet) return;
            let u;
            try { u = await window.api.updateStateGet(); } catch (e) { u = { success: false }; }
            const t = updateStateText(u);
            modeEl.textContent = t.mode;
            const stEl = document.getElementById('settings-update-state');
            if (stEl) stEl.textContent = t.state;
            const btn = document.getElementById('settings-update-restart');
            if (btn) btn.style.display = u && u.downloaded ? '' : 'none';
        }

        async function restartForUpdate() {
            try {
                const r = await window.api.installUpdateNow();
                if (!r || r.success === false) showToast(`Cannot restart now: ${(r && r.error) || 'unknown error'}`, 'error');
            } catch (e) {
                showToast(`Cannot restart now: ${e.message}`, 'error');
            }
        }

        if (window.api && window.api.onUpdateStatus) {
            window.api.onUpdateStatus((s) => {
                if (s && s.status === 'notice') showUpdateBanner(s.version);
                if (state.currentView === 'settings') refreshUpdateState();
            });
            window.api.getUpdateStatus()
                .then((s) => { if (s && s.notice) showUpdateBanner(s.version); })
                .catch(() => { /* no updater in this build */ });
        }

        // ─── Open App ───
        // The saved server URL may carry a port (the default is
        // http://localhost:8090), a path, or no scheme; keep its scheme and
        // host and put the app's port on it. null if it cannot be used.
        function appUrl(serverUrl, port) {
            let s = String(serverUrl ?? '').trim();
            if (!s || !Number.isInteger(port)) return null;
            if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) s = `http://${s}`;
            let u;
            try {
                u = new URL(s);
            } catch {
                return null;
            }
            if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
            if (!u.hostname || u.username || u.password) return null;
            return `${u.protocol}//${u.host.replace(/:\d+$/, '')}:${port}/`;
        }

        function openApp(appName) {
            const ports = { odoo: 8069, grafana: 3001, llama: 8080, dynamo: 8001, langgraph: 8000, ui: 3002 };
            window.api.getServerUrl().then(async (serverUrl) => {
                const url = appUrl(serverUrl, ports[appName]);
                if (!url) {
                    showToast(`Cannot open ${appName}: the server URL in Settings is not a valid http(s) address.`, 'error');
                    return;
                }
                const result = await window.api.openExternal(url);
                if (result && result.success === false) {
                    showToast(`Cannot open ${url}: ${result.error}`, 'error');
                }
            }).catch((e) => showToast(`Cannot open ${appName}: ${e.message}`, 'error'));
        }

        // ─── Refresh Functions ───
        function refreshDashboard() {
            window.api.getPlatformStatus().then((status) => {
                const dot = document.getElementById('platform-status-dot');
                const text = document.getElementById('platform-status-text');
                if (status && status.running) {
                    if (dot) dot.className = 'status-dot online';
                    if (text) text.textContent = 'Online';
                } else {
                    if (dot) dot.className = 'status-dot offline';
                    if (text) text.textContent = 'Offline';
                }
            }).catch(() => {
                const dot = document.getElementById('platform-status-dot');
                const text = document.getElementById('platform-status-text');
                if (dot) dot.className = 'status-dot offline';
                if (text) text.textContent = 'Unknown';
            });
        }

        async function refreshModels() {
            try {
                const models = await window.api.listModels();
                state.models = Array.isArray(models) ? models : [];
                // Count this computer's Node models too (A3); the Docker
                // folder alone said 0 next to a loaded Node model. Not
                // awaited: the Node may still be starting, and start-up must
                // not wait for it.
                const showCounts = () => {
                    safeSetText('model-count', state.models.length + (state.nodeModelCount || 0));
                    safeSetText('dashboard-model-count', state.models.length + (state.nodeModelCount || 0));
                };
                showCounts();
                window.api.nodeModels().then((n) => {
                    state.nodeModelCount = (n && n.success && n.data && Array.isArray(n.data.data)) ? n.data.data.length : 0;
                    showCounts();
                }).catch(() => { /* the Node is not running: its count stays as it was */ });
                if (state.currentView === 'models') {
                    const container = document.getElementById('tab-models');
                    if (container) {
                        container.innerHTML = '';
                        container.appendChild(views.models());
                    }
                }
            } catch (e) { console.error('Failed to refresh models:', e); }
        }

        async function discoverNodes() {
            try {
                const discovered = await window.api.getDiscoveredNodes();
                state.nodes = discovered || [];
                safeSetText('node-count', state.nodes.length);
                safeSetText('node-count-display', `${state.nodes.length} nodes discovered`);
                safeSetText('dashboard-node-count', state.nodes.length);
                if (state.currentView === 'nodes') {
                    const container = document.getElementById('tab-nodes');
                    if (container) {
                        container.innerHTML = '';
                        container.appendChild(views.nodes());
                    }
                }
            } catch (e) { console.error('Failed to discover nodes:', e); }
        }

        async function refreshVPN() {
            try {
                const status = await window.api.vpnStatus();
                state.wireguardRunning = status.running || false;
                document.getElementById('vpn-status').textContent = state.wireguardRunning ? '🟢' : '🔴';
                document.getElementById('vpn-status').className = state.wireguardRunning ? 'badge active-badge' : 'badge';
                const peers = await window.api.vpnListPeers();
                if (peers.success) {
                    const lines = (peers.output || '').split('\n').filter(l => l.trim());
                    state.wireguardPeers = lines.length;
                    state.wireguardPeersList = lines.map(line => ({ name: 'Peer', ip: line }));
                    if (state.currentView === 'vpn') {
                        const container = document.getElementById('tab-vpn');
                        if (container) {
                            container.innerHTML = '';
                            container.appendChild(views.vpn());
                        }
                    }
                }
            } catch (e) { console.error('Failed to refresh VPN:', e); }
        }

        async function refreshQueue() {
            try {
                const result = await window.api.listQueue();
                if (result.success) {
                    state.jobs = result.data || [];
                    if (state.currentView === 'queue') {
                        const container = document.getElementById('tab-queue');
                        if (container) {
                            container.innerHTML = '';
                            container.appendChild(views.queue());
                        }
                    }
                }
            } catch (e) { console.error('Failed to refresh queue:', e); }
        }

        async function refreshMonitor() {
            try {
                const health = await window.api.systemHealth();
                const services = ['odoo', 'langgraph', 'dynamo', 'postgres'];
                for (const service of services) {
                    const dot = document.getElementById(`monitor-${service}-dot`);
                    const text = document.getElementById(`monitor-${service}-status`);
                    if (dot && text) {
                        const status = health.services?.[service] || 'unhealthy';
                        dot.className = `status-dot ${status === 'healthy' ? 'online' : 'offline'}`;
                        text.textContent = status === 'healthy' ? '✅ Healthy' : '❌ Unhealthy';
                    }
                }
            } catch (e) { console.error('Failed to refresh monitor:', e); }
        }

        async function refreshLogs() {
            const service = document.getElementById('log-service')?.value || 'all';
            if (service === 'all') return;
            try {
                const result = await window.api.getLogs({ service, lines: 100 });
                const container = document.getElementById('logs-container');
                if (container && result.success) {
                    const lines = (result.data || '').split('\n').filter(l => l.trim());
                    container.innerHTML = lines.map(line => `<div class="log-line">${escapeHtml(line)}</div>`).join('');
                }
            } catch (e) { console.error('Failed to refresh logs:', e); }
        }

        async function refreshBackups() {
            try {
                const backups = await window.api.listBackups();
                const container = document.getElementById('backup-list');
                const select = document.getElementById('backup-select');
                if (container && select) {
                    if (!backups || backups.length === 0) {
                        container.innerHTML = '<div class="empty-state" style="padding:20px;"><p>No backups found.</p></div>';
                        select.innerHTML = '<option value="">No backups found</option>';
                    } else {
                        container.innerHTML = backups.map(b => `
                            <div class="queue-item" style="border-left-color:#4a8aff;">
                                <div class="task-info">
                                    <div class="task-name">${escapeHtml(b.name)}</div>
                                    <div class="task-details">${formatSize(b.size)} • ${escapeHtml(new Date(b.created).toLocaleString())}</div>
                                </div>
                                <button class="btn btn-secondary" data-action="restoreBackup" data-arg="${escapeHtml(b.path)}" style="font-size:12px;padding:4px 12px;">Restore</button>
                            </div>
                        `).join('');
                        select.innerHTML = backups.map(b => `<option value="${escapeHtml(b.path)}">${escapeHtml(b.name)}</option>`).join('');
                    }
                }
            } catch (e) { console.error('Failed to refresh backups:', e); }
        }

        async function refreshMarketplace() {
            try {
                const result = await window.api.marketplaceListings();
                const container = document.getElementById('marketplace-listings');
                if (container) {
                    if (result.success && result.data && result.data.length > 0) {
                        container.innerHTML = result.data.map(listing => `
                            <div class="marketplace-card fade-in">
                                <div class="gpu-name">${escapeHtml(listing.name || 'GPU')}</div>
                                <div class="gpu-specs">${escapeHtml(listing.model || '')} • ${escapeHtml(listing.vram || '?')}GB VRAM</div>
                                <div class="gpu-price">$${escapeHtml(listing.price || '0.00')}/hour</div>
                                <div class="gpu-owner">Owner: ${escapeHtml(listing.owner || 'Unknown')}</div>
                                <button class="btn btn-primary" data-action="bookGPU" data-arg="${escapeHtml(listing.id)}" style="margin-top:8px;font-size:12px;padding:4px 12px;">Rent Now</button>
                            </div>
                        `).join('');
                    } else {
                        container.innerHTML = `
                            <div class="empty-state">
                                <div class="icon">💰</div>
                                <h3>No GPU Listings</h3>
                                <p>List your GPU to earn passive income, or browse available GPUs.</p>
                                <button class="btn btn-primary" data-action="showListGPU" style="margin-top:12px;">📝 List Your GPU</button>
                            </div>
                        `;
                    }
                }
            } catch (e) { console.error('Failed to refresh marketplace:', e); }
        }

        async function refreshContainers() {
            try {
                const result = await window.api.listContainers();
                if (result.success) {
                    state.containers = result.containers || [];
                    safeSetText('container-count', state.containers.length);
                    safeSetText('container-stats', `${state.containers.length} containers`);
                    if (state.currentView === 'containers') {
                        const container = document.getElementById('tab-containers');
                        if (container) {
                            container.innerHTML = '';
                            container.appendChild(views.containers());
                        }
                    }
                }
            } catch (e) { console.error('Failed to refresh containers:', e); }
        }

        async function refreshCredentials() {
            try {
                const result = await window.api.getCredentials();
                const list = document.getElementById('credential-list');
                if (list) {
                    if (result.success) {
                        const data = result.data || [];
                        if (data.length === 0) {
                            list.innerHTML = '<div class="credential-empty">No credentials available.</div>';
                        } else {
                            list.innerHTML = data.map(item => `
                                <div class="credential-item">
                                    <span class="cred-key">${escapeHtml(item.key)}</span>
                                    <span class="cred-value">••••••••</span>
                                    <div class="cred-actions">
                                        <button data-action="rotateCredential" data-arg="${escapeHtml(item.key)}" title="Rotate">🔄</button>
                                    </div>
                                </div>
                            `).join('');
                        }
                    } else {
                        list.innerHTML = `<div class="credential-empty">Failed to load credentials: ${escapeHtml(result.error)}</div>`;
                    }
                }
            } catch (e) { console.error('Failed to refresh credentials:', e); }
        }

        // -----------------------------------------------------------------------------
		// checkForFailoverEvent
		// -----------------------------------------------------------------------------
		// After a chat response, queries the last routing event. If it is a
		// failover event and we have not yet shown it, display a toast and mark
		// it as shown.
		//
		// The check is cheap — one HTTP call per chat response, and only on the
		// Chat tab. It is not a polling loop.
		// -----------------------------------------------------------------------------
		let _lastFailoverSeen = null;

		async function checkForFailoverEvent() {
		    const result = await window.api.getRoutingEvents(1);
		    if (!result || !result.success || !result.events?.length) return;
		    const ev = result.events[result.events.length - 1];
		    if (!ev.event || !ev.event.startsWith('failover_tier')) return;
		    if (ev.ts === _lastFailoverSeen) return;
		    _lastFailoverSeen = ev.ts;

		    const messages = {
		        failover_tier2: '⚠️ RPC cluster unreachable — routing to data-centre tier.',
		        failover_tier3: '⚠️ Partial RPC rebuild — running on fewer workers.',
		        failover_tier4: '⚠️ Falling back to GPU marketplace.',
		        failover_tier5: '⚠️ Falling back to external API. Prompt leaves the network.',
		        failover_tier6: '❌ Cluster recovering — no fallback permitted. Please retry.',
		    };
		    const msg = messages[ev.event] || '⚠️ Failover event: ' + ev.event;
		    const type = ev.event === 'failover_tier6' ? 'error' : 'warning';
		    showToast(msg, type, 8000);
        }

        function renderModules() {
            const container = document.getElementById('module-grid');
            if (!container) return;
            const modules = [
                { id: 'core', name: 'Core Platform', status: 'installed', desc: 'Base platform services' },
                { id: 'gpu-inference', name: 'GPU Inference', status: 'available', desc: 'NVIDIA Dynamo & vLLM' },
                { id: 'cpu-fallback', name: 'CPU Fallback', status: 'available', desc: 'llama.cpp fallback' },
                { id: 'ai-services', name: 'AI Services', status: 'available', desc: 'Ask Someone, Good Answer' },
                { id: 'monitoring', name: 'Monitoring', status: 'available', desc: 'Prometheus, Grafana' },
                { id: 'gpu-marketplace', name: 'GPU Marketplace', status: 'available', desc: 'Buy/Sell GPU compute' },
                { id: 'bridge', name: 'Bridge Router', status: 'available', desc: 'Hub-and-spoke routing' },
                { id: 'node-agent', name: 'Node Agent', status: 'available', desc: 'Spoke agent' },
            ];
            container.innerHTML = modules.map(m => `
                <div class="module-card">
                    <div class="module-header">
                        <span class="module-name">${escapeHtml(m.name)}</span>
                        <span class="module-status ${escapeHtml(m.status)}">${m.status === 'installed' ? '✅ Installed' : '📦 Available'}</span>
                    </div>
                    <div class="module-desc">${escapeHtml(m.desc)}</div>
                    ${m.status === 'installed' ? '' : `<button class="btn btn-primary btn-block" style="margin-top:8px;font-size:12px;padding:4px;" data-action="installModule" data-arg="${escapeHtml(m.id)}">Install</button>`}
                </div>
            `).join('');
            document.getElementById('module-badge').textContent = modules.filter(m => m.status === 'installed').length;
        }

        // ─── Actions ───

        // A model's answer with its formatting (markdown.js). It is built
        // from text only: nothing in an answer is ever read as HTML.
        function showAnswer(el, text) {
            el.classList.add('md');
            Markdown.show(el, text, { onCopy: copyText });
        }

        // Says on a Copy button that the copy was made, for a moment.
        async function copied(done, button) {
            try { await done; } catch (e) { showToast(`❌ Not copied: ${e.message}`, 'error'); return; }
            button.textContent = 'Copied';
            setTimeout(() => { button.textContent = 'Copy'; }, 1500);
        }

        const copyText = (text, button) => copied(navigator.clipboard.writeText(text), button);

        // A whole answer is copied in two forms, and the program it is
        // pasted into takes the one it can use: as the model wrote it, for a
        // text editor, and with its formatting, for a document or an e-mail.
        function copyAnswer(text, button) {
            const page = document.createElement('div');
            Markdown.show(page, text);
            for (const head of page.querySelectorAll('.md-code-head')) head.remove();
            for (const table of page.querySelectorAll('table')) table.setAttribute('border', '1');
            return copied(navigator.clipboard.write([new ClipboardItem({
                'text/plain': new Blob([text], { type: 'text/plain' }),
                'text/html': new Blob([page.innerHTML], { type: 'text/html' }),
            })]), button);
        }

        // The answer being written (#347). The view follows it only while the
        // person is at the bottom, so scrolling up to read is not undone by
        // each new piece. What is finished stays in place, so it can be
        // selected and copied meanwhile.
        function showStreamText(text, reasoning) {
            const el = document.getElementById('chat-stream-text');
            if (!el) return;
            const box = document.getElementById('chat-messages');
            const atBottom = !box || box.scrollHeight - box.scrollTop - box.clientHeight < 40;
            showAnswer(el, text);
            const think = document.getElementById('chat-stream-thinking');
            if (think && typeof reasoning === 'string') think.textContent = reasoning;
            if (box && atBottom) box.scrollTop = box.scrollHeight;
        }

        // Stop (#347): ends the answer being written. The text so far stays.
        window.stopMessage = async function() {
            const id = state.chatStreamId;
            if (!id) return;
            const btn = document.getElementById('chat-stop');
            if (btn) btn.disabled = true;
            try { await window.api.nodeChatStop(id); } catch (_) { /* the answer may already have ended */ }
        };

        // ═══════════════════════════════════════════════════════════════════════════
		// CHAT INVOCATION — real POST to LangGraph, with thread affinity
		// ═══════════════════════════════════════════════════════════════════════════
		// The Launcher maintains state.threadId across messages so the supervisor's
		// session affinity keeps the conversation on the same inference track
		// (usually RPC). This is what makes Claim 2 a distributed session rather
		// than one isolated request.
		//
		// Failover (503 ClusterRecovering) shows a countdown toast and re-enables
		// the send button after Retry-After seconds.
		// ═══════════════════════════════════════════════════════════════════════════

		window.sendMessage = async function() {
		    const input = document.getElementById('chat-input');
		    if (!input || !input.value.trim() || state.isLoading) return;
		    const message = input.value.trim();
		    input.value = '';

		    // Push the user message into state and re-render
		    state.messages.push({
		        role: 'user',
		        content: message,
		        time: new Date().toLocaleTimeString(),
		    });
		    state.isLoading = true;
		    const container = document.getElementById('tab-chat');
		    if (container) { container.innerHTML = ''; container.appendChild(views.chat()); }

		    // Preserve thread_id across turns — session affinity for the RPC track
		    if (!state.threadId) {
		        state.threadId = (crypto.randomUUID && crypto.randomUUID()) || `t-${Date.now()}`;
		    }

		    // A model on this computer: the Node daemon's OpenAI-compatible chat,
		    // behind the Launcher's VRAM admission check (A1), streamed (#347):
		    // the answer appears as it is written, and Stop ends it.
		    if ((state.selectedModel || '').startsWith('node:')) {
		        const model = state.selectedModel.slice('node:'.length);
		        const history = state.messages.filter(m => (m.role === 'user' || m.role === 'assistant') && !m.isError)
		            .map(m => ({ role: m.role, content: m.content }));
		        const msg = {
		            role: 'assistant',
		            content: '',
		            reasoning: '',
		            time: new Date().toLocaleTimeString(),
		            meta: { track: 'this computer', intent: model },
		            streaming: true,
		        };
		        const streamId = crypto.randomUUID();
		        state.messages.push(msg);
		        state.chatStreamId = streamId;
		        if (container) { container.innerHTML = ''; container.appendChild(views.chat()); }
		        const off = window.api.onNodeChatText((d) => {
		            if (!d || d.id !== streamId || typeof d.text !== 'string') return;
		            const firstThought = !msg.reasoning && typeof d.reasoning === 'string' && d.reasoning;
		            const firstWord = !msg.content && d.text;
		            if (typeof d.reasoning === 'string') msg.reasoning += d.reasoning;
		            msg.content += d.text;
		            // The thinking section appears with the first thought, and
		            // folds with the first word of the answer: redraw then.
		            if ((firstThought || (firstWord && msg.reasoning)) && container) {
		                container.innerHTML = '';
		                container.appendChild(views.chat());
		            }
		            showStreamText(msg.content, msg.reasoning);
		        });
		        let r;
		        try {
		            r = await window.api.nodeChatStream(streamId, {
		                model,
		                temperature: Number.isFinite(state.temperature) ? state.temperature : 0.7,
		                messages: history,
		            });
		        } catch (e) {
		            r = { success: false, error: e.message || String(e), content: msg.content };
		        } finally {
		            off();
		        }
		        // The main process's copy is the whole answer: it includes any
		        // text sent in the last batch.
		        if (r && typeof r.content === 'string' && r.content.length >= msg.content.length) msg.content = r.content;
		        if (r && typeof r.reasoning === 'string' && r.reasoning.length >= msg.reasoning.length) msg.reasoning = r.reasoning;
		        msg.streaming = false;
		        if (r && r.success) {
		            if (!msg.content && msg.reasoning && r.finishReason === 'length') {
		                msg.note = 'The model used all its room thinking and did not answer. Ask again, or allow longer answers.';
		            } else if (!msg.content) {
		                msg.content = '(empty response)';
		            }
		        } else if (r && r.stopped) {
		            msg.note = 'Stopped';
		        } else {
		            const why = (r && r.error) || (r && r.status ? `HTTP ${r.status}` : 'no answer');
		            if (msg.content) {
		                msg.note = `❌ The answer stopped: ${why}`;
		            } else {
		                msg.content = `❌ The model on this computer did not answer: ${why}`;
		                msg.isError = true;
		            }
		        }
		        state.chatStreamId = null;
		        state.isLoading = false;
		        if (container) { container.innerHTML = ''; container.appendChild(views.chat()); }
		        const msgContainer = document.getElementById('chat-messages');
		        if (msgContainer) msgContainer.scrollTop = msgContainer.scrollHeight;
		        return;
		    }

		    try {
		        const result = await window.api.chatInvoke({
		            messages: state.messages.filter(m => m.role === 'user' || m.role === 'assistant').map(m => ({
		                role: m.role,
		                content: m.content,
		            })),
		            threadId: state.threadId,
		        });

		        if (result.success) {
		            const track = result.active_track || 'unknown';
		            const intent = result.intent || 'general';
		            state.messages.push({
		                role: 'assistant',
		                content: result.reply || '(empty response)',
		                time: new Date().toLocaleTimeString(),
		                meta: { track, intent },
		            });
		            state.activeTrack = track;

		            // Check whether a failover fired during this request
		            checkForFailoverEvent();
		        } else if (result.status === 503) {
		            // ClusterRecovering — the pinned RPC cluster is temporarily
		            // unreachable and no fallback was permitted. Show a clear
		            // message with the retry delay.
		            const retryAfter = result.retryAfter || 30;
		            state.messages.push({
		                role: 'assistant',
		                content: `⏳ The inference cluster is temporarily recovering. Your conversation is saved. Please retry in ${retryAfter} seconds.`,
		                time: new Date().toLocaleTimeString(),
		                isError: true,
		            });
		            showToast(`Cluster recovering — retry in ${retryAfter}s`, 'warning', retryAfter * 1000);
		        } else {
		            state.messages.push({
		                role: 'assistant',
		                content: `❌ ${result.error || 'Request failed'}`,
		                time: new Date().toLocaleTimeString(),
		                isError: true,
		            });
		        }
		    } catch (e) {
		        state.messages.push({
		            role: 'assistant',
		            content: `❌ Error: ${e.message || e}`,
		            time: new Date().toLocaleTimeString(),
		            isError: true,
		        });
		    } finally {
		        state.isLoading = false;
		        if (container) { container.innerHTML = ''; container.appendChild(views.chat()); }

		        // Auto-scroll to bottom after rendering
		        const msgContainer = document.getElementById('chat-messages');
		        if (msgContainer) {
		            msgContainer.scrollTop = msgContainer.scrollHeight;
		        }
		    }
        };

        window.clearChat = function() {
            // An answer still being written is stopped first (#347).
            if (state.chatStreamId) window.stopMessage();
            state.messages = [];
            const container = document.getElementById('tab-chat');
            if (container) { container.innerHTML = ''; container.appendChild(views.chat()); }
        };

        window.downloadModel = async function(name, type) {
            try {
                const result = await window.api.downloadModel({ model: name, format: type });
                // The IPC call resolves when the script has finished.
                if (result.success) {
                    showToast(`✅ ${name} downloaded for the Docker stack`, 'success');
                    await refreshModels();
                } else {
                    // The script prints its whole log; the reason is at the end.
                    const tail = String(result.error || '').trim().split('\n').slice(-3).join(' ');
                    showToast(`❌ Download failed: ${tail}`, 'error', 12000);
                }
            } catch (error) { showToast(`❌ Error: ${error.message}`, 'error'); }
        };

        window.showRegisterGPU = function() {
            showModal(`
                <h2 style="margin-bottom:16px;">Register GPU</h2>
                <div class="form-group">
                    <label>GPU Name</label>
                    <input type="text" id="register-gpu-name" placeholder="RTX 4090" />
                </div>
                <div class="form-group">
                    <label>GPU Model</label>
                    <input type="text" id="register-gpu-model" placeholder="NVIDIA GeForce RTX 4090" />
                </div>
                <div class="form-group">
                    <label>VRAM (GB)</label>
                    <input type="number" id="register-gpu-vram" placeholder="24" />
                </div>
                <div class="form-group">
                    <label>Price per Hour ($)</label>
                    <input type="number" id="register-gpu-price" placeholder="0.50" step="0.01" />
                </div>
                <div style="display:flex;gap:12px;margin-top:16px;">
                    <button class="btn btn-primary" data-action="submitRegisterGPU">Register</button>
                    <button class="btn btn-secondary" data-action="closeModal">Cancel</button>
                </div>
            `);
        };

        window.submitRegisterGPU = async function() {
            const name = document.getElementById('register-gpu-name').value;
            const model = document.getElementById('register-gpu-model').value;
            const vram = parseInt(document.getElementById('register-gpu-vram').value) || 0;
            const price = parseFloat(document.getElementById('register-gpu-price').value) || 0;
            if (!name || !model || !vram || !price) { showToast('Please fill in all fields', 'error'); return; }
            const result = await window.api.proxyRegisterGpuNode({ name: name || 'GPU Node', gpu_model: model || 'Unknown', vram_gb: vram, price_per_hour: price, status: 'available' });
            if (result.success) { closeModal(); await refreshGPUs(); showToast('GPU registered successfully!', 'success'); }
            else { showToast(`Failed to register GPU: ${result.error}`, 'error'); }
        };

        window.addVPNPeer = function() {
            showModal(`
                <h2 style="margin-bottom:16px;">➕ Add VPN Peer</h2>
                <div class="form-group">
                    <label>Peer Name</label>
                    <input type="text" id="vpn-peer-name" placeholder="laptop" />
                </div>
                <div class="form-group">
                    <label>IP Address (optional)</label>
                    <input type="text" id="vpn-peer-ip" placeholder="10.10.10.50" />
                </div>
                <div style="display:flex;gap:12px;margin-top:16px;">
                    <button class="btn btn-primary" data-action="submitVPNPeer">Add Peer</button>
                    <button class="btn btn-secondary" data-action="closeModal">Cancel</button>
                </div>
            `);
        };

        window.submitVPNPeer = async function() {
            const name = document.getElementById('vpn-peer-name').value.trim();
            const ip = document.getElementById('vpn-peer-ip').value.trim();
            if (!name) { showToast('Please enter a peer name', 'error'); return; }
            const result = await window.api.vpnAddPeer(name, ip || undefined);
            if (result.success) { closeModal(); await refreshVPN(); showToast(`Peer ${name} added successfully!`, 'success'); }
            else { showToast(`Failed to add peer: ${result.error}`, 'error'); }
        };

        window.removeVPNPeer = async function(name) {
            if (!confirm(`Remove peer '${name}'?`)) return;
            const result = await window.api.vpnRemovePeer(name);
            if (result.success) { await refreshVPN(); showToast(`Peer ${name} removed`, 'info'); }
            else { showToast(`Failed to remove peer: ${result.error}`, 'error'); }
        };

        window.startContainer = async function(id) {
            const result = await window.api.startContainer(id);
            if (result.success) { showToast('Container started', 'success'); await refreshContainers(); }
            else { showToast(`Failed to start container: ${result.error}`, 'error'); }
        };

        window.stopContainer = async function(id) {
            const result = await window.api.stopContainer(id);
            if (result.success) { showToast('Container stopped', 'info'); await refreshContainers(); }
            else { showToast(`Failed to stop container: ${result.error}`, 'error'); }
        };

        window.restartContainer = async function(id) {
            const result = await window.api.restartContainer(id);
            if (result.success) { showToast('Container restarted', 'success'); await refreshContainers(); }
            else { showToast(`Failed to restart container: ${result.error}`, 'error'); }
        };

        window.startAllContainers = async function() {
            const result = await window.api.startAllContainers();
            if (result.success) { showToast('All containers started', 'success'); await refreshContainers(); }
            else { showToast(`Failed to start all containers: ${result.error}`, 'error'); }
        };

        window.stopAllContainers = async function() {
            const result = await window.api.stopAllContainers();
            if (result.success) { showToast('All containers stopped', 'info'); await refreshContainers(); }
            else { showToast(`Failed to stop all containers: ${result.error}`, 'error'); }
        };

        window.restartAllContainers = async function() {
            const result = await window.api.restartAllContainers();
            if (result.success) { showToast('All containers restarted', 'success'); await refreshContainers(); }
            else { showToast(`Failed to restart all containers: ${result.error}`, 'error'); }
        };

        window.viewContainerLogs = async function(id) {
            const result = await window.api.containerLogs(id, 100);
            if (result.success) {
                showModal(`
                    <h2 style="margin-bottom:12px;">📄 Container Logs</h2>
                    <pre style="background:#0a0a0f;padding:16px;border-radius:8px;font-size:12px;color:#8a8a9a;max-height:400px;overflow-y:auto;font-family:monospace;white-space:pre-wrap;word-wrap:break-word;">${escapeHtml(result.logs || 'No logs available')}</pre>
                    <button class="btn btn-secondary" data-action="closeModal">Close</button>
                `);
            } else { showToast(`Failed to fetch logs: ${result.error}`, 'error'); }
        };

        window.startTraining = async function() {
            const dataset = document.getElementById('train-dataset')?.value || 'good-answers';
            const model = document.getElementById('train-model')?.value || state.models[0]?.name || 'deepseek-1.5b';
            const method = document.getElementById('train-method')?.value || 'unsloth';
            const result = await window.api.startTraining({ dataset, model, method, params: { epochs: 3 } });
            if (result.success) { showToast('Training started successfully!', 'success'); }
            else { showToast(`Failed to start training: ${result.error}`, 'error'); }
        };

        window.askQuestion = function() {
            const input = document.getElementById('ask-question');
            if (!input || !input.value.trim()) return;
            // Not wired to a backend yet: say so, and keep the text.
            showToast('Ask Someone is not available yet: it needs a Coordinator. Your question was not sent.', 'warning');
        };

        window.markGoodAnswer = function() {
            const input = document.getElementById('good-answer-input');
            if (!input || !input.value.trim()) return;
            showToast('Good Answer is not available yet: it needs a Coordinator. Nothing was saved.', 'warning');
        };

        window.createBackup = async function() {
            const result = await window.api.createBackup({ auto: true });
            if (result.success) { showToast('Backup created successfully!', 'success'); await refreshBackups(); }
            else { showToast(`Backup failed: ${result.error}`, 'error'); }
        };

        window.restoreBackup = async function(path) {
            const backupPath = path || document.getElementById('backup-select')?.value;
            if (!backupPath) { showToast('Please select a backup to restore', 'warning'); return; }
            if (!confirm(`Restore from ${backupPath}? This will overwrite current data.`)) return;
            const result = await window.api.restoreBackup(backupPath);
            if (result.success) { showToast('Backup restored successfully!', 'success'); }
            else { showToast(`Restore failed: ${result.error}`, 'error'); }
        };

        window.bookGPU = function(id) {
            showToast(`📅 Booking GPU ${id}... This feature will be implemented in the next release.`, 'info');
        };

        window.showListGPU = function() { showRegisterGPU(); };

        window.saveHubSettings = async function() {
            const hub = {
                dynamo_url: document.getElementById('settings-dynamo-url')?.value.trim() || undefined,
                langgraph_url: document.getElementById('settings-langgraph-url')?.value.trim() || undefined,
                odoo_url: document.getElementById('settings-odoo-url')?.value.trim() || undefined,
            };
            const result = await window.api.saveHubConfig(hub);
            if (result.success) showToast('Hub configuration saved', 'success');
            else showToast(`Failed: ${result.error}`, 'error');
        };

        // On load, populate the fields.
        document.addEventListener('DOMContentLoaded', async () => {
            try {
                const hub = await window.api.getHubConfig();
                const set = (id, v) => { const el = document.getElementById(id); if (el && v) el.value = v; };
                set('settings-dynamo-url', hub.dynamo_url);
                set('settings-langgraph-url', hub.langgraph_url);
                set('settings-odoo-url', hub.odoo_url);
            } catch (e) { /* config not present yet */ }
        });

        window.saveSettings = async function() {
            const url = document.getElementById('settings-server-url')?.value.trim() || 'http://localhost';
            const result = await window.api.saveServerUrl(url);
            if (result && result.success) {
                state.proxyUrl = url;
                showToast('Settings saved', 'success');
            } else {
                showToast(`Settings not saved: ${result?.error || 'unknown error'}`, 'error');
            }
        };

        window.saveEnterpriseBackend = function() {
            const select = document.getElementById('settings-enterprise-backend');
            if (!select) return;
            const backend = select.value;
            window.api.setEnterpriseBackend(backend).then((result) => {
                if (result.success) {
                    state.enterpriseBackend = backend;
                    updateBackendIndicator(backend);
                    showToast(`Enterprise backend set to ${backend}`, 'success');
                } else { showToast(`Failed to set backend: ${result.error}`, 'error'); }
            });
        };

        window.viewCredentials = function() {
            showToast('🔑 Credentials are not shown here. On a Coordinator they are in deploy/docker/.env on that server; this computer\'s Node token is kept by the Node service.', 'info');
        };

        window.regenerateCredentials = function() {
            if (!confirm('⚠️ This will regenerate ALL credentials and break running services. Continue?')) return;
            showToast('🔄 Credentials regenerated. Please restart services.', 'warning');
        };

        window.runSystemCheck = async function() {
            const checks = await window.api.systemCheck();
            const items = ['wsl', 'docker', 'gpu', 'python', 'node', 'backend', 'proxy'];
            let allPassed = true;
            for (const key of items) {
                const check = checks[key];
                if (!check) continue;
                const element = document.getElementById(`check-${key}`);
                if (!element) continue;
                const icon = element.querySelector('.check-icon');
                const status = element.querySelector('.check-status');
                if (check.status === 'ok') {
                    icon.textContent = '✅';
                    status.textContent = '✓ Passed';
                    status.style.color = '#28c840';
                } else if (check.status === 'warning') {
                    icon.textContent = '⚠️';
                    status.textContent = '⚠ Warning';
                    status.style.color = '#ffbd2e';
                    allPassed = false;
                } else {
                    icon.textContent = '❌';
                    status.textContent = '✗ Failed';
                    status.style.color = '#ff5f57';
                    allPassed = false;
                }
                const details = element.querySelector('.check-desc');
                if (details && check.details) details.textContent = check.details;
            }
            const summary = document.getElementById('system-check-summary');
            if (summary) {
                summary.innerHTML = allPassed
                    ? '<div class="summary-passed">✅ All checks passed</div>'
                    : '<div class="summary-failed">⚠️ Some checks failed or require attention</div>';
            }
        };

        window.loadEmergencyUsers = async function() {
            const result = await window.api.listEmergencyUsers();
            const container = document.getElementById('emergency-users-list');
            if (container) {
                if (result.success && result.data) {
                    const lines = result.data.trim().split('\n').filter(l => l.trim());
                    if (lines.length === 0) {
                        container.innerHTML = '<p style="color:#6a6a7a;">No emergency users configured.</p>';
                    } else {
                        container.innerHTML = `
                            <table style="width:100%;border-collapse:collapse;font-size:13px;">
                                <thead>
                                    <tr style="border-bottom:1px solid rgba(255,255,255,0.1);">
                                        <th style="text-align:left;padding:8px;">Login</th>
                                        <th style="text-align:left;padding:8px;">Valid Until</th>
                                        <th style="text-align:left;padding:8px;">Last Used</th>
                                        <th style="text-align:left;padding:8px;">Actions</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${lines.map(line => {
                                        const parts = line.split('|').map(s => s.trim());
                                        if (parts.length >= 3) {
                                            return `
                                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                                    <td style="padding:8px;">${escapeHtml(parts[0])}</td>
                                                    <td style="padding:8px;">${escapeHtml(parts[1])}</td>
                                                    <td style="padding:8px;">${escapeHtml(parts[2] || 'Never')}</td>
                                                    <td style="padding:8px;">
                                                        <button class="btn btn-danger" style="padding:2px 12px;font-size:11px;" data-action="revokeEmergencyUser" data-arg="${escapeHtml(parts[0])}">Revoke</button>
                                                    </td>
                                                </tr>
                                            `;
                                        }
                                        return '';
                                    }).join('')}
                                </tbody>
                            </table>
                        `;
                    }
                } else {
                    container.innerHTML = '<p style="color:#6a6a7a;">Failed to load emergency users.</p>';
                }
            }
        };

        window.createEmergencyUser = async function() {
            const duration = prompt('Enter validity duration in hours (default: 4):', '4');
            if (duration === null) return;
            const hours = parseInt(duration) || 4;
            const result = await window.api.createEmergencyUser(hours);
            if (result.success) {
                showToast(`Emergency user created. Password: ${result.password}`, 'success', 10000);
                await loadEmergencyUsers();
            } else { showToast(`Failed to create emergency user: ${result.error}`, 'error'); }
        };

        window.revokeEmergencyUser = async function(login) {
            if (!confirm(`Revoke emergency user '${login}'?`)) return;
            const result = await window.api.revokeEmergencyUser(login);
            if (result.success) { showToast(`User ${login} revoked`, 'success'); await loadEmergencyUsers(); }
            else { showToast(`Failed to revoke user: ${result.error}`, 'error'); }
        };

        window.loadEmergencyAudit = async function() {
            const result = await window.api.listEmergencyAudit();
            const container = document.getElementById('emergency-audit-list');
            if (container) {
                if (result.success && result.data) {
                    const lines = result.data.trim().split('\n').filter(l => l.trim());
                    if (lines.length === 0) {
                        container.innerHTML = '<p style="color:#6a6a7a;">No audit entries.</p>';
                    } else {
                        container.innerHTML = `
                            <table style="width:100%;border-collapse:collapse;font-size:12px;">
                                <thead>
                                    <tr style="border-bottom:1px solid rgba(255,255,255,0.1);">
                                        <th style="text-align:left;padding:6px;">Login</th>
                                        <th style="text-align:left;padding:6px;">Action</th>
                                        <th style="text-align:left;padding:6px;">IP</th>
                                        <th style="text-align:left;padding:6px;">Time</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    ${lines.map(line => {
                                        const parts = line.split('|').map(s => s.trim());
                                        if (parts.length >= 4) {
                                            return `
                                                <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                                                    <td style="padding:6px;">${escapeHtml(parts[0])}</td>
                                                    <td style="padding:6px;">${escapeHtml(parts[1])}</td>
                                                    <td style="padding:6px;">${escapeHtml(parts[2])}</td>
                                                    <td style="padding:6px;">${escapeHtml(parts[3])}</td>
                                                </tr>
                                            `;
                                        }
                                        return '';
                                    }).join('')}
                                </tbody>
                            </table>
                        `;
                    }
                } else {
                    container.innerHTML = '<p style="color:#6a6a7a;">Failed to load audit log.</p>';
                }
            }
        };

        window.runQuickSetup = async function() {
            if (state.setupRunning) return;
            state.setupRunning = true;
            const btn = document.getElementById('quick-setup-btn');
            if (btn) btn.textContent = 'Setting up...';
            try {
                const result = await window.api.runQuickSetup();
                if (result.success) {
                    state.isPlatformSetup = true;
                    showToast('✅ Setup completed successfully!', 'success');
                    if (btn) { btn.textContent = '✅ Already Set Up'; btn.style.background = 'linear-gradient(135deg, #22c55e, #16a34a)'; btn.disabled = true; }
                } else {
                    showToast(`❌ Setup failed: ${result.error}`, 'error');
                    if (btn) btn.textContent = '⚠️ Retry';
                }
            } catch (error) {
                showToast(`❌ Setup error: ${error.message}`, 'error');
                if (btn) btn.textContent = '⚠️ Retry';
            }
            state.setupRunning = false;
            if (btn && !state.isPlatformSetup) btn.textContent = 'Set Up Development Environment';
        };

        window.deployWithTenantConfig = async function() {
            const tenantType = state.selectedTenantType || 'enterprise';
            const tenantName = document.getElementById('tenant-name')?.value || 'default';
            const domain = document.getElementById('tenant-domain')?.value || 'localhost';
            const adminEmail = document.getElementById('tenant-email')?.value || 'admin@localhost';
            const postgresPassword = document.getElementById('tenant-password')?.value || generatePassword();
            const environment = document.querySelector('input[name="env"]:checked')?.value || 'development';
            if (environment === 'production' && (!domain || domain === 'localhost')) {
                showToast('For production deployments, please enter a valid domain name.', 'warning');
                return;
            }
            if (!postgresPassword || postgresPassword.length < 8) {
                showToast('Please enter a PostgreSQL password (minimum 8 characters).', 'warning');
                return;
            }
            const deployBtn = document.getElementById('deploy-tenant-btn');
            if (deployBtn) { deployBtn.disabled = true; deployBtn.textContent = '⏳ Configuring...'; }
            try {
                const configResult = await window.api.setTenantConfig({ tenantType, tenantName, backend: state.enterpriseBackend });
                if (!configResult.success) {
                    showToast(`Failed to set tenant config: ${configResult.error}`, 'error');
                    if (deployBtn) { deployBtn.disabled = false; deployBtn.textContent = '🚀 Deploy Platform with Tenant Configuration'; }
                    return;
                }
                showToast(`Tenant configured as ${tenantType}`, 'success');
                const options = {
                    profile: state.selectedProfile || 'all',
                    environment: environment,
                    force: document.getElementById('deploy-force')?.checked || false,
                    auto: document.getElementById('deploy-auto')?.checked || false,
                    upgrade: document.getElementById('deploy-upgrade')?.checked || false,
                    withFinetune: document.querySelector('input[name="module-finetune"]')?.checked || false,
                    withGrove: document.querySelector('input[name="module-grove"]')?.checked || false,
                    withKai: document.querySelector('input[name="module-kai"]')?.checked || false,
                    withRouter: document.querySelector('input[name="module-router"]')?.checked || false,
                    domain: domain,
                    phases: state.selectedPhases || [],
                    resetData: false,
                    tenantType,
                    tenantName,
                    backend: state.enterpriseBackend,
                    proxyUrl: state.proxyUrl,
                    mode: state.mode,
                };
                document.getElementById('deploy-step-2').style.display = 'none';
                document.getElementById('deploy-step-3').style.display = 'block';
                state.isInstalling = true;
                document.getElementById('btn-install-cancel').style.display = 'inline-block';
                const result = await window.api.runInstall(options);
                state.isInstalling = false;
                document.getElementById('btn-install-cancel').style.display = 'none';
                if (deployBtn) { deployBtn.disabled = false; deployBtn.textContent = '🚀 Deploy Platform with Tenant Configuration'; }
                if (result.success) {
                    showToast('Deployment completed successfully!', 'success');
                    document.getElementById('install-progress-fill').style.width = '100%';
                    document.getElementById('install-progress-label').textContent = '✅ Installation complete!';
                    document.getElementById('install-status-badge').textContent = '✅ Complete';
                    document.getElementById('install-status-badge').className = 'status-badge status-running';
                } else {
                    showToast(`Deployment failed: ${result.error}`, 'error');
                    document.getElementById('install-progress-fill').style.width = '100%';
                    document.getElementById('install-progress-fill').style.background = '#ff5f57';
                    document.getElementById('install-progress-label').textContent = '❌ Installation failed';
                    document.getElementById('install-status-badge').textContent = '❌ Failed';
                    document.getElementById('install-status-badge').className = 'status-badge status-stopped';
                }
            } catch (error) {
                state.isInstalling = false;
                document.getElementById('btn-install-cancel').style.display = 'none';
                if (deployBtn) { deployBtn.disabled = false; deployBtn.textContent = '🚀 Deploy Platform with Tenant Configuration'; }
                showToast(`Deployment error: ${error.message}`, 'error');
            }
        };

        window.cancelInstallation = function() {
            if (state.isInstalling) {
                window.api.cancelInstall().then(() => {
                    state.isInstalling = false;
                    document.getElementById('btn-install-cancel').style.display = 'none';
                    document.getElementById('install-progress-label').textContent = '⏹ Installation cancelled';
                    document.getElementById('install-status-badge').textContent = '⏹ Cancelled';
                    const logOutput = document.getElementById('install-log-output');
                    if (logOutput) logOutput.innerHTML += '\n\n⏹ Installation cancelled.';
                });
            }
        };

        // ─── Deploy Cards ───
        const deploymentProfiles = [
            { id: 'sovereign', name: '🏠 Sovereign AI in a Box', description: 'All AI services on a single server. Perfect for getting started.', phases: [0, 1, 2, 4, 5], recommended: true, endpoint: 'Internal IP (e.g., 192.168.1.100:8069)', features: ['Odoo', 'LangGraph', 'Dynamo', 'llama.cpp', 'GPU Marketplace'] },
            { id: 'router', name: '🔀 Sovereign AI Router', description: 'Routes requests to multiple GPU nodes. No inference.', phases: [0, 1, 2], recommended: false, endpoint: 'Internal IP (e.g., 192.168.1.100:8069)', features: ['Bridge Module', 'Request Routing', 'Node Discovery'] },
            { id: 'production', name: '🌐 Production [External] Website', description: 'Same as "Box" but with public HTTPS access and domain.', phases: [0, 1, 2, 4, 5], recommended: false, endpoint: 'https://your-domain.com', features: ['SSL Certificates', 'Domain DNS', 'Security Hardening', 'Public Access'], advanced: true },
            { id: 'k8s', name: '☸️ Kubernetes Cluster', description: 'Multi-node enterprise deployment with auto-scaling.', phases: [0, 1, 3, 4, 5], recommended: false, endpoint: 'Load balancer IP or domain', features: ['Talos Linux', 'Argo CD', 'KAI Scheduler', 'High Availability'], advanced: true },
            { id: 'custom', name: '⚙️ Custom Deployment', description: 'Select individual phases and components. For experts.', phases: [], recommended: false, endpoint: 'Varies', features: ['Phase Selection', 'Component Control', 'Testing & Debugging'], advanced: true },
        ];

        function renderDeploymentCards() {
            const container = document.getElementById('deployment-cards');
            if (!container) return;
            container.innerHTML = '';
            deploymentProfiles.forEach(profile => {
                const card = document.createElement('div');
                card.className = 'deployment-card';
                if (profile.recommended) card.classList.add('recommended');
                if (profile.advanced) card.classList.add('advanced');
                card.dataset.id = profile.id;
                const badge = profile.recommended ? '<span class="badge-recommended">Recommended</span>' : profile.advanced ? '<span class="badge-advanced">Advanced</span>' : '';
                card.innerHTML = `
                    <div class="card-header">
                        <h4>${escapeHtml(profile.name)}</h4>
                        ${badge}
                    </div>
                    <p class="card-description">${escapeHtml(profile.description)}</p>
                    <div class="card-endpoint">📍 Access: ${escapeHtml(profile.endpoint)}</div>
                    <ul class="card-features">${profile.features.map(f => `<li>✓ ${escapeHtml(f)}</li>`).join('')}</ul>
                `;
                card.addEventListener('click', () => {
                    document.querySelectorAll('.deployment-card').forEach(c => c.classList.remove('selected'));
                    card.classList.add('selected');
                    state.selectedProfile = profile.id;
                    document.getElementById('btn-deploy-next').disabled = false;
                    if (profile.id === 'custom') {
                        document.getElementById('custom-phases').style.display = 'block';
                        renderPhasePicker();
                    } else {
                        document.getElementById('custom-phases').style.display = 'none';
                        state.selectedPhases = profile.phases;
                    }
                    updateDeploySummary();
                });
                container.appendChild(card);
            });
            const defaultCard = container.querySelector('.deployment-card.recommended');
            if (defaultCard) defaultCard.click();
        }

        function renderPhasePicker() {
            const container = document.getElementById('phase-picker');
            if (!container) return;
            const phases = [
                { id: 0, name: 'System Preparation & Hardening', desc: 'Docker, UFW, WireGuard, SSH hardening', time: '5-10 min' },
                { id: 1, name: 'Development Environment (MANDATORY)', desc: 'Python venv, pip, uv, dependencies', time: '2-5 min', mandatory: true },
                { id: 2, name: 'Single-VM Deployment', desc: 'NVIDIA Dynamo, llama.cpp, Docker Compose', time: '10-20 min' },
                { id: 3, name: 'Kubernetes Scaling', desc: 'Talos Linux, Argo CD, KAI Scheduler', time: '15-30 min' },
                { id: 4, name: 'Module Installation', desc: 'Odoo modules (nettrades_core, etc.)', time: '3-5 min' },
                { id: 5, name: 'Monitoring Setup', desc: 'Prometheus, Grafana', time: '3-5 min' },
            ];
            container.innerHTML = phases.map(phase => `
                <div class="phase-item">
                    <label class="phase-label ${phase.mandatory ? 'mandatory' : ''}">
                        <input type="checkbox" name="phase-${escapeHtml(phase.id)}" ${phase.mandatory ? 'checked disabled' : 'checked'} data-phase="${escapeHtml(phase.id)}">
                        <span class="phase-name">${escapeHtml(phase.name)}</span>
                        ${phase.mandatory ? '<span class="phase-mandatory">(Required)</span>' : ''}
                        <span class="phase-time">⏱ ${escapeHtml(phase.time)}</span>
                    </label>
                    <div class="phase-desc">${escapeHtml(phase.desc)}</div>
                </div>
            `).join('');
            container.querySelectorAll('input[type="checkbox"]').forEach(cb => {
                cb.addEventListener('change', () => {
                    const id = parseInt(cb.dataset.phase);
                    if (cb.checked) { if (!state.selectedPhases.includes(id)) state.selectedPhases.push(id); }
                    else { state.selectedPhases = state.selectedPhases.filter(p => p !== id); }
                    updateDeploySummary();
                });
            });
            if (!state.selectedPhases.includes(1)) state.selectedPhases.push(1);
            updateDeploySummary();
        }

        function updateDeploySummary() {
            const profile = deploymentProfiles.find(p => p.id === state.selectedProfile);
            const phases = profile && profile.id !== 'custom' ? profile.phases : state.selectedPhases;
            const sorted = [...phases].sort((a, b) => a - b);
            document.getElementById('summary-profile').textContent = profile ? profile.name : 'None selected';
            document.getElementById('summary-phases').textContent = sorted.length > 0 ? sorted.join(' → ') : 'None selected';
        }

        function updateModuleRecommendations() { detectHardware(); }

        window.startDeployment = function() {
            const environment = document.querySelector('input[name="env"]:checked')?.value || 'development';
            const force = document.getElementById('deploy-force')?.checked || false;
            const auto = document.getElementById('deploy-auto')?.checked || false;
            const upgrade = document.getElementById('deploy-upgrade')?.checked || false;
            const withFinetune = document.querySelector('input[name="module-finetune"]')?.checked || false;
            const withGrove = document.querySelector('input[name="module-grove"]')?.checked || false;
            const withKai = document.querySelector('input[name="module-kai"]')?.checked || false;
            const withRouter = document.querySelector('input[name="module-router"]')?.checked || false;
            const domain = document.getElementById('domain-input')?.value || '';
            if (environment === 'production' && !domain) { showToast('For production deployments, please enter a domain name.', 'warning'); return; }
            const options = {
                profile: state.selectedProfile,
                environment,
                force,
                auto,
                upgrade,
                withFinetune,
                withGrove,
                withKai,
                withRouter,
                domain,
                phases: state.selectedPhases || [],
                resetData: false,
                tenantType: state.selectedTenantType || 'enterprise',
                tenantName: document.getElementById('tenant-name')?.value || 'default',
                backend: state.enterpriseBackend,
                proxyUrl: state.proxyUrl,
                mode: state.mode,
            };
            document.getElementById('deploy-step-2').style.display = 'none';
            document.getElementById('deploy-step-3').style.display = 'block';
            state.isInstalling = true;
            document.getElementById('btn-install-cancel').style.display = 'inline-block';
            window.api.runInstall(options).then((result) => {
                state.isInstalling = false;
                document.getElementById('btn-install-cancel').style.display = 'none';
                if (result.success) {
                    showToast('Deployment completed successfully!', 'success');
                    document.getElementById('install-progress-fill').style.width = '100%';
                    document.getElementById('install-progress-label').textContent = '✅ Installation complete!';
                    document.getElementById('install-status-badge').textContent = '✅ Complete';
                    document.getElementById('install-status-badge').className = 'status-badge status-running';
                } else {
                    showToast(`Deployment failed: ${result.error}`, 'error');
                    document.getElementById('install-progress-fill').style.width = '100%';
                    document.getElementById('install-progress-fill').style.background = '#ff5f57';
                    document.getElementById('install-progress-label').textContent = '❌ Installation failed';
                    document.getElementById('install-status-badge').textContent = '❌ Failed';
                    document.getElementById('install-status-badge').className = 'status-badge status-stopped';
                }
            });
        };

        // ─── Hardware Detection ───
        window.detectHardware = async function() {
            const hardware = await window.api.detectHardware();
            const container = document.getElementById('hardware-info');
            if (!container) return;
            let html = '';
            if (hardware.gpuAvailable && hardware.gpus.length > 0) {
                const gpuSummary = hardware.gpus.map(g => `✅ ${escapeHtml(g.name)} (${escapeHtml(g.memoryTotal)} VRAM)`).join('<br>');
                html += `<div class="hardware-item success">${gpuSummary}</div>`;
            } else {
                html += `<div class="hardware-item warning">⚠️ No GPU detected (CPU mode only)</div>`;
            }
            html += `<div class="hardware-item">💾 ${escapeHtml(hardware.totalMemory)} RAM</div>`;
            html += `<div class="hardware-item">🖥️ ${escapeHtml(hardware.cpuCores)} cores</div>`;
            html += hardware.k8sDetected ? `<div class="hardware-item success">☸️ Kubernetes cluster detected</div>` : `<div class="hardware-item warning">⚠️ No Kubernetes cluster detected</div>`;
            html += hardware.dockerInstalled ? `<div class="hardware-item success">🐳 Docker installed</div>` : `<div class="hardware-item error">❌ Docker not installed</div>`;
            container.innerHTML = html;
            const hasLargeGPU = hardware.gpus.some(g => { const match = g.memoryTotal?.match(/(\d+)/); if (match) return parseInt(match[1]) > 16000; return false; });
            const finetuneCheckbox = document.querySelector('input[name="module-finetune"]');
            if (finetuneCheckbox && hasLargeGPU) finetuneCheckbox.checked = true;
            const kaiCheckbox = document.querySelector('input[name="module-kai"]');
            if (kaiCheckbox && !hardware.k8sDetected) { kaiCheckbox.disabled = true; kaiCheckbox.parentElement.title = 'Requires Kubernetes cluster'; }
            safeSetText('gpu-count', hardware.gpus.length);
            safeSetText('dashboard-gpu-count', hardware.gpus.length);
        };

        // =========================================================================
        // HARDWARE PROFILE PANEL
        // =========================================================================
        // Populated by calling the Python hardware detection module via IPC
        // (window.api.detectHardwareProfile()). Shows CPU, RAM, GPU(s), and
        // the recommended role for this machine (dynamo_worker, rpc_worker,
        // rpc_master, or local_only).
        //
        // The panel is rendered into #hardware-profile-content, which is a
        // <div> in the Deploy tab (see the HTML below).
        //
        // NOTE: this function is intentionally separate from window.detectHardware().
        //   - detectHardware()  (legacy) calls the OLD IPC handler and is used
        //                       by the Deploy tab's hardware-info summary.
        //   - refreshHardwareProfile() calls the NEW IPC handler that shells
        //                       out to src/core/hardware_detection.py, which is
        //                       the single source of truth for hardware detection.
        //   Once the legacy path is retired, they can be merged.
        // =========================================================================
        window.refreshHardwareProfile = async function() {
            const container = document.getElementById('hardware-profile-content');
            if (!container) return;
            container.innerHTML = '<p style="color:#6a7f9a;">Detecting hardware...</p>';

            try {
                const result = await window.api.detectHardwareProfile();
                if (!result.success) {
                    container.innerHTML = `<p style="color:#ff5f57;">Detection failed: ${escapeHtml(result.error)}</p>`;
                    return;
                }

                const p = result.data;
                const roleLabels = {
                    dynamo_worker: '🚀 Dynamo Worker (NVIDIA + NVLink)',
                    rpc_worker:    '🔄 llama.cpp RPC Worker',
                    rpc_master:    '🎛️ RPC Master (Coordinator)',
                    local_only:    '💻 Local Inference Only',
                };

                let gpuHtml = '<em style="color:#6a7f9a;">No GPU detected — CPU-only mode</em>';
                if (p.gpus && p.gpus.length > 0) {
                    gpuHtml = p.gpus.map(g => `
                        <div style="padding:4px 0;">
                            <strong>GPU ${escapeHtml(g.index)}:</strong> ${escapeHtml(g.model)}
                            — ${Math.round(g.memory_mb / 1024)} GB
                            ${g.compute_capability ? `(CC ${escapeHtml(g.compute_capability)})` : ''}
                            ${g.supports_tensor_parallel ? '<span style="color:#28c840;">[NVLink]</span>' : ''}
                        </div>
                    `).join('');
                }

                container.innerHTML = `
                    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;">
                        <div><strong>Hostname:</strong> ${escapeHtml(p.hostname)}</div>
                        <div><strong>Platform:</strong> ${escapeHtml(p.platform)}${p.is_wsl ? ' (WSL2)' : ''}</div>
                        <div><strong>CPU:</strong> ${escapeHtml(p.cpu.model)}</div>
                        <div><strong>Cores:</strong> ${escapeHtml(p.cpu.cores)}</div>
                        <div><strong>Total RAM:</strong> ${Math.round(p.total_ram_mb / 1024)} GB</div>
                        <div><strong>Available RAM:</strong> ${Math.round(p.available_ram_mb / 1024)} GB</div>
                        <div><strong>Disk free:</strong> ${p.disk_free_gb.toFixed(1)} GB</div>
                        <div><strong>Docker:</strong> ${p.has_docker ? '✅' : '❌'}</div>
                        <div><strong>WireGuard:</strong> ${p.has_wireguard ? '✅' : '❌'}</div>
                        <div><strong>RPC server:</strong> ${p.has_rpc_server ? '✅' : '❌'}</div>
                    </div>
                    <hr style="border-color:#1e2a3a;margin:12px 0;">
                    <div>
                        <strong>GPUs:</strong>
                        ${gpuHtml}
                    </div>
                    <hr style="border-color:#1e2a3a;margin:12px 0;">
                    <div>
                        <strong>Recommended role:</strong>
                        <span style="color:#4a8aff;">${escapeHtml(roleLabels[p.recommended_role] || p.recommended_role)}</span>
                    </div>
                `;
            } catch (e) {
                container.innerHTML = `<p style="color:#ff5f57;">Error: ${escapeHtml(e.message)}</p>`;
            }
        };

        // Auto-run when the app finishes loading.
        // Note: this is separate from the main DOMContentLoaded listener above,
        // so it does not interfere with the initial tab render.
        document.addEventListener('DOMContentLoaded', () => {
            setTimeout(refreshHardwareProfile, 1000);
        });

        // ─── Modals ───
        // A function to run once when the open window closes, or another one
        // replaces it (the Tokens tab forgets a new token then).
        let modalCloseHook = null;

        function setModalCloseHook(fn) {
            modalCloseHook = typeof fn === 'function' ? fn : null;
        }

        function runModalCloseHook() {
            const fn = modalCloseHook;
            modalCloseHook = null;
            if (fn) {
                try { fn(); } catch (e) { console.error('modal close hook failed:', e); }
            }
        }

        function showModal(content) {
            runModalCloseHook();
            document.getElementById('modal-content').innerHTML = content;
            document.getElementById('modal-overlay').style.display = 'flex';
        }

        function closeModal() {
            document.getElementById('modal-overlay').style.display = 'none';
            runModalCloseHook();
        }

        document.getElementById('modal-overlay').addEventListener('click', (e) => {
            if (e.target === e.currentTarget) closeModal();
        });


        // ─── Utilities ───


        // ═══════════════════════════════════════════════════════════════════════════
		// NEW HELPERS FOR 2026-10 VIEWS
		// ═══════════════════════════════════════════════════════════════════════════

		// -----------------------------------------------------------------------------
		// escapeForInlineHandler
		// -----------------------------------------------------------------------------
		// Escapes a string so it can be safely embedded inside a double-quoted
		// HTML attribute that contains a single-quoted JavaScript string.
		//
		// The escaping order matters: ampersand first, then quotes, then angle
		// brackets. Doing quotes before ampersands would double-escape entities
		// we introduce.
		//
		// NOTE: This helper should be used sparingly. The preferred pattern for
		// dynamic buttons carrying user data is event delegation (see
		// attachDynamicListeners below), which avoids inline handlers entirely.
		// Use this only when the value is short and known-safe (e.g. a node id
		// generated by the health monitor).
		// -----------------------------------------------------------------------------
		function escapeForInlineHandler(s) {
		    return String(s == null ? '' : s)
		        .replace(/&/g, '&amp;')
		        .replace(/"/g, '&quot;')
		        .replace(/'/g, '&#39;')
		        .replace(/</g, '&lt;')
		        .replace(/>/g, '&gt;');
		}

		// -----------------------------------------------------------------------------
		// formatRelativeTime
		// -----------------------------------------------------------------------------
		// Returns "just now", "12s ago", "3m ago", "2h ago", "3d ago" for a
		// timestamp. Falls back to the raw string if parsing fails.
		// -----------------------------------------------------------------------------
		function formatRelativeTime(isoOrDate) {
		    if (!isoOrDate) return '—';
		    let d;
		    try {
		        d = (isoOrDate instanceof Date) ? isoOrDate : new Date(isoOrDate);
		        if (isNaN(d.getTime())) return String(isoOrDate);
		    } catch {
		        return String(isoOrDate);
		    }
		    const seconds = Math.floor((Date.now() - d.getTime()) / 1000);
		    if (seconds < 5) return 'just now';
		    if (seconds < 60) return `${seconds}s ago`;
		    const minutes = Math.floor(seconds / 60);
		    if (minutes < 60) return `${minutes}m ago`;
		    const hours = Math.floor(minutes / 60);
		    if (hours < 24) return `${hours}h ago`;
		    const days = Math.floor(hours / 24);
		    return `${days}d ago`;
		}

		// -----------------------------------------------------------------------------
		// formatVram
		// -----------------------------------------------------------------------------
		// Converts megabytes to a compact string: 512 MB, 12.0 GB, 384 GB.
		// -----------------------------------------------------------------------------
		function formatVram(mb) {
		    const n = Number(mb) || 0;
		    if (n < 1024) return `${n} MB`;
		    const gb = n / 1024;
		    return gb >= 100 ? `${Math.round(gb)} GB` : `${gb.toFixed(1)} GB`;
		}

		// -----------------------------------------------------------------------------
		// trackClass
		// -----------------------------------------------------------------------------
		// Maps a track name to a CSS class suffix used by .track-indicator and
		// .active-track-card.
		// -----------------------------------------------------------------------------
		function trackClass(track) {
		    const t = (track || '').toLowerCase();
		    if (t === 'rpc') return 'track-rpc';
		    if (t === 'dynamo') return 'track-dynamo';
		    if (t === 'local') return 'track-local';
		    if (t.startsWith('remote')) return 'track-remote';
		    return 'track-none';
		}

		// -----------------------------------------------------------------------------
		// attachDynamicListeners
		// -----------------------------------------------------------------------------
		// Attaches listeners to elements created by innerHTML inside `container`.
		// This is the preferred way to wire up dynamic buttons, because it avoids
		// inline onclick handlers that need HTML-escaped JavaScript strings.
		//
		// Usage:
		//   attachDynamicListeners(container, {
		//     '.btn-copy-token': (el) => { navigator.clipboard.writeText(el.dataset.token); },
		//     '.btn-revoke':     (el) => revokeToken(Number(el.dataset.id)),
		//   });
		// -----------------------------------------------------------------------------
		function attachDynamicListeners(container, bindings) {
		    if (!container) return;
		    for (const [selector, handler] of Object.entries(bindings)) {
		        container.querySelectorAll(selector).forEach(el => {
		            el.addEventListener('click', () => handler(el));
		        });
		    }
        }



        // Escape a value for HTML text or a quoted attribute. Escapes quotes
        // too (the old textContent/innerHTML version did not, so a value in
        // an attribute could break out), and keeps 0 / false.
        function escapeHtml(value) {
            return String(value ?? '').replace(/[&<>"']/g, (c) => ({
                '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
            }[c]));
        }

        // A value as a JavaScript string literal for an inline handler
        // attribute. The page no longer has inline handlers (clicks go
        // through data-action and page-actions.js), so nothing calls it; it
        // can be removed together with its unit test in escape-html.test.js.
        function jsArg(value) {
            return escapeHtml(JSON.stringify(String(value ?? '')));
        }

        function formatSize(bytes) {
            if (bytes < 1024) return `${bytes} B`;
            if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
            if (bytes < 1073741824) return `${(bytes / 1048576).toFixed(1)} MB`;
            return `${(bytes / 1073741824).toFixed(2)} GB`;
        }

        function generatePassword() {
            const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
            let password = '';
            for (let i = 0; i < 24; i++) { password += chars.charAt(Math.floor(Math.random() * chars.length)); }
            return password;
        }

        function loadSettings() {
            window.api.getServerUrl().then(url => {
                const input = document.getElementById('settings-server-url');
                if (input) input.value = url || 'http://localhost';
            });
            window.api.getEnterpriseBackend().then(backend => {
                const select = document.getElementById('settings-enterprise-backend');
                if (select && backend) select.value = backend;
            });
        }

        function refreshInstallLog() {
            const container = document.getElementById('install-log-output');
            if (container) {
                container.innerHTML = state.logs ? escapeHtml(state.logs) : '<div class="log-placeholder">No logs available</div>';
            }
        }

        function clearInstallLog() {
            state.logs = '';
            const container = document.getElementById('install-log-output');
            if (container) container.innerHTML = '<div class="log-placeholder">Logs cleared</div>';
        }

        function copyInstallLog() {
            const text = state.logs || '';
            navigator.clipboard.writeText(text).then(() => showToast('Logs copied to clipboard', 'success'));
        }

        // ─── Toggles ───
        window.toggleGrove = async function() {
            const toggle = document.getElementById('grove-toggle');
            const statusText = document.getElementById('grove-status-text');
            if (toggle.classList.contains('active')) {
                const result = await window.api.stopGrove();
                if (result.success) { toggle.classList.remove('active'); statusText.textContent = 'OFF'; showToast('Grove stopped', 'info'); }
                else { showToast(`Failed to stop Grove: ${result.error}`, 'error'); }
            } else {
                const result = await window.api.startGrove();
                if (result.success) { toggle.classList.add('active'); statusText.textContent = 'ON'; showToast('Grove started', 'success'); }
                else { showToast(`Failed to start Grove: ${result.error}`, 'error'); }
            }
        };

        window.toggleKAI = async function() {
            const toggle = document.getElementById('kai-toggle');
            const statusText = document.getElementById('kai-status-text');
            if (toggle.classList.contains('active')) {
                const result = await window.api.stopKAI();
                if (result.success) { toggle.classList.remove('active'); statusText.textContent = 'OFF'; showToast('KAI Scheduler stopped', 'info'); }
                else { showToast(`Failed to stop KAI: ${result.error}`, 'error'); }
            } else {
                const result = await window.api.startKAI();
                if (result.success) { toggle.classList.add('active'); statusText.textContent = 'ON'; showToast('KAI Scheduler started', 'success'); }
                else { showToast(`Failed to start KAI: ${result.error}`, 'error'); }
            }
        };

        window.toggleFinetune = function() { showToast('Fine-tuning toggle coming soon', 'warning'); };

        // ─── Container auto-refresh ───
        let containerAutoRefresh = true;
        let containerRefreshInterval = null;

        function startContainerAutoRefresh() {
            clearInterval(containerRefreshInterval);
            containerRefreshInterval = setInterval(() => {
                if (containerAutoRefresh) refreshContainers();
            }, 10000);
        }

        window.toggleContainerAutoRefresh = function() {
            containerAutoRefresh = !containerAutoRefresh;
            const toggle = document.getElementById('auto-refresh-toggle');
            if (toggle) toggle.textContent = containerAutoRefresh ? '⏸️ Pause' : '▶️ Resume';
            if (containerAutoRefresh) startContainerAutoRefresh();
            else clearInterval(containerRefreshInterval);
        };

        // ─── Expose to window ───
        window.switchTab = switchTab;
        window.toggleViewLevel = toggleViewLevel;
        // Settings' button: a new check of this computer (no answer passed in).
        // page.js's functions are page globals, hence a different name.
        window.showWelcome = () => openWelcome();
        window.openApp = openApp;
        window.refreshAll = function() { refreshDashboard(); refreshGPUs(); refreshModels(); discoverNodes(); refreshVPN(); refreshQueue(); refreshMonitor(); refreshBackups(); refreshMarketplace(); refreshContainers(); };
        window.detectGPUs = refreshGPUs;
        window.refreshModels = refreshModels;
        window.refreshVPN = refreshVPN;
        window.refreshQueue = refreshQueue;
        window.refreshMonitor = refreshMonitor;
        window.refreshLogs = refreshLogs;
        window.refreshBackups = refreshBackups;
        window.refreshMarketplace = refreshMarketplace;
        window.refreshContainers = refreshContainers;
        window.runSystemCheck = runSystemCheck;
        window.loadEmergencyUsers = loadEmergencyUsers;
        window.loadEmergencyAudit = loadEmergencyAudit;
        window.showModal = showModal;
        window.closeModal = closeModal;
        window.showToast = showToast;
        window.formatSize = formatSize;
        window.escapeHtml = escapeHtml;
        window.detectHardware = detectHardware;
        window.toggleGrove = toggleGrove;
        window.toggleKAI = toggleKAI;
        window.toggleFinetune = toggleFinetune;
        window.toggleContainerAutoRefresh = toggleContainerAutoRefresh;
        window.viewCredentials = viewCredentials;
        window.regenerateCredentials = regenerateCredentials;
        window.clearInstallLog = clearInstallLog;
        window.copyInstallLog = copyInstallLog;
        window.installModule = function(id) {
            showToast(`Installing module ${id}...`, 'info');
            window.api.installModules([id]).then((result) => {
                if (result.success) { showToast(`Module ${id} installed successfully!`, 'success'); renderModules(); }
                else { showToast(`Failed to install module ${id}: ${result.error}`, 'error'); }
            });
        };
        // Secret values are never shown here (#166): the list shows names only,
        // and a rotation's new value is made and kept in the main process.
        window.rotateCredential = async function(key) {
            if (!confirm(`Rotate credential '${key}'?`)) return;
            const result = await window.api.rotateCredential(key);
            if (result.success) { showToast(`Credential ${key} rotated successfully`, 'success'); refreshCredentials(); }
            else { showToast(`Failed to rotate credential: ${result.error}`, 'error'); }
        };
        window.refreshCredentials = refreshCredentials;
        window.renderModules = renderModules;

        // ─── Show the window if not already visible ───
        if (window.api.showWindow) {
            window.api.showWindow();
        }
