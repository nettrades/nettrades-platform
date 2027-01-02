// =============================================================================
// FILE: launcher/preload.js
// PURPOSE:
//   The only way from the page to the main process: window.api has a function
//   for each request below, and nothing else. The page can't reach Node.js,
//   files or programs. The main process checks who asks (registerSafe in
//   main/context.js) and what is asked, in each handler.
//
//   To add one: registerSafe('do-it', ...) in a file of main/, a line here.
//   test/ipc-channels.test.js finds a line without a handler, a handler
//   without a line, and a line that the page doesn't use.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

// What the page calls: the name of the channel. All that the page passes on
// goes to the handler, and its answer comes back.
const REQUESTS = {
    // This computer and this program (main/computer.js, screens.js, window.js)
    getPlatform: 'get-platform',
    computerState: 'computer-state',
    openExternal: 'open-external',
    viewLevelGet: 'view-level-get',
    viewLevelSet: 'view-level-set',
    themeGet: 'theme-get',
    themeSet: 'theme-set',
    firstRunGet: 'first-run-get',
    firstRunSet: 'first-run-set',
    installWSL: 'install-wsl',
    installUbuntu: 'install-ubuntu',

    // Updates of the Launcher (main/updates.js)
    getUpdateStatus: 'get-update-status',
    updateStateGet: 'update-state-get',
    checkForUpdate: 'check-for-update',
    installUpdateNow: 'install-update-now',
    updateApprove: 'update-approve',
    updatePlanGet: 'update-plan-get',
    updatePlanSet: 'update-plan-set',

    // The NODE: its models, chats, keys and policy (main/node*.js, model-search.js)
    nodeStatus: 'node-status',
    nodeInstallService: 'node-install-service',
    nodeCatalog: 'node-catalog',
    nodeCatalogDownload: 'node-catalog-download',
    nodeDownloads: 'node-downloads',
    nodeDownloadPause: 'node-download-pause',
    nodeDownloadResume: 'node-download-resume',
    nodeDownloadRemove: 'node-download-remove',
    nodeModelAdmission: 'node-model-admission',
    newChatsHere: 'new-chats-here',
    nodeModelDelete: 'node-model-delete',
    nodeModelSettings: 'node-model-settings',
    nodeModelSettingsSave: 'node-model-settings-save',
    nodeLoadModel: 'node-load-model',
    nodeUnloadModel: 'node-unload-model',
    nodeAdmissionSettingsGet: 'node-admission-settings-get',
    nodeAdmissionSettingsSet: 'node-admission-settings-set',
    hfSearch: 'hf-search',
    hfFiles: 'hf-files',
    hfDownload: 'hf-download',
    hfSearchSettingsGet: 'hf-search-settings-get',
    hfSearchSettingsSet: 'hf-search-settings-set',
    spellingGet: 'spelling-get',
    spellingSet: 'spelling-set',
    spellingForget: 'spelling-forget',
    downloadSitesGet: 'download-sites-get',
    downloadSitesSet: 'download-sites-set',
    nodeChatStream: 'node-chat-stream',
    connectedTools: 'connected-tools',
    chatStop: 'chat-stop',
    nodeConversations: 'node-conversations',
    nodeConversation: 'node-conversation',
    nodeConversationSave: 'node-conversation-save',
    nodeConversationDelete: 'node-conversation-delete',
    nodeConversationsDelete: 'node-conversations-delete',
    nodePresets: 'node-presets',
    nodePresetSave: 'node-preset-save',
    nodePresetDelete: 'node-preset-delete',
    nodeAgentGet: 'node-agent-get',
    nodeAgentAdd: 'node-agent-add',
    nodeAgentRemove: 'node-agent-remove',
    nodeAgentCalls: 'node-agent-calls',
    nodeAgentChanges: 'node-agent-changes',
    nodeDocuments: 'node-documents',
    nodeDocumentsAdd: 'node-documents-add',
    nodeFileText: 'node-file-text',
    nodeDocumentRemove: 'node-document-remove',
    nodeDocumentPassage: 'node-document-passage',
    nodeMeaningGet: 'node-meaning-get',
    nodeMeaningRemove: 'node-meaning-remove',
    nodePrograms: 'node-programs',
    nodeProgramPut: 'node-program-put',
    nodeProgramRemove: 'node-program-remove',
    nodeProgramCheck: 'node-program-check',
    nodeProgramApprove: 'node-program-approve',
    nodeProgramUse: 'node-program-use',
    nodeQuestions: 'node-questions',
    nodeQuestionAnswer: 'node-question-answer',
    nodeKeysList: 'node-keys-list',
    nodeKeyCreate: 'node-key-create',
    nodeKeyRevoke: 'node-key-revoke',
    nodePolicyGet: 'node-policy-get',
    nodePolicySet: 'node-policy-set',
    nodeSellingEligibility: 'node-selling-eligibility',
    nodeWireGuardStatus: 'node-wireguard-status',
    nodeWireGuardAction: 'node-wireguard-action',

    // A Coordinator, wherever it is (main/server-address.js, coordinator.js, join-tokens.js)
    signInState: 'sign-in-state',
    signInBegin: 'sign-in-begin',
    signInCancel: 'sign-in-cancel',
    signOut: 'sign-out',
    confirmPersonBegin: 'confirm-person-begin',
    confirmPersonEnd: 'confirm-person-end',
    getServerUrl: 'get-server-url',
    saveServerUrl: 'save-server-url',
    getHubConfig: 'get-hub-config',
    saveHubConfig: 'save-hub-config',
    coordinatorModels: 'coordinator-models',
    coordinatorChatStream: 'coordinator-chat-stream',
    organisationChats: 'organisation-chats',
    organisationChatsSearch: 'organisation-chats-search',
    organisationChat: 'organisation-chat',
    organisationChatDelete: 'organisation-chat-delete',
    organisationChatFiles: 'organisation-chat-files',
    organisationFileText: 'organisation-file-text',
    chatInvoke: 'chat-invoke',
    operationalModeGet: 'operational-mode-get',
    operationalModeSet: 'operational-mode-set',
    coordinatorRequest: 'coordinator-request',
    getPlatformGPUs: 'get-platform-gpus',
    getClusterState: 'get-cluster-state',
    switchCluster: 'switch-cluster',
    getRoutingEvents: 'get-routing-events',
    getActiveTrack: 'get-active-track',
    listTokens: 'list-tokens',
    createToken: 'create-token',
    revokeToken: 'revoke-token',
    saveEnrolmentToken: 'save-enrolment-token',
    forgetEnrolmentToken: 'forget-enrolment-token',

    // A Coordinator on this computer (main/deploy.js, containers.js, backups.js, docker-models.js)
    deployLook: 'deploy-look',
    deployPlan: 'deploy-plan',
    deployGo: 'deploy-go',
    deployCancel: 'deploy-cancel',
    deployStatus: 'deploy-status',
    deploySaveChoice: 'deploy-save-choice',
    deployLoadChoice: 'deploy-load-choice',
    coordinatorUpdates: 'coordinator-updates',
    coordinatorNewPassword: 'coordinator-new-password',
    listContainers: 'list-containers',
    startContainer: 'start-container',
    stopContainer: 'stop-container',
    restartContainer: 'restart-container',
    startAllContainers: 'start-all-containers',
    stopAllContainers: 'stop-all-containers',
    containerLogs: 'container-logs',
    listBackups: 'list-backups',
    listModels: 'list-models',
    downloadModel: 'download-model',
    uploadModel: 'upload-model',
};

// What the main process tells the page by itself. Each function takes one
// that is called with the news, and returns one that ends it.
const NEWS = {
    onDeployEvent: 'deploy-event',
    onChatText: 'chat-text',
    onNodeQuestions: 'node-questions',
    onSignIn: 'sign-in',
    onConfirmPerson: 'confirm-person',
    onUpdateStatus: 'update-status',
};

const api = {};
for (const [name, channel] of Object.entries(REQUESTS)) api[name] = (...args) => ipcRenderer.invoke(channel, ...args);
for (const [name, channel] of Object.entries(NEWS)) {
    api[name] = (callback) => {
        const listener = (_event, data) => callback(data);
        ipcRenderer.on(channel, listener);
        return () => { ipcRenderer.removeListener(channel, listener); };
    };
}
contextBridge.exposeInMainWorld('api', api);
