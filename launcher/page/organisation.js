// =============================================================================
// FILE: launcher/page/organisation.js
// PURPOSE:
//   The organisation, when this Launcher looks after a Coordinator: the same
//   panels as in its web interface, under Administration. Each asks the
//   Coordinator through the main process, which holds the key.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
/* global h, fill, views, head, empty, ask, reason, operationalMode, webInstead, problem, switchTab,
   ModelRule, PeopleAdmin, GroupsAdmin, WorkspacesAdmin, ExpertsAdmin, KeysAdmin, ConnectionsAdmin, MailAdmin, ProvidersAdmin, BackupsAdmin, UsageView, FairnessAdmin, FirstPage, HoursAdmin, SettingsList, ConversationsAccess, ConversationsAdmin, DiagnosisAdmin, EgressView, NodesAdmin, TrainingAdmin, UpdatesAdmin, WorkflowsAdmin */

async function callCoordinator(method, path, body, workspace) {
    const r = await ask('coordinatorRequest', { method, path, body, workspace });
    return r.ok === undefined ? { ok: false, status: 0, error: reason(r) } : r;
}

/** Our catalogue, for a panel that offers its models. */
const knownModels = async () => (await ask('nodeCatalog')).entries || [];

/** A part of the organisation: its head and its panels. top: something above them. */
const organisation = (title, about, panels, top = null) => function () {
    const inside = h('div', { class: 'stack organisation' }, h('p', { class: 'muted' }, 'Looking…'));
    async function draw() {
        const mode = await ask('operationalModeGet');
        if (mode.scope === 'computer') {
            fill(inside, empty('organisation', 'This Launcher looks after this computer only', 'Your organisation is looked after in the web interface of its Coordinator.'), webInstead());
            return;
        }
        if (!mode.success) { fill(inside, problem('Your organisation can’t be shown', reason(mode), draw), webInstead()); return; }
        const made = panels().map((p) => p.panel({ call: callCoordinator, known: knownModels }));
        fill(inside, ...(top ? [top()] : []), ...made);
        for (const panel of made) panel.refresh();
    }
    draw();
    return h('div', {}, head(title, about), inside);
};

views['org-diagnosis'] = organisation('Diagnosis', 'What works, what doesn’t, and what to do about it.', () => [DiagnosisAdmin]);
views['org-models'] = organisation('Models and mode', 'Where questions may go, and which model answers them.', () => [ModelRule, EgressView], () => operationalMode('organisation'));
views['org-store'] = organisation('Models on the server', 'What a cluster and the server’s own engine can load. Models on this computer are under Models.', () => [ModelsAdmin]);
views['org-training'] = organisation('Train a model', 'Teach a model how your organisation answers. Optional: add it when you need it.', () => [TrainingAdmin]);
views['org-workflows'] = organisation('Workflows', 'Work that the AI does in steps. Build it in a picture, try it, and publish it.', () => [WorkflowsAdmin]);
views['org-network'] = organisation('Private network', 'Devices and NODEs that reach the Coordinator over the internet, through an encrypted network of their own.', () => [WireGuardAdmin]);
views['org-people'] = organisation('People', 'Who is in your organisation, the groups of its departments, how they sign in, the workspaces that they share, and the experts that they can ask.', () => [PeopleAdmin, GroupsAdmin, ProvidersAdmin, WorkspacesAdmin, ExpertsAdmin]);
views['org-keys'] = organisation('API keys', 'Programs use your AI with a key. Each belongs to a person or to a machine.', () => [KeysAdmin]);
views['org-connections'] = organisation('Connections', 'The business systems that the AI may ask, and the mail server for notifications.', () => [ConnectionsAdmin, MailAdmin]);
views['org-conversations'] = organisation('Conversations', 'How long people’s conversations are kept, who may delete them, and who may read them for an audit.', () => [ConversationsAdmin, ConversationsAccess]);
views['org-nodes'] = organisation('Rules for computers', 'Which models people may run on their computers, and where those come from.', () => [NodesAdmin]);
views['org-usage'] = organisation('Usage and fairness', 'How much the models are used, and whether they treat people alike.', () => [UsageView, FairnessAdmin]);
views['org-backups'] = organisation('Backups', 'What the Coordinator saves every night, and a second place for it.', () => [BackupsAdmin]);
views['org-updates'] = organisation('Updates', 'The Coordinator keeps itself up to date. A new major version waits for you.', () => [UpdatesAdmin]);
views['org-settings'] = organisation('Settings', 'The first page that people see, your working hours, and every setting of the Coordinator.', () => [FirstPage, HoursAdmin, SettingsList]);
