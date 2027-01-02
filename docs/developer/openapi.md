# NETTRADES LangGraph Agent

AI orchestration service for autonomous enterprise platform

# Base URL


| URL | Description |
|-----|-------------|


# APIs

## GET /.well-known/oauth-protected-resource

Protected Resource





### Responses

#### 200


Successful Response








## GET /.well-known/oauth-protected-resource/mcp

Where To Sign In

Where a person signs in for an MCP client (RFC 9728).




### Responses

#### 200


Successful Response








## GET /api/wireguard/owners

Wireguard Owners



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| q | string | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /api/wireguard/peers.conf

Wireguard Peers Conf



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| network | string | False |  |


### Responses

#### 200


Successful Response


string







#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /api/wireguard/screen

Wireguard Screen



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| q | string | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /api/wireguard/status

Wireguard Status





### Responses

#### 200


Successful Response








## GET /api/wireguard/users

Wireguard List Users



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| include_revoked | boolean | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /api/wireguard/users

Wireguard Create User





### Request Body

[PeerRequest](#peerrequest)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /api/wireguard/users/{peer_id}

Wireguard Revoke User



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| peer_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /application-keys

Find Application Keys

The keys that the caller may see, those in use or those that ended.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| q | string | False |  |
| ended | boolean | False |  |
| mine | boolean | False |  |
| principal_id |  | False |  |
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /application-keys

Create Application Key

Make a key. It is in this answer only.




### Request Body

[routes__application_keys___Create](#routes__application_keys___create)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /application-keys/{key_id}/revoke

Revoke Application Key

Revoke a key. It stops at once, for good.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| key_id | string | True |  |


### Request Body









### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /assistants

List Assistants

Stub endpoint for agent-chat-ui to list available assistants.

Returns a single assistant (supervisor) with its ID and name.




### Responses

#### 200


Successful Response








## GET /audit

List Changes

What was changed, by whom and when, the newest first.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| domain |  | False |  |
| target |  | False |  |
| changed_by |  | False |  |
| since |  | False |  |
| until |  | False |  |
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /audit/check

Read Check





### Responses

#### 200


Successful Response








## POST /audit/check

Check Now





### Responses

#### 202


Successful Response








## POST /audit/explain

Explain Findings





### Request Body

[_Reason](#_reason)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /audit/export

Export Changes

The record of a period, signed, to be handed over.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| since | string | True |  |
| until | string | True |  |
| domain |  | False |  |
| about |  | False |  |


### Responses

#### 200


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /backups

Read Backups

What backups there are, where they go, and what the last order did.




### Responses

#### 200


Successful Response








## DELETE /backups/orders

Cancel Order

Takes an order back that the server hasn't come for.




### Responses

#### 200


Successful Response








## POST /backups/orders

Order

An order for the server's next visit, within a minute: {"what"} is test,
use, forget or run. For test and use also {"place", "own"}, and what the
place needs of {"password", "user", "secret"}. These three are encrypted
for the server at once and never read back.




### Responses

#### 202


Successful Response








## GET /cluster/{cluster_id}

Cluster State

Return the layer assignment and topology for a cluster, with the
health monitor's live node state.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| cluster_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /connected-changes

Read



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /connected-changes

Propose





### Request Body

[_Proposal](#_proposal)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /connected-changes/{change_id}/approve

Approve



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| change_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /connected-changes/{change_id}/refuse

Refuse



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| change_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /connected-tools

Offered



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| changes | boolean | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /connected-tools

Ask





### Request Body

[_Question](#_question)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /connections

Read All





### Responses

#### 200


Successful Response








## POST /connections

Connect





### Responses

#### 201


Successful Response








## DELETE /connections/{name}

Disconnect



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /connections/{name}

Change



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Request Body

[_Use](#_use)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /connections/{name}/access

Renew



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /connections/{name}/test

Test



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /connections/{name}/views

Views



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |
| q | string | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversation-access

Every Access

Who may read whose conversations now, why and until when.




### Responses

#### 200


Successful Response








## POST /conversation-access

Give Access

Let one person read. All administrators and auditors are told.




### Request Body

[Access](#access)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversation-access/mine

My Access

What the person who asks may read.




### Responses

#### 200


Successful Response








## DELETE /conversation-access/{access_id}

End Access

End it, at once.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| access_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversation-access/{access_id}/conversations

List With Access

The conversations that this access is for, the last one first.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| access_id | string | True |  |
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversation-access/{access_id}/conversations/{of}/{conversation_id}

Read With Access

One conversation of the person `of`: every message and every version.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| access_id | string | True |  |
| of | string | True |  |
| conversation_id | string | True |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversation-access/{access_id}/download

Download With Access

All of them with the files, if the access allows a copy.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| access_id | string | True |  |


### Responses

#### 200


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversation-rules

Read Rules

The rules, those that count until new ones do, and the holds.




### Responses

#### 200


Successful Response








## PUT /conversation-rules

Change Rules

All of the rules. When they would delete more, they wait.




### Request Body

[routes__conversation_rules__Change](#routes__conversation_rules__change)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /conversation-rules/holds

New Hold

Keep what people, workspaces and days have in common, from now on.




### Request Body

[Hold](#hold)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /conversation-rules/holds/{hold_id}/end

End Hold

End a hold, in seven days, and say why.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| hold_id | string | True |  |


### Request Body

[End](#end)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /conversation-rules/holds/{hold_id}/go-on

Hold Goes On

It doesn't end after all.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| hold_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /conversation-rules/preview

What Would Be Deleted

How many more conversations these rules would delete, by their age today.




### Request Body

[Look](#look)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /conversations

Delete All Conversations

Delete all of the person's conversations. all=true, so that nobody does
it by leaving something out.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| all | boolean | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversations

List Conversations

The person's own. Also those in a project that they aren't in any more,
because what they wrote stays theirs.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |
| before |  | False |  |
| project |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /conversations

New Conversation





### Request Body

[routes__conversations__New](#routes__conversations__new)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversations/download

Download All

Everything that is stored of the person's conversations.




### Responses

#### 200


Successful Response




## GET /conversations/rules

Rules Of My Conversations

For each of the person's workspaces, and for conversations with models
and with agents: keep_days, delete_days (null: never) and people_delete
(yes, list: only from their own list, no). reads_others: an administrator
allowed this person to read some of others (GET /conversation-access/mine).




### Responses

#### 200


Successful Response








## GET /conversations/search

Search Conversations



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| text | string | True |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /conversations/upload

Upload Conversation

Store a conversation that a browser kept until now: {"title",
"created_at", "messages": [{"role", "content", "model"}]}.




### Request Body

object







### Responses

#### 201


Successful Response








## GET /conversations/web

May Search The Web

Whether the person can begin a chat that searches the web here.




### Responses

#### 200


Successful Response








## DELETE /conversations/{conversation_id}

Delete Conversation

Delete a conversation. The person can't open it from then on; how long
the organisation keeps it, GET /conversations/rules says.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| conversation_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversations/{conversation_id}

One Conversation



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| conversation_id | string | True |  |
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PATCH /conversations/{conversation_id}

Change Conversation



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| conversation_id | string | True |  |


### Request Body

[routes__conversations__Change](#routes__conversations__change)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversations/{conversation_id}/download

Download One



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| conversation_id | string | True |  |


### Responses

#### 200


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /conversations/{conversation_id}/messages/{number}

One Message



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| conversation_id | string | True |  |
| number | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /conversations/{conversation_id}/messages/{number}/marks

Mark Message



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| conversation_id | string | True |  |
| number | integer | True |  |


### Request Body

[Marks](#marks)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /conversations/{conversation_id}/project

Put Conversation Into Project

Put a chat into a project of its workspace, or take it out. It counts from
the next question on. The chat stays the person's own.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| conversation_id | string | True |  |


### Request Body

[InProject](#inproject)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /diagnosis

Read Diagnosis

Every check with its outcome: works, limited, fails, not_known or
not_used. "because" names the check that is the cause.




### Responses

#### 200


Successful Response








## POST /diagnosis/checks

Check Again

Test the connected systems and the installation on the server now.
"checking" is true until both are done, ten minutes at most for the server.




### Responses

#### 202


Successful Response








## PUT /diagnosis/details

Change Details

More detail for developers, for one hour: times, versions and the
technical answers. Everybody who can read the page sees it.




### Request Body

[Details](#details)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /diagnosis/support-file

Delete Support File

Deletes it from the Coordinator. A copy that somebody saved stays.




### Responses

#### 200


Successful Response








## GET /diagnosis/support-file

Read Support File

The support file with its whole text, or whether the server is making one.
"failed": it couldn't. "late": it hasn't brought it in 15 minutes.




### Responses

#### 200


Successful Response








## POST /diagnosis/support-file

Make Support File

Has the server make a new one with its next visit, within a minute. It
takes the place of the one that is there. NETTRADES sends it nowhere.




### Request Body

[SupportFile](#supportfile)







### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /documents

List Documents

The documents of the workspace, or of one project, the newest first.
state, reason: how far each is, as in GET /documents/{file_id}.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |
| before |  | False |  |
| project |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /documents/read

Read Document

The text of the document in the body. cut: there was more text than is
read. without_text: the pages that have none, such as scans.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Request Body

string







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /documents/search

Search Documents

The passages of the workspace's documents that have most to do with the
question, the best first.




### Request Body

[Search](#search)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /documents/{file_id}

Document State

Whether an uploaded document can be found, and if not, why.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| file_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /egress

Read Egress



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| days | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /egress/export

Export Egress



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| days | integer | False |  |


### Responses

#### 200


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /files

List Files

The files of the workspace, or of one project, the newest first.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| kind |  | False |  |
| limit | integer | False |  |
| before |  | False |  |
| project |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /files

Upload File

Store the body as a file. Its type is found from its content.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| kind | string | True |  |
| name | string | True |  |
| keep_days |  | False |  |
| project |  | False |  |


### Request Body

string







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /files/{file_id}

Delete File

Delete a file. Nobody can open it from then on.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| file_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /files/{file_id}

File Details

What is known about a file.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| file_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /files/{file_id}/content

Download File

The file, as a download: a browser never shows it as a page.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| file_id | string | True |  |


### Responses

#### 200


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /first-page

Get First Page

What people see at the Coordinator's address.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| have |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /first-page

Change First Page

Change what people see. Returns it as it is now.




### Responses

#### 200


Successful Response








## GET /governance/fairness

Read Overview





### Responses

#### 200


Successful Response








## GET /governance/fairness/results

Read History



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| model | string | True |  |
| set_id | string | True |  |
| before |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /governance/fairness/results

Start Check





### Request Body

[_Start](#_start)







### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /governance/fairness/results/{result_id}

Read Result



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| result_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /governance/fairness/results/{result_id}/decision

Decide



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| result_id | integer | True |  |


### Request Body

[routes__fairness___Decision](#routes__fairness___decision)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /governance/fairness/sets

Add Set





### Request Body

[_Set](#_set)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /governance/fairness/sets/{set_id}

Remove Set



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| set_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /governance/fairness/sets/{set_id}

Read Set



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| set_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /governance/fairness/sets/{set_id}

Change Set



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| set_id | string | True |  |


### Request Body

[_Set](#_set)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /groups

Find Groups

The groups, by name, with how many people are in each and what it opens.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| q | string | False |  |
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /groups

Create Group

Make a group. Nobody is in it, and it opens nothing yet.




### Request Body

[_Name](#_name)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /groups/{group_id}

Delete Group

Remove a group. Its people lose what only this group opened.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| group_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /groups/{group_id}

Rename Group

Give a group another name.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| group_id | string | True |  |


### Request Body

[_Name](#_name)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /groups/{group_id}/people

List Group People

The people in a group, by name.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| group_id | string | True |  |
| q | string | False |  |
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /groups/{group_id}/workspaces/{workspace_id}

Close Workspace

The group doesn't open the workspace any more.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| group_id | string | True |  |
| workspace_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /groups/{group_id}/workspaces/{workspace_id}

Open Workspace

The people of the group are members of the workspace too.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| group_id | string | True |  |
| workspace_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /health

Health Check

Liveness probe: the process is up and answering. Always 200.

Use /ready to know whether it can serve (its databases answer).




### Responses

#### 200


Successful Response








## GET /identity/applications/grafana

Grafana

Who this is in Grafana, for its sign-in (GF_AUTH_GENERIC_OAUTH_API_URL).




### Responses

#### 200


Successful Response








## GET /identity/invitations

List Invitations

The invitations that can still be used, the newest first.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| after |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/invitations

Create Invitation

Invite an address with a role, and make its account.




### Request Body

[_Invitation](#_invitation)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/invitations/accept

Accept Invitation

Whoever is signed in uses the invitation of a personal link. "joined" is
false when they belong to the organisation already; the link stays unused.




### Request Body

[_Accept](#_accept)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /identity/invitations/{invitation_id}

Revoke Invitation

The invitation can't be used any more.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| invitation_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/invitations/{invitation_id}/link

New Link For Invitation

A new link for somebody who has not used theirs. The one before stops.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| invitation_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/invitations/{invitation_id}/mail

Mail Invitation Again

The invitation by e-mail again. A first password from before stops.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| invitation_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/invitations/{invitation_id}/password

New Password For Invitation

A new first password for somebody who has not signed in yet.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| invitation_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /identity/join-requests

Read Join Requests



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/join-requests/decide

Decide Join Requests





### Request Body

[routes__joining___Decision](#routes__joining___decision)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /identity/me

Identity Me





### Responses

#### 200


Successful Response








## GET /identity/people

Find People

People by the start of a word of their name, or of their address.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| q | string | False |  |
| role |  | False |  |
| closed | boolean | False |  |
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /identity/people/{principal_id}/access

Access Of

What a person can open, and which group each right comes from.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/people/{principal_id}/disable

Disable Person

Close a person's account: no access from now on, their sessions end and
their application keys are revoked.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Request Body









### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/people/{principal_id}/enable

Enable Person

Open a closed account again, with the roles and workspaces it had.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /identity/people/{principal_id}/erasure

What Erasing Does

What goes when the person's data are deleted, and what stays and why.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/people/{principal_id}/erasure

Erase Person

Delete what the platform knows about somebody whose account is closed,
in the background. It can't be undone.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Request Body









### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /identity/people/{principal_id}/groups

Set Groups

The person is in these groups and no others.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Request Body

[_Groups](#_groups)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/people/{principal_id}/password

New Password For Person

A new first password for somebody who forgot theirs. Their sessions end.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /identity/people/{principal_id}/roles

Set Roles

Give a person exactly these roles.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Request Body

[_Roles](#_roles)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /identity/providers

Read Providers





### Responses

#### 200


Successful Response








## DELETE /identity/providers/{kind}

Remove Provider



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| kind | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /identity/providers/{kind}

Save Provider



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| kind | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /identity/providers/{kind}/joining

Choose Who Joins



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| kind | string | True |  |


### Request Body

[_Who](#_who)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /identity/providers/{kind}/state

Change State



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| kind | string | True |  |


### Request Body

[_State](#_state)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /identity/service-accounts

Find Service Accounts

The service accounts, with their workspaces.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| q | string | False |  |
| disabled | boolean | False |  |
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/service-accounts

Create Service Account

Make a service account, for the application keys of a machine.




### Request Body

[routes__service_accounts___Create](#routes__service_accounts___create)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /identity/service-accounts/{principal_id}/disable

Disable Service Account

Disable a service account and revoke its application keys.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| principal_id | string | True |  |


### Request Body









### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /inference-providers

List Inference Providers





### Responses

#### 200


Successful Response








## POST /inference-providers

Register Inference Provider





### Responses

#### 201


Successful Response








## DELETE /inference-providers/{name}

Remove Inference Provider



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /inference-providers/{name}/disable

Disable Inference Provider



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /inference-providers/{name}/enable

Enable Inference Provider



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /inference-providers/{name}/test

Test Inference Provider



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /inference/engines

Get Engines

The engines: state, load and measurements.




### Responses

#### 200


Successful Response








## POST /inference/route-preview

Preview Route

Which model and engine would serve such a request now, and why not the
others.




### Request Body

[_Sample](#_sample)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /invoke

Invoke

Main inference endpoint.

This endpoint receives a user message, processes it through the LangGraph
supervisor, and returns the result.

Authentication:
- An application key with the "agents" scope (#179), checked by the
  router's identity.access.require_access dependency, which keeps the
  caller on request.state.caller. The run is then in the key's
  workspace, whatever the body says.
- Or the service key in 'X-API-Key', which must match the
  LANGGRAPH_API_KEY environment variable.

Error responses:
- 400: malformed JSON body
- 401: missing or invalid API key
- 404: the model that the request names isn't here
- 422: missing required field
- 500: the agents could not finish it; the log says why
- 503: nothing may answer now, with the reason; or only the RPC cluster
       has the model of this request, and it is away for a moment. The
       Retry-After header says when to ask again.

While the RPC cluster is away, no other model answers in its place
unless the administrator allows it: people couldn't tell, and would take
a different answer for a fault. The cluster is usually back within a
minute, because it starts again with the computers that are left. The
conversation is kept: the same thread_id goes on after its last complete
answer.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| x-api-key |  | False | API key for authentication |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /jobs

List Jobs

Every background job, with its settings and last run.




### Responses

#### 200


Successful Response








## PUT /jobs/{name}

Change Job

Switch a regular job on or off, and set how often it runs.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Request Body

[routes__jobs___Settings](#routes__jobs___settings)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /jobs/{name}/run

Run Job

Run a regular job now, once.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /jobs/{name}/runs

List Runs

The last runs of a job.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /knowledge/search

Search

Earlier answers to a similar question, the best first; often none.




### Request Body

[SearchBody](#searchbody)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /mail

Read Server





### Responses

#### 200


Successful Response








## PUT /mail/sender

Change Sender





### Request Body

[_Sender](#_sender)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /mail/server

Forget Server





### Responses

#### 204


Successful Response




## PUT /mail/server

Enter Server





### Responses

#### 200


Successful Response








## POST /mail/test

Send Test Message





### Responses

#### 200


Successful Response








## POST /mcp

Mcp

One request of the Model Context Protocol, as JSON-RPC 2.0.




### Responses

#### 200


Successful Response








## DELETE /memories

Forget Everything

Delete everything that is remembered in this workspace. all=true, so
that nobody does it by leaving something out.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| all | boolean | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /memories

My Memory

allowed: by the organisation; wanted: by the person; on: both.




### Responses

#### 200


Successful Response








## POST /memories

Remember

Remember one thing. memory_id is null when it was there already.




### Request Body

[routes__memories__New](#routes__memories__new)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /memories/choice

Turn My Memory On Or Off

Off: nothing is used or added, and what is there stays until the person
deletes it.




### Request Body

[Choice](#choice)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /memories/download

Download My Memory





### Responses

#### 200


Successful Response








## POST /memories/upload

Upload A Memory

Remember what another assistant gave out: a text with one thing on each
line, or its JSON. The answer says how many were added, how many were there
already, how many are too long, and how many found no room.




### Request Body

[Upload](#upload)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /memories/{memory_id}

Forget One



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| memory_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /memories/{memory_id}

Change A Memory



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| memory_id | string | True |  |


### Request Body

[Text](#text)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /metrics

Metrics

Prometheus metrics endpoint.

This endpoint exposes all Prometheus metrics for scraping by a Prometheus
server. It includes request counts, durations, and any other metrics
registered with the Prometheus registry.




### Responses

#### 200


Successful Response








## GET /model-rules

Get Model Rules

Which model answers: the rules, and what they can choose from.




### Responses

#### 200


Successful Response








## GET /model-rules/changes

Get Model Rule Changes

Who changed which rule, when, and what it was before.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /model-rules/{scope}

Delete Model Rule

Take a rule away.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| scope | string | True |  |
| version |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /model-rules/{scope}

Put Model Rule

Decide which model answers. It applies at once here, and within
seconds at the other replicas.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| scope | string | True |  |
| even_if_not_served | boolean | False |  |
| version |  | False |  |


### Request Body

[_Rule](#_rule)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /model-store

Read Models

Which models are on the server, which can be downloaded, and what the
last order did.




### Responses

#### 200


Successful Response








## DELETE /model-store/orders

Take Back

Takes an order back that the server hasn't come for.




### Responses

#### 200


Successful Response








## POST /model-store/orders

Order

An order for the server's next visit, within a minute. search needs words,
files a repository (owner/name), get the id of a model of the catalogue or a
file of a repository (owner/name/file.gguf), delete a file on the server,
speech the id of a speech model.




### Request Body

[ModelOrder](#modelorder)







### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /my-connections

Read





### Responses

#### 200


Successful Response








## DELETE /my-connections/{name}

Disconnect



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /my-connections/{name}

Connect



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /node-policy

Get Node Policy

The NODEs' policy. 503 if it can't be read (the NODEs then get every
API format off).




### Responses

#### 200


Successful Response








## PUT /node-policy

Put Node Policy

Change the NODEs' policy; it reaches each NODE with its next heartbeat.




### Request Body

[_NodePolicyRequest](#_nodepolicyrequest)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /nodes

List Nodes

List every node registered with the health monitor, with its current
health state and metrics, whether it answers for other people (#611), and
with which model it is kept ready for that (#939). models: those that a
computer can keep ready.




### Responses

#### 200


Successful Response








## POST /nodes/enrol

Enrol Node

Enrol a NODE with an enrolment token and its Ed25519 public key.

The worker address recorded for the NODE is the address this request
comes from (the NODE's WireGuard address when it enrols through the
tunnel). The NODE cannot choose it. Behind a reverse proxy, uvicorn
must be started with --proxy-headers and --forwarded-allow-ips set to
that proxy only, or every NODE would get the proxy's address.




### Request Body

[_EnrolRequest](#_enrolrequest)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /nodes/enrolment-tokens

List Enrolment Tokens

The enrolment tokens, newest first: the open ones (not used, expired
or revoked), or with include_closed=true every one. Never the token,
which is not stored.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| include_closed | boolean | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/enrolment-tokens

Create Enrolment Token

Create a single-use enrolment token for one NODE.

The token is in this response only; it cannot be read back later.




### Request Body

[_EnrolmentTokenRequest](#_enrolmenttokenrequest)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/enrolment-tokens/{token_id}/revoke

Revoke Enrolment Token

Revoke an open enrolment token, so no NODE can enrol with it; 404 if
it isn't open. A NODE that already joined is revoked with
POST /nodes/{node_key}/revoke.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| token_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/heartbeat

Node Heartbeat

Record an inbound heartbeat from a NODE.

Sent every 10 seconds by enrolled NODEs (the Go daemon's coordlink).
Updates the in-memory NodeHealth entry for this node. Which node it is
comes from the verified, signed token (see the section comment above).


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| authorization |  | False |  |


### Request Body

[_HeartbeatRequest](#_heartbeatrequest)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/models

Node Model List

The models that this NODE can get from the Coordinator.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| authorization |  | False |  |


### Request Body

[_NodeModelsRequest](#_nodemodelsrequest)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/models/file

Node Model File

A model, from the byte `start` on.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| authorization |  | False |  |


### Request Body

[_NodeModelFileRequest](#_nodemodelfilerequest)







### Responses

#### 200


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/work

Node Work Offer

The next question for this NODE, which has loaded the model. The header
X-NETTRADES-Busy says how many answers it writes already.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| authorization |  | False |  |
| x-nettrades-busy | integer | False |  |


### Request Body

[_NodeWorkRequest](#_nodeworkrequest)







### Responses

#### 200


Successful Response








#### 204


no question came in time




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/work/answer

Node Work Answer

What the NODE answers, while it is written. The job's ID, which only this
NODE got, says which question it is for.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| x-nettrades-job | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /nodes/{node_id}/health

Get Node Health

Get the health status of a single node by its node_id.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| node_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /nodes/{node_key}/answers

Set Node Answers

Whether this computer answers questions of other people in the
organisation (node_work.py), and the model that it keeps ready for them,
with nobody at it (#939). Whoever manages it could read them.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| node_key | string | True |  |


### Request Body

[_NodeAnswers](#_nodeanswers)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /nodes/{node_key}/revoke

Revoke Node

Revoke one NODE's credential; 404 if it has none or is already revoked.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| node_key | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /notifications

List Notifications



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| unread_only | boolean | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /notifications/mail

What Comes By Mail





### Responses

#### 200


Successful Response








## PUT /notifications/mail

Choose What Comes By Mail





### Request Body

[_ByMail](#_bymail)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /notifications/read-all

Read All Notifications





### Responses

#### 200


Successful Response








## GET /notifications/unread

Count Unread Notifications

How many are new. Open pages ask this again and again.




### Responses

#### 200


Successful Response








## POST /notifications/{notification_id}/read

Read Notification



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| notification_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /operational-mode

Get Operational Mode

The operational mode in force. Unreadable means 100% Sovereign AI.




### Responses

#### 200


Successful Response








## PUT /operational-mode

Put Operational Mode

Change the operational mode; the response is the mode now in force.




### Request Body

[_OperationalModeRequest](#_operationalmoderequest)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /projects

My Projects

The projects that the person is in, the newest first. next goes into
before for the next page.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /projects

New Project

Whoever makes a project manages it.




### Request Body

[Project](#project)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /projects/without-manager

Projects Without A Manager

For an administrator, who can name a manager for them or delete them. The
name and the number of members, and nothing that is in them.




### Responses

#### 200


Successful Response








## DELETE /projects/{project_id}

Delete A Project

With its documents. The chats stay with the people they belong to.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| project_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /projects/{project_id}

One Project



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| project_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /projects/{project_id}

Change A Project

All of what it says. 409 when somebody changed it since version.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| project_id | string | True |  |


### Request Body

[routes__projects__Changed](#routes__projects__changed)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /projects/{project_id}/members

Members Of A Project



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| project_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /projects/{project_id}/members/{who}

Take Out A Member

A manager takes somebody out; everybody can leave. What they added to the
project stays.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| project_id | string | True |  |
| who | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /projects/{project_id}/members/{who}

Put A Member

Add somebody of the workspace, or give a member another role.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| project_id | string | True |  |
| who | string | True |  |


### Request Body

[Role](#role)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /projects/{project_id}/people

People To Add

For a manager: people of the workspace who aren't in the project yet and
have this text in their name, the first 20.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| project_id | string | True |  |
| text | string | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /ratings/answers/{request_id}

Rate Answer

Whether an answer of a model helped, and if not, why. With "example",
administrators may read this answer and its question; without it, they
can't, also when they could before.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| request_id | string | True |  |


### Request Body

[AnswerRating](#answerrating)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /ratings/examples

Rated Examples

Rated answers with their questions, where the person who asked allows
administrators to read them. They don't say who it was. Each page that is
read is on record. next: what to send as before to get the page after.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| days | integer | False |  |
| workspace_id |  | False |  |
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /ratings/models

Rated Models

How often the answers of each model helped.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| days | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /ratings/reviews/{item_id}

Rate Review

Whether an answer of an expert helped.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Request Body

[ReviewRating](#reviewrating)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /ratings/session

Session Choice

Whether this person wants to be asked, and how often people are asked: at
most once in ask_days days, 0 for never. examples: whether a rating can come
with its question and answer.




### Responses

#### 200


Successful Response








## PUT /ratings/session

Choose Session

Turns the question about sessions on or off for this person.




### Request Body

[SessionChoice](#sessionchoice)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /ratings/session/ask

Ask About The Session

Whether to ask this person now how the session went. It says yes at most
once in the days that the administrator set.




### Responses

#### 200


Successful Response








## GET /ratings/sessions

Rated Sessions

How sessions went, for each model and version of the platform, in one
workspace or in all. "said" is null for fewer than 5 people.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| days | integer | False |  |
| workspace_id |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /ratings/sessions

Rate Session

How the session with these answers went, after the Coordinator said that
the person may be asked.




### Request Body

[SessionRating](#sessionrating)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /ready

Readiness Check

Readiness probe: both of the control plane's own databases answer
(nettrades_infra and checkpoints, issue #23). Odoo is not required.
503 when either is unavailable. The endpoint is public, so it reports
only "ok" or "unavailable" per database, never connection details.




### Responses

#### 200


Successful Response








## GET /recovery-kit

Get Recovery Kit

When the last recovery kit was made, and whether it is out of date.




### Responses

#### 200


Successful Response








## GET /review-fields

List Fields

The subjects that people can ask about.




### Responses

#### 200


Successful Response








## POST /review-fields

Add Field

Make a subject.




### Request Body

[FieldBody](#fieldbody)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /review-fields/overview

Fields Overview

The subjects, with how many people answer and how many items wait.




### Responses

#### 200


Successful Response








## DELETE /review-fields/{field_id}

Retire Field

Take no more questions about it. Open ones are still answered.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| field_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /review-fields/{field_id}

Change Field

Change a subject's name and text.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| field_id | string | True |  |


### Request Body

[FieldBody](#fieldbody)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /review-fields/{field_id}/reviewers

List Reviewers

Who answers for a subject, and how much they have to do.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| field_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /review-fields/{field_id}/reviewers/{principal_id}

Remove Reviewer

This person no longer answers for the subject.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| field_id | string | True |  |
| principal_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /review-fields/{field_id}/reviewers/{principal_id}

Add Reviewer

This person answers for the subject; they get the role reviewer.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| field_id | string | True |  |
| principal_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /reviews

List Reviews

What this person asked or answered (the newest first), or has to do and
can take (the oldest first).


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| list | string | False |  |
| limit | integer | False |  |
| after |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /reviews

Ask

Ask the experts of a subject.




### Request Body

[AskBody](#askbody)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /reviews/comparisons

List Comparisons

A model has learned from the experts' answers. For questions that this person
answered: the right answer (theirs), and a and b, one of the new model and one of
the model in use. Nothing says which is which. left: how many wait.




### Responses

#### 200


Successful Response








## POST /reviews/comparisons/{name}/{item_id}

Judge Comparison

Which answer is better: a, b, both (they are equally good) or neither (both
are wrong). It can't be changed later: the two texts are deleted with it.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |
| item_id | string | True |  |


### Request Body

[Judgement](#judgement)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /reviews/me

My Availability

A reviewer's own settings, and the subjects they answer for.




### Responses

#### 200


Successful Response








## PUT /reviews/me

Set My Availability

How many questions at a time, and until when none are sent.




### Request Body

[AvailabilityBody](#availabilitybody)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /reviews/{item_id}

Delete Review

Remove the texts of a question of one's own, for good.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /reviews/{item_id}

Get Review

One question.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /reviews/{item_id}/answer

Answer Review

approve the AI's answer, correct it, or answer the question.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Request Body

[AnswerBody](#answerbody)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /reviews/{item_id}/claim

Claim Review

Take a question that waits for somebody.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /reviews/{item_id}/pass

Pass Review

Somebody else should answer; the next one is asked at once.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /reviews/{item_id}/sharing

Review Sharing

Whether colleagues in the workspace may find a question of one's own,
with its answer.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Request Body

[SharingBody](#sharingbody)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /reviews/{item_id}/training

Review Training

Whether it may be used for training: only with the consent of who
asked. An objection, theirs or of who answered, is against every further
use, so colleagues don't find it any more either.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Request Body

[TrainingBody](#trainingbody)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /reviews/{item_id}/withdraw

Withdraw Review

No answer is needed any more.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| item_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /router-policy

Get Router Policy

How requests are routed.




### Responses

#### 200


Successful Response








## PUT /router-policy

Put Router Policy

Change how requests are routed. It applies at once here, and within
seconds at the other replicas.




### Request Body

[_RouterPolicy](#_routerpolicy)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /routing/events

Routing Events

Return the most recent routing events from the supervisor.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /rpc-clusters

List Rpc Clusters





### Responses

#### 200


Successful Response








## POST /rpc-clusters

Create Rpc Cluster





### Responses

#### 201


Successful Response








## DELETE /rpc-clusters/{cluster_id}

Delete Rpc Cluster



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| cluster_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /rpc-clusters/{cluster_id}

Get Rpc Cluster



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| cluster_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PATCH /rpc-clusters/{cluster_id}

Update Rpc Cluster



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| cluster_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /rpc-clusters/{cluster_id}/members

Set Rpc Cluster Members



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| cluster_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /rpc-clusters/{cluster_id}/start

Start Rpc Cluster



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| cluster_id | integer | True |  |


### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /rpc-clusters/{cluster_id}/stop

Stop Rpc Cluster



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| cluster_id | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /rpc-models

List Rpc Models





### Responses

#### 200


Successful Response








## POST /runs

Create Run

Stub endpoint for agent-chat-ui to create a new run without a pre-existing thread.

This endpoint creates a new thread, runs the supervisor, and returns the
assistant's response inline. This is the primary endpoint used by the UI.

A person's question belongs to a conversation that is kept here
(conversations.py), or to none if the organisation allows chats without a
record. Either way, what the agents remembered while they worked is
removed when they are done.




### Responses

#### 200


Successful Response








## GET /service-desk

Read Services

How each service is, what can be asked for it, and what the last order
did.




### Responses

#### 200


Successful Response








## DELETE /service-desk/orders

Take Back

Takes an order back that the server hasn't come for.




### Responses

#### 200


Successful Response








## POST /service-desk/orders

Order

An order for the server's next visit, within a minute: restart, start or
stop one service. Its "may" says which of them are possible.




### Request Body

[ServiceOrder](#serviceorder)







### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /settings

List Settings

Every setting, with its value, default and limits.




### Responses

#### 200


Successful Response








## PUT /settings/{key}

Change Setting

Change a setting; null is its default. Returns all of them.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| key | string | True |  |


### Request Body

[routes__settings___Change](#routes__settings___change)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/assistants

My Assistants

The person's own, the shared ones and those that are offered to everybody
(offered: which version), the newest first. here says whether one belongs to
this workspace. next goes into before for the next page.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/assistants

Build An Assistant





### Request Body

[routes__studio__New](#routes__studio__new)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/assistants/from-file

Add From A File

Add the assistant in a file, as a private one of this person. It answers
from no documents until the person chooses some. keep_model=false: without
the model that the file names.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| keep_model | boolean | False |  |


### Request Body

string







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/assistants/from-file/look

Look Into A File

What is in a file, before it is added. Nothing is kept. documents: which
ones it answered from where it was made (none, all, chosen); they are not in
the file. from_here: whether this Coordinator signed it, null when that can't
be said now.




### Request Body

string







### Responses

#### 200


Successful Response








## DELETE /studio/assistants/{assistant_id}

Delete An Assistant

With all its versions. Its owner does it, or, when it is shared, an
administrator.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/assistants/{assistant_id}

One Assistant

Everything in it, as it is now or in a version. in_use is the version that
answers, and latest the last one: it is newer while it waits for its checks.
outcomes, for the owner only: how the last run of each check went.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |
| version |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /studio/assistants/{assistant_id}

Change An Assistant

All of it, as a new version. 409 when version isn't the latest one. A
version with checks waits for them: in_use says so.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Request Body

[routes__studio__Changed](#routes__studio__changed)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/assistants/{assistant_id}/file

Assistant As A File

One version as a signed file, for another Coordinator. It holds the
instructions, and neither documents nor who built it. The header
X-NETTRADES-Key has the short form of the key that signed it.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |
| version |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /studio/assistants/{assistant_id}/offer

Take An Assistant Back

Only its own workspace has it from now on. For its owner, and for an
administrator in every workspace.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /studio/assistants/{assistant_id}/offer

Offer An Assistant To Everybody

Everybody in the organisation can use this version, in every workspace.
For an administrator; 409 when it isn't the version in use. A later version
has to be offered again.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Request Body

[From](#from)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /studio/assistants/{assistant_id}/sharing

Share An Assistant



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Request Body

[Shared](#shared)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/assistants/{assistant_id}/versions

Versions Of An Assistant



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/assistants/{assistant_id}/versions/{number}/checks/{check}

Run A Check

Asks this version one of its questions, and keeps how it went. One request
for each check, so nothing is lost when one of them breaks off, and the
person sees how far it is. When the last one passes, the version is used.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |
| number | integer | True |  |
| check | integer | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/assistants/{assistant_id}/versions/{number}/restore

Go Back To A Version

What it was in that version, as a new one. body.version is the latest.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |
| number | integer | True |  |


### Request Body

[From](#from)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/workflow-runs

My Runs



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workflow |  | False |  |
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/workflow-runs/{run_id}

One Run



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| run_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/workflow-runs/{run_id}/stop

Stop A Run

It begins no further step.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| run_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/workflows

My Workflows



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| limit | integer | False |  |
| before |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/workflows

Build A Workflow





### Request Body

[routes__workflows__New](#routes__workflows__new)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/workflows/check

Check A Workflow

Says whether it could be kept, and if not, which step is wrong and why.
The editor asks while somebody builds.




### Request Body

[Checked](#checked)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /studio/workflows/steps

Kinds Of Steps

What an editor needs to draw every step: the kinds with their fields, and
what can be asked of the systems that this workspace may use.




### Responses

#### 200


Successful Response








## GET /studio/workflows/{assistant_id}

One Workflow



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |
| version |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /studio/workflows/{assistant_id}

Change A Workflow

A new version. It can be tried, and runs for everybody once it is
published.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Request Body

[routes__workflows__Changed](#routes__workflows__changed)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/workflows/{assistant_id}/publish

Publish A Workflow

This version runs from now on, also an earlier one. Runs that have begun
keep theirs.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Request Body

[From](#from)







### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /studio/workflows/{assistant_id}/runs

Begin A Run

It is done in the background, with the rights of the person who begins it.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| assistant_id | string | True |  |


### Request Body

[Begun](#begun)







### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /threads

Create Thread

Stub endpoint for agent-chat-ui to create a new conversation thread.

Generates a new UUID and returns it as thread_id.




### Responses

#### 200


Successful Response








## POST /threads/{thread_id}/runs

Run Thread

Stub endpoint for agent-chat-ui to execute a thread run.

This endpoint forwards the request to the /invoke logic, using the
thread_id as the configurable thread_id, and stores the response
in the thread store so that subsequent state requests can retrieve it.

The UI expects a run_id in response, which we generate.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| thread_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /threads/{thread_id}/state

Get Thread State

Stub endpoint for agent-chat-ui to get the current state of a thread.

Returns the messages stored in the thread; 404 if there is no such
thread in the caller's workspace.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| thread_id | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /training

Read Training

Whether a model can be trained on the server, the files of examples, the
trainings and how far they are, and what the last order did.




### Responses

#### 200


Successful Response








## POST /training/examples

Add Examples

A file of examples, one in each line: {"messages": [{"role": "user",
"content": "..."}, {"role": "assistant", "content": "..."}]}. Lines that seem
to hold a key, a password, an e-mail address or a number of a person aren't
stored. Names of people aren't found: read the file first. workspace_id: whose
people may use a model that learns from it, as it can repeat the examples; null:
everybody in the organisation.




### Request Body

[NewExamples](#newexamples)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /training/examples/{key}

Delete Examples

Deletes a file of examples. A training that used it keeps its own copy until
it is deleted too, and a model that learned from it knows it still.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| key | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /training/experts

Expert Answers

The workspaces with answers of experts that a model may learn from, and how
many. Numbers only. on: whether the setting learning.experts is on.




### Responses

#### 200


Successful Response








## POST /training/experts

Add Expert Answers

A set of examples from the answers of experts in one workspace, where
everybody concerned allows it. agreed: the administrator confirms that everybody
in the workspace may know these answers; only they can ask the new model. Some
questions are kept back to ask the model afterwards (kept_back). left_out says
what isn't used: private (it looks like a key or a number of a person), twice,
long, one_person (more than 100 questions of one person).




### Request Body

[ExpertAnswers](#expertanswers)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /training/orders

Take Back

Takes an order back that the server hasn't come for.




### Responses

#### 200


Successful Response








## POST /training/orders

Order

An order for the server's next visit, within a minute. install and
uninstall need nothing more; start a name, a model of the list and the id of a
file of examples; go_on, delete, offer and folder the name of a training; stop ends what
is going on and keeps the last checkpoint. offer puts the result among the
models of the server, for this server and for clusters; folder puts it there as
the folder that NVIDIA Dynamo, vLLM and SGLang load. stop_model: the server's own model makes room while it
trains, and nobody gets answers from it until the end.




### Request Body

[TrainingOrder](#trainingorder)







### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /training/records/{name}

Read Record

What a trained model is, as a page to keep, in Markdown: what it was made from,
what was kept out, how it compares, who did what, and what the organisation has
to answer itself. Also after the training was deleted. No texts of people.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| name | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /updates

Read Updates

The installed version, what the updater did, and what it waits for.




### Responses

#### 200


Successful Response








## DELETE /updates/approval

Withdraw Approval

Takes the approval back, as long as the version isn't installed.




### Responses

#### 200


Successful Response








## PUT /updates/approval

Approve Major Version

Lets the new major version be installed, as every other update.




### Request Body

[_Approval](#_approval)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /updates/requests

Ask The Updater

Look for updates, or install what is there, within a few minutes.




### Request Body

[_Wish](#_wish)







### Responses

#### 202


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /updates/settings

Change Settings

When updates are installed. It counts from the updater's next visit on.




### Request Body

[routes__updates___Settings](#routes__updates___settings)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /usage

Read Usage



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| days | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /usage/requests

Read Requests



### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| request_id |  | False |  |
| before |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /v1/chat/completions

Chat Completions





### Responses

#### 200


Successful Response








## POST /v1/messages

Messages

A question in the Anthropic Messages format, streamed or not.




### Responses

#### 200


Successful Response








## POST /v1/messages/count_tokens

Count Tokens

About how many tokens a question has, rather too many than too few. No
engine is asked, because each model counts in its own way and which one answers is
decided only when the question is asked.




### Responses

#### 200


Successful Response








## GET /v1/models

Models





### Responses

#### 200


Successful Response








## POST /v1/responses

Responses

A question in the OpenAI Responses format, streamed or not (#823).




### Responses

#### 200


Successful Response








## GET /working-hours

Read Working Hours

The organisation's working hours, and what is now.




### Responses

#### 200


Successful Response








## PUT /working-hours

Change Working Hours

Set the working hours; null takes them away. Big background jobs wait
until they are over.




### Request Body

[routes__working_hours___Change](#routes__working_hours___change)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /working-hours/holidays

Holiday Countries

The countries whose public holidays are known, by their codes, and the
parts of each that have holidays of their own.




### Responses

#### 200


Successful Response








## GET /working-hours/holidays/{country}

Next Holidays

The public holidays of the next twelve months there.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| country | string | True |  |
| part |  | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /workspaces

Find Workspaces

The workspaces that the caller manages, or may read.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| q | string | False |  |
| archived | boolean | False |  |
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /workspaces

Create Workspace

Make a workspace. Nobody is in it yet.




### Request Body

[_Name](#_name)







### Responses

#### 201


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /workspaces/{workspace_id}

Rename Workspace

Give a workspace another name.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workspace_id | string | True |  |


### Request Body

[_Name](#_name)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /workspaces/{workspace_id}/candidates

Find Candidates

Up to 8 people of the organisation, to add one. workspace_role is null
for those who are not in the workspace.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workspace_id | string | True |  |
| q | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## GET /workspaces/{workspace_id}/members

List Members

The people in a workspace, by name.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workspace_id | string | True |  |
| q | string | False |  |
| after |  | False |  |
| limit | integer | False |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## DELETE /workspaces/{workspace_id}/members/{principal_id}

Remove Member

Remove a person from the workspace. What they wrote there stays.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workspace_id | string | True |  |
| principal_id | string | True |  |


### Responses

#### 204


Successful Response




#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /workspaces/{workspace_id}/members/{principal_id}

Set Member

Add a person, or change what they are in the workspace.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workspace_id | string | True |  |
| principal_id | string | True |  |


### Request Body

[_Role](#_role)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## PUT /workspaces/{workspace_id}/memory

Allow Memory

Whether the people of a workspace may have a memory there (#282). Each
of them still turns their own on.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workspace_id | string | True |  |


### Request Body

[_Memory](#_memory)







### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







## POST /workspaces/{workspace_id}/{action}

Archive Or Restore

Put a workspace away with everything in it, or bring it back.


### Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| workspace_id | string | True |  |
| action | string | True |  |


### Responses

#### 200


Successful Response








#### 422


Validation Error


[HTTPValidationError](#httpvalidationerror)







# Components



## Access



| Field | Type | Description |
|-------|------|-------------|
| days | integer |  |
| first_day |  |  |
| last_day |  |  |
| may_download | boolean |  |
| people | array |  |
| reader | string | the person who may read |
| reason | string |  |
| workspaces | array |  |


## AnswerBody



| Field | Type | Description |
|-------|------|-------------|
| answer | string |  |
| verdict | string |  |


## AnswerRating



| Field | Type | Description |
|-------|------|-------------|
| example |  |  |
| helpful |  |  |
| reason |  |  |


## AskBody



| Field | Type | Description |
|-------|------|-------------|
| ai_answer | string |  |
| conversation | string |  |
| data_class |  |  |
| field_id | string |  |
| model | string |  |
| note | string |  |
| question | string |  |
| share | boolean |  |
| special_category | boolean |  |
| training_consent |  |  |


## AvailabilityBody



| Field | Type | Description |
|-------|------|-------------|
| away_until |  |  |
| capacity | integer |  |


## Begun



| Field | Type | Description |
|-------|------|-------------|
| input | object |  |
| version |  |  |


## Check



| Field | Type | Description |
|-------|------|-------------|
| names_passage | boolean |  |
| never | array |  |
| question | string |  |
| says | array |  |


## Checked



| Field | Type | Description |
|-------|------|-------------|
| workflow | object |  |


## Choice



| Field | Type | Description |
|-------|------|-------------|
| wanted | boolean |  |


## Details



| Field | Type | Description |
|-------|------|-------------|
| on | boolean |  |


## End



| Field | Type | Description |
|-------|------|-------------|
| reason | string |  |


## Example


Where the answer is in the person's own conversations.


| Field | Type | Description |
|-------|------|-------------|
| conversation_id | string |  |
| number | integer |  |


## ExpertAnswers



| Field | Type | Description |
|-------|------|-------------|
| agreed | boolean |  |
| name | string |  |
| workspace_id | string |  |


## FieldBody



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| name | string |  |


## From



| Field | Type | Description |
|-------|------|-------------|
| version | integer |  |


## HTTPValidationError



| Field | Type | Description |
|-------|------|-------------|
| detail | array |  |


## Hold



| Field | Type | Description |
|-------|------|-------------|
| everything | boolean |  |
| first_day |  |  |
| last_day |  |  |
| name | string |  |
| people | array |  |
| reason | string |  |
| workspaces | array |  |


## InProject



| Field | Type | Description |
|-------|------|-------------|
| project |  |  |


## Judgement



| Field | Type | Description |
|-------|------|-------------|
| better | string |  |


## Look



| Field | Type | Description |
|-------|------|-------------|
| rules | array |  |


## Marks



| Field | Type | Description |
|-------|------|-------------|
| example |  |  |
| rating |  |  |
| reason |  |  |
| review |  |  |


## ModelOrder



| Field | Type | Description |
|-------|------|-------------|
| model |  |  |
| what | string |  |
| words |  |  |


## NewExamples



| Field | Type | Description |
|-------|------|-------------|
| name | string |  |
| text | string |  |
| workspace_id |  |  |


## PeerRequest


A new peer: a person's device (principal_id) or a NODE (node_key),
exactly one of the two.


| Field | Type | Description |
|-------|------|-------------|
| allowed_ips |  |  |
| name | string |  |
| network |  |  |
| node_key |  |  |
| principal_id |  |  |
| public_key | string |  |


## Project



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| instructions | string |  |
| name | string |  |


## ReviewRating



| Field | Type | Description |
|-------|------|-------------|
| helpful |  |  |


## Role



| Field | Type | Description |
|-------|------|-------------|
| role | string |  |


## Rule


null: as a wider rule says.


| Field | Type | Description |
|-------|------|-------------|
| delete_days |  | 0: never |
| keep_days |  |  |
| kind |  |  |
| people_delete |  |  |
| unrecorded |  | whether people may chat without a record |
| workspace_id |  |  |


## Search



| Field | Type | Description |
|-------|------|-------------|
| file_ids |  |  |
| limit | integer |  |
| project |  |  |
| question | string |  |


## SearchBody



| Field | Type | Description |
|-------|------|-------------|
| limit | integer |  |
| question | string |  |


## ServiceOrder



| Field | Type | Description |
|-------|------|-------------|
| check |  |  |
| service | string |  |
| what | string |  |


## SessionChoice



| Field | Type | Description |
|-------|------|-------------|
| wanted | boolean |  |


## SessionRating



| Field | Type | Description |
|-------|------|-------------|
| rating | string |  |
| requests | array |  |


## Shared



| Field | Type | Description |
|-------|------|-------------|
| shared | string |  |


## SharingBody



| Field | Type | Description |
|-------|------|-------------|
| share | boolean |  |


## SupportFile



| Field | Type | Description |
|-------|------|-------------|
| logs | boolean |  |


## Text



| Field | Type | Description |
|-------|------|-------------|
| text | string |  |


## TrainingBody



| Field | Type | Description |
|-------|------|-------------|
| consent |  |  |
| objects | boolean |  |


## TrainingOrder



| Field | Type | Description |
|-------|------|-------------|
| batch |  |  |
| epochs |  |  |
| examples |  |  |
| length |  |  |
| model |  |  |
| name |  |  |
| on_processor | boolean |  |
| rank |  |  |
| rate |  |  |
| stop_model | boolean |  |
| what | string |  |


## Upload



| Field | Type | Description |
|-------|------|-------------|
| content | string |  |


## ValidationError



| Field | Type | Description |
|-------|------|-------------|
| ctx | object |  |
| input |  |  |
| loc | array |  |
| msg | string |  |
| type | string |  |


## _APIFormats



| Field | Type | Description |
|-------|------|-------------|
| chat_completions | boolean |  |
| messages | boolean |  |
| responses | boolean |  |


## _Accept



| Field | Type | Description |
|-------|------|-------------|
| link | string |  |


## _AgentServer



| Field | Type | Description |
|-------|------|-------------|
| args | array |  |
| command | string |  |


## _Approval



| Field | Type | Description |
|-------|------|-------------|
| major | integer |  |


## _AutoModel



| Field | Type | Description |
|-------|------|-------------|
| context_tokens |  |  |
| images | boolean |  |
| model | string |  |
| tools | boolean |  |


## _ByMail



| Field | Type | Description |
|-------|------|-------------|
| kinds | array |  |


## _Case



| Field | Type | Description |
|-------|------|-------------|
| good |  |  |
| text | string |  |


## _Close



| Field | Type | Description |
|-------|------|-------------|
| reason | string |  |


## _Disable



| Field | Type | Description |
|-------|------|-------------|
| reason | string |  |


## _EnrolRequest



| Field | Type | Description |
|-------|------|-------------|
| hostname | string |  |
| public_key | string |  |
| token | string |  |


## _EnrolmentTokenRequest



| Field | Type | Description |
|-------|------|-------------|
| role | string |  |
| ttl_seconds | integer |  |


## _Erase



| Field | Type | Description |
|-------|------|-------------|
| received_on |  |  |


## _Group



| Field | Type | Description |
|-------|------|-------------|
| name | string |  |
| text | string |  |


## _Groups



| Field | Type | Description |
|-------|------|-------------|
| groups | array |  |


## _HeartbeatRequest



| Field | Type | Description |
|-------|------|-------------|
| draining | boolean |  |
| gpu_count | integer |  |
| gpu_utilization | number |  |
| memory_utilization | number |  |
| model_cached | boolean |  |
| node_id |  |  |
| per_gpu_vram_mb |  |  |
| rpc_backends |  |  |
| standby | string |  |
| temperature | number |  |
| timestamp |  |  |
| vram_total_mb | integer |  |


## _Invitation



| Field | Type | Description |
|-------|------|-------------|
| account | boolean |  |
| days | integer |  |
| email | string |  |
| mail | boolean |  |
| role | string |  |


## _Memory



| Field | Type | Description |
|-------|------|-------------|
| allowed | boolean |  |


## _Name



| Field | Type | Description |
|-------|------|-------------|
| name | string |  |


## _NodeAnswers



| Field | Type | Description |
|-------|------|-------------|
| model |  |  |
| on | boolean |  |


## _NodeModelFileRequest



| Field | Type | Description |
|-------|------|-------------|
| sha256 | string |  |
| start | integer |  |


## _NodeModelsRequest





## _NodePolicyRequest



| Field | Type | Description |
|-------|------|-------------|
| agent_changes |  |  |
| agent_servers |  |  |
| agent_tools |  |  |
| api_formats |  |  |
| mode_lapse_seconds | integer |  |
| model_source | string |  |
| own_models |  |  |


## _NodeWorkRequest



| Field | Type | Description |
|-------|------|-------------|
| sha256 | string |  |


## _OperationalModeRequest



| Field | Type | Description |
|-------|------|-------------|
| mode | string |  |
| previous_mode |  |  |


## _OwnModel



| Field | Type | Description |
|-------|------|-------------|
| name | string |  |
| sha256 | string |  |


## _OwnModels



| Field | Type | Description |
|-------|------|-------------|
| choice | string |  |
| models | array |  |


## _Proposal



| Field | Type | Description |
|-------|------|-------------|
| arguments | object |  |
| tool | string |  |


## _Question



| Field | Type | Description |
|-------|------|-------------|
| arguments | object |  |
| tool | string |  |


## _Reason



| Field | Type | Description |
|-------|------|-------------|
| reason | string |  |


## _Revoke



| Field | Type | Description |
|-------|------|-------------|
| reason | string |  |


## _Role



| Field | Type | Description |
|-------|------|-------------|
| role | string |  |


## _Roles



| Field | Type | Description |
|-------|------|-------------|
| roles | array |  |


## _RouterPolicy



| Field | Type | Description |
|-------|------|-------------|
| auto_models | array |  |
| failover | boolean |  |
| first_token_limit_seconds | integer |  |
| max_attempts | integer |  |
| wait_target_ms | integer |  |


## _Rule



| Field | Type | Description |
|-------|------|-------------|
| choice | string |  |
| default_model |  |  |
| models | array |  |
| other_models | string |  |
| seed |  |  |
| temperature |  |  |


## _Sample


A sample request, without its content.


| Field | Type | Description |
|-------|------|-------------|
| answer_tokens | integer |  |
| data_class |  |  |
| images | boolean |  |
| mode |  |  |
| model |  |  |
| prompt_tokens | integer |  |
| rule |  |  |
| tools | boolean |  |
| workspace_id |  |  |


## _Sender



| Field | Type | Description |
|-------|------|-------------|
| enabled | boolean |  |
| sender | string |  |
| sender_name | string |  |


## _Set


What a set is made of. governance/fairness.py checks the rest.


| Field | Type | Description |
|-------|------|-------------|
| attribute | string |  |
| cases | array |  |
| groups | array |  |
| name | string |  |
| threshold | integer |  |


## _Start



| Field | Type | Description |
|-------|------|-------------|
| model | string |  |
| set_ids |  |  |


## _State



| Field | Type | Description |
|-------|------|-------------|
| state | string |  |


## _Use



| Field | Type | Description |
|-------|------|-------------|
| asks_as |  |  |
| capabilities | array |  |
| enabled | boolean |  |
| title | string |  |
| views |  |  |
| workspaces |  |  |


## _View



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| columns | array |  |


## _Who



| Field | Type | Description |
|-------|------|-------------|
| who | string |  |


## _Wish



| Field | Type | Description |
|-------|------|-------------|
| what | string |  |


## routes__application_keys___Create



| Field | Type | Description |
|-------|------|-------------|
| expires_in_days |  |  |
| name | string |  |
| principal_id |  |  |
| quota_per_day |  |  |
| quota_per_minute |  |  |
| scopes | array |  |
| visitor_per_day |  |  |
| visitor_per_minute |  |  |
| workspace_id |  |  |


## routes__conversation_rules__Change



| Field | Type | Description |
|-------|------|-------------|
| rules | array |  |
| version | integer | the one that was looked at |


## routes__conversations__Change



| Field | Type | Description |
|-------|------|-------------|
| show |  |  |
| title |  |  |


## routes__conversations__New



| Field | Type | Description |
|-------|------|-------------|
| project |  |  |
| title | string |  |
| web | boolean |  |


## routes__fairness___Decision



| Field | Type | Description |
|-------|------|-------------|
| decision | string |  |
| note | string |  |


## routes__jobs___Settings



| Field | Type | Description |
|-------|------|-------------|
| enabled | boolean |  |
| every_seconds |  |  |


## routes__joining___Decision



| Field | Type | Description |
|-------|------|-------------|
| approve | boolean |  |
| request_ids | array |  |


## routes__memories__New



| Field | Type | Description |
|-------|------|-------------|
| conversation_id |  |  |
| text | string |  |


## routes__projects__Changed



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| instructions | string |  |
| name | string |  |
| version | integer |  |


## routes__service_accounts___Create



| Field | Type | Description |
|-------|------|-------------|
| name | string |  |
| workspace_ids |  |  |


## routes__settings___Change



| Field | Type | Description |
|-------|------|-------------|
| value |  |  |


## routes__studio__Changed



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| checks | array |  |
| documents |  |  |
| instructions | string |  |
| model |  |  |
| name | string |  |
| starters | array |  |
| version | integer |  |


## routes__studio__New



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| checks | array |  |
| documents |  |  |
| instructions | string |  |
| model |  |  |
| name | string |  |
| shared | string |  |
| starters | array |  |


## routes__updates___Settings


What is left out stays as it is; null is the default again.


| Field | Type | Description |
|-------|------|-------------|
| automatic |  |  |
| channel |  |  |
| defer_days |  |  |
| window_end |  |  |
| window_start |  |  |


## routes__workflows__Changed



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| name | string |  |
| version | integer |  |
| workflow | object |  |


## routes__workflows__New



| Field | Type | Description |
|-------|------|-------------|
| about | string |  |
| name | string |  |
| shared | string |  |
| workflow | object |  |


## routes__working_hours___Change



| Field | Type | Description |
|-------|------|-------------|
| hours |  |  |
