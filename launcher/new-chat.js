// =============================================================================
// FILE: launcher/new-chat.js
// PURPOSE:
//   Where a new chat begins on a computer without a graphics card that models
//   can use (#938): with the model of the person's organisation, when there is
//   one. The same question is answered there as quickly as on a computer with a
//   graphics card, and by a larger model.
//
//   WHAT IT NEVER DOES. It changes nothing in a chat that has begun, once the
//   person is writing, or when they chose a model. Somebody who chose one on this
//   computer stays here in later chats too, also after a restart
//   (newChatsHere in config.json); choosing one of the organisation ends that.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
(function (root) {
    'use strict';

    /**
     * The organisation's model that this new chat should begin with, or ''.
     *   values    what the menu offers
     *   list      the answer of node-model-admission, with org
     *   untouched nothing is written, and the person has chosen no model
     */
    function begins(values, list, untouched) {
        if (!untouched || !list.processorOnly || list.newChatsHere || !list.org.success) return '';
        return values.find((v) => v.startsWith('org:')) || '';
    }

    /** Why the chat is where it is, for somebody who didn't choose that; '' when there is nothing to say. */
    function why(chosen, list, untouched) {
        if (!untouched || !list || !list.processorOnly) return '';
        if (chosen.startsWith('org:')) return 'This computer has no graphics card that models can use, so your organisation\'s model answers. To stay on this computer, choose a model with 💻.';
        // Somebody who signed in, and nobody answers there.
        if (chosen.startsWith('node:') && list.org.signedIn && !list.org.success && !list.newChatsHere) return 'Your organisation\'s models can\'t be reached now, so a model on this computer answers. It is slower.';
        return '';
    }

    const api = { begins, why };
    root.NewChat = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
