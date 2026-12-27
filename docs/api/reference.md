# REST API reference

Generated from the application's OpenAPI schema by
`docs/generate_api_reference.py`. A running instance serves the same
document interactively at `/api/v1/docs`, and the raw schema at
`/api/v1/openapi.json`.

Every endpoint requires authentication: an API key or a JWT in
`Authorization: Bearer`, or the browser session cookie. See
[Authentication](index.md#authentication).

## Endpoints

### Admin

#### `GET /api/v1/admin/audit`

The audit trail, newest first

| Parameter | In | Required | Type |
|---|---|---|---|
| `days` | query | no | integer |
| `channel` | query | no | string |
| `q` | query | no | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AuditOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/incidents`

Incidents, most recently seen first

| Parameter | In | Required | Type |
|---|---|---|---|
| `status` | query | no | `open` | `resolved` | `ignored` |
| `source` | query | no | `server` | `browser` | `job` | `agent` |
| `since` | query | no | string |
| `q` | query | no | string |
| `release` | query | no | string |
| `project` | query | no | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Incident[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/incidents/settings`

How long incidents are kept

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `IncidentSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/admin/incidents/settings`

Change how long incidents are kept

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `IncidentSettingsUpdate`

| Status | Returns |
|---|---|
| 200 | `IncidentSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/incidents/summary`

Counts for the Incidents page: open, events, people, browser and job errors, error rate

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `IncidentSummary` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/incidents/{incident_id}`

One incident and its latest event

| Parameter | In | Required | Type |
|---|---|---|---|
| `incident_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `IncidentDetail` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/admin/incidents/{incident_id}`

Resolve, ignore or reopen an incident

| Parameter | In | Required | Type |
|---|---|---|---|
| `incident_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `IncidentStatusIn`

| Status | Returns |
|---|---|
| 200 | `IncidentDetail` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/incidents/{incident_id}/events`

An incident's kept events

| Parameter | In | Required | Type |
|---|---|---|---|
| `incident_id` | path | yes | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `IncidentEvent[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/incidents/{incident_id}/github-issue`

A redacted bug report for GitHub: no tokens, e-mails, cache paths or file names

| Parameter | In | Required | Type |
|---|---|---|---|
| `incident_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `GithubIssue` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/live`

Jobs running, models loaded, agents working

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Live` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/orgs`

Every workspace, with members and size

| Parameter | In | Required | Type |
|---|---|---|---|
| `include_bytes` | query | no | boolean |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminOrg[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/overview`

Everything on the console's first page

| Parameter | In | Required | Type |
|---|---|---|---|
| `days` | query | no | integer |
| `tz` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Overview` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/projects`

Every project's name, workspace and size (not its data)

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminProject[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/settings`

Install settings

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/admin/settings/admins`

Choose the install administrators

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `Admins`

| Status | Returns |
|---|---|
| 200 | `AdminList` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/admin/settings/agents`

Turn agents (chat and MCP) on or off for the whole install

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `AgentsSwitch`

| Status | Returns |
|---|---|
| 200 | `AgentsState` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/admin/settings/agents-administer`

Let agents use administrator tools (off by default)

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `AgentsSwitch`

| Status | Returns |
|---|---|
| 200 | `AdminSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/admin/signup`

Who may sign up, and whether two-step sign-in is required

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SignupIn`

| Status | Returns |
|---|---|
| 200 | `AdminSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/storage`

Disk use per workspace and project

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Storage` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/support-bundle`

A redacted zip of versions, settings, open incidents and logs, to attach to a bug report

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/tokens`

Live tokens with the admin scope

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminToken[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/admin/tokens`

Create an admin token for yourself (shown once; from a browser session only)

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `AdminTokenIn`

| Status | Returns |
|---|---|
| 201 | `TokenCreated` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/admin/tokens/{token_id}`

Revoke an admin token

| Parameter | In | Required | Type |
|---|---|---|---|
| `token_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminToken` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/usage`

Work per day: by people and by accepted predictions

| Parameter | In | Required | Type |
|---|---|---|---|
| `days` | query | no | integer |
| `org` | query | no | string |
| `tz` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Usage` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/admin/users`

Every account on the install

| Parameter | In | Required | Type |
|---|---|---|---|
| `q` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminUser[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/admin/users/{user_id}`

Act on an account

| Parameter | In | Required | Type |
|---|---|---|---|
| `user_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `UserAction`

| Status | Returns |
|---|---|
| 200 | `AdminUser` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Agent

#### `GET /api/v1/agent/mcp`

MCP server: installed?, which agents are here, and what can be done from this browser

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `McpStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/agent/mcp`

Turn MCP access on or off for yourself

A browser session only: a token, MCP's own included, must not switch MCP access.

**Body** (`application/json`): `McpSwitch`

| Status | Returns |
|---|---|
| 200 | `McpSwitched` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/mcp/clients`

Register visiofirm-mcp with agents installed on this machine

**Body** (`application/json`): `McpConnect`

| Status | Returns |
|---|---|
| 200 | `McpConnected[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/agent/mcp/clients/{client_id}`

Remove visiofirm-mcp from an agent and revoke its token

| Parameter | In | Required | Type |
|---|---|---|---|
| `client_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `McpDisconnected` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/mcp/server`

Install visiofirm-mcp on this machine (administrators, from this machine)

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `McpInstalled` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/mcp/snippets`

Configuration to paste into each agent, with a new token filled in

**Body** (`application/json`): `McpSnippets`

| Status | Returns |
|---|---|
| 200 | `McpSnippetsOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/providers`

LLM endpoints you can chat through

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AgentProvider[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/providers`

Add your own LLM endpoint

Any OpenAI-compatible base URL: Ollama (http://localhost:11434/v1), vLLM, LM Studio,
OpenRouter, OpenAI, Anthropic's compatibility endpoint. The key is stored encrypted.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `ProviderIn`

| Status | Returns |
|---|---|
| 201 | `AgentProvider` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/agent/providers/{provider_id}`

Change your LLM endpoint

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `ProviderPatch`

| Status | Returns |
|---|---|
| 200 | `AgentProvider` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/agent/providers/{provider_id}`

Remove an endpoint

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/providers/{provider_id}/models`

Models the endpoint serves

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `string[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |
| 502 | `ErrorResponse` |

#### `POST /api/v1/agent/providers/{provider_id}/test`

Check the endpoint answers

Asks its model for one word. ``ok`` is false where none came, and ``reason`` says why.

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AgentProviderTest` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/sessions`

Your agent sessions

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AgentSession[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/sessions`

Start an agent session

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SessionIn`

| Status | Returns |
|---|---|
| 201 | `AgentSession` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/sessions/{session_id}`

One session

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AgentSession` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/agent/sessions/{session_id}`

Delete a session

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/sessions/{session_id}/approvals`

Answer an approval

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DecisionIn`

| Status | Returns |
|---|---|
| 202 | `AgentDecided` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/sessions/{session_id}/messages`

Conversation, long-polled

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `after` | query | no | integer |
| `wait` | query | no | number |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AgentConversation` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/sessions/{session_id}/messages`

Say something

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `MessageIn`

| Status | Returns |
|---|---|
| 202 | `AgentMessageSent` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/sessions/{session_id}/stop`

Stop a running session

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AgentStopping` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/status`

Whether the assistant is available, and why not

The chat panel opens only when agents are on and an endpoint is configured.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AgentStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/tools`

Tools available to agents

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/agent/tools/{tool_name}`

Call one tool

MCP ``tools/call`` semantics: errors come back as ``isError`` content,
not HTTP failures, so the model can read them and recover. Destructive
tools return a dry run unless ``confirm`` is true.

| Parameter | In | Required | Type |
|---|---|---|---|
| `tool_name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ToolCall`

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/agent/usage`

Your LLM token usage

| Parameter | In | Required | Type |
|---|---|---|---|
| `days` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `LlmUsage` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Analytics

#### `GET /api/v1/projects/{name}/analytics`

Project analytics: per person and per day

Per person: images, objects, time per image, accept/reject rates, agreement and accuracy.
Per day: throughput, active time and suggestion decisions.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `from` | query | no | string |
| `to` | query | no | string |
| `days` | query | no | integer |
| `tz` | query | no | string |
| `format` | query | no | `json` | `csv` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectAnalytics` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/bulk`

Act on selected or matching images

Start a background job over ``images`` (selected filenames) or every image the ``filter``
tree matches: assign, set status, accept or reject suggestions, set split, tag, flag, export
or delete. The job reports progress and counts in ``GET /jobs`` and the activity tray.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `BulkRequest`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/time`

Report active time on an image

The editor reports active seconds for one image visit; idle gaps above a minute are left out.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `TimeReport`

| Status | Returns |
|---|---|
| 200 | `TimeRecorded` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Annotation Sets

#### `GET /api/v1/projects/{name}/images/{filename}/compare`

Compare an image's annotations

The submitted sets matched object by object (Hungarian assignment on IoU >= 0.5),
with each pair's F1 and the image's agreement. To keep a merge, save the
chosen objects as the image's annotations.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `ai` | query | no | boolean |
| `run_id` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Comparison` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/history`

An image's saves

Who saved, submitted, approved or sent back the image, newest first: its final
annotation and every person's set. Saves made before 2.0.0 were not logged.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImageHistory` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/sets`

An image's annotation sets

Every person's set, oldest first. In blind mode a set someone else owns
is ``hidden`` from an annotator until they submit their own.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationSets` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/sets`

Start your own annotation of an image

One set per person per image: a second one is refused (409).

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationSetCreate`

| Status | Returns |
|---|---|
| 201 | `AnnotationSetOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/sets/{set_id}`

Delete an annotation set

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `set_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/sets/{set_id}/annotations`

One annotation set

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `set_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationSetPage` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/sets/{set_id}/annotations`

Save your annotation set

Replace the set's objects. ``submit`` marks it done; saving without it reopens it as a draft.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `set_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationSetSave`

| Status | Returns |
|---|---|
| 200 | `AnnotationSetOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Annotations

#### `DELETE /api/v1/projects/{name}/annotations`

Delete annotations

On more than one image this needs the review permission. The frames of one video count as one image.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `image` | query | no | string |
| `video_id` | query | no | integer |
| `start_frame` | query | no | integer |
| `end_frame` | query | no | integer |
| `predictions` | query | no | boolean |
| `mine_only` | query | no | boolean |
| `dry_run` | query | no | boolean |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/annotations/batch`

Write several images' annotations

Each image named under ``annotations`` has its annotations replaced, as
``PUT .../annotations`` would; each under ``predictions`` its suggestions,
as ``PUT .../predictions`` would, ``?task=`` included. All of it is stored
in one transaction: a refusal or a failure anywhere leaves every image as it was.
``draft``, ``if_match``, ``stage`` and ``ref`` are that endpoint's, for every image.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationBatch`

| Status | Returns |
|---|---|
| 200 | `BatchSaved` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/annotations/delete`

Delete a set of annotations

Every annotation and/or suggestion the filters match: several boxes on
one image, one class across some images, everything from one origin…
``dry_run`` reports what would go, per class, and changes nothing.

On more than one image this needs the review permission. The frames of one
video count as one image.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationScope`

| Status | Returns |
|---|---|
| 200 | `BulkChange` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/annotations/relabel`

Relabel a set of annotations

Give every matching annotation and/or suggestion the class ``to``,
which must already exist in the project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `RelabelRequest`

| Status | Returns |
|---|---|
| 200 | `BulkChange` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/projects/{name}/annotations/{annotation_id}`

Edit one annotation

Move one annotation or suggestion, or change its class; its id is kept.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `annotation_id` | path | yes | integer |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationPatch`

| Status | Returns |
|---|---|
| 200 | `AnnotationOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/annotations/{annotation_id}`

Delete one annotation

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `annotation_id` | path | yes | integer |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/annotations`

Annotations and suggestions for one image

The ``ETag`` header fingerprints the image's rows; send it back as
``If-Match`` on a write to refuse that write if someone changed them since.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `ref` | query | no | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationPage` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/images/{filename}/annotations`

Replace an image's annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `ref` | query | no | string |
| `task` | query | no | string |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ImageAnnotationSave`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/mask`

An image's label map, as an indexed PNG

Index ``i + 1`` is the project's ``classes[i]``; 0 is unlabelled. The
palette is Pascal VOC's, so the PNG opens in colour anywhere.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `predictions` | query | no | boolean |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/images/{filename}/mask`

Replace an image's label map

The label map becomes the image's annotations, one mask per class. 0
and 255 (Pascal VOC's void) are unlabelled.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `draft` | query | no | boolean |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_put_mask`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/images/{filename}/predictions`

Write suggestions for one image, for a person to review

Human annotations are never touched. Items without a confidence are
stored at 1.0. By default the image's earlier suggestions are replaced.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `task` | query | no | string |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `PredictionsPut`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/predictions`

Start AI pre-annotation

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `PreannotateRequest`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/predictions`

Reject suggestions

On one image this is part of annotating; where suggestions on several would go, it needs the review
permission. The frames of one video count as one image.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `image` | query | no | string[] |
| `annotation_id` | query | no | integer[] |
| `origin` | query | no | string |
| `class` | query | no | string[] |
| `run_id` | query | no | string |
| `max_confidence` | query | no | number |
| `dry_run` | query | no | boolean |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/predictions/accept`

Accept suggestions as annotations

Everything above ``min_confidence``, optionally limited to some images,
some ids or one origin. One id accepts one suggestion and leaves the others. ``dry_run`` reports and
changes nothing.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AcceptPredictionsRequest`

| Status | Returns |
|---|---|
| 200 | `Accepted` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/annotations`

Every annotation of a video, by frame

Each frame's ``etag`` fingerprints what is on it; send it back as ``If-Match`` when you save the frame.
A frame that is not listed has nothing on it: its tag is the video's ``empty_frame_etag``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/videos/{video_id}/annotations`

Replace the annotations of several frames of a video

Each frame as ``PUT .../frames/{frame_number}/annotations`` would, and the ``tracks`` with them, in one
transaction: a refusal or a failure anywhere leaves every frame and every track as it was. Frames that are
not named stay. A track that these frames leave without an object is gone. The video's ``frames_at_once``
says how many one request holds.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `VideoSave`

| Status | Returns |
|---|---|
| 200 | `VideoSaved` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/videos/{video_id}/frames/{frame_number}/annotations`

Replace a video frame's annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `frame_number` | path | yes | integer |
| `task` | query | no | string |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationSave`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/videos/{video_id}/tracking`

Track objects across frames

Propagate the given annotations from ``start_frame`` to ``end_frame``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `TrackRequest`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Assist

#### `POST /api/v1/projects/{name}/agent-sessions/{session_id}/undo`

Undo what an agent session changed

Every image the session touched goes back to how it was before.

Images a person edited after the agent are skipped (and listed) unless
``force``, so undoing an agent never silently throws away human work.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `UndoRequest`

| Status | Returns |
|---|---|
| 200 | `UndoResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/classes/delete`

Delete a class, whatever its name

Refused while annotations use the class, unless ``delete_annotations``. The name is in the body, so it
may have a slash in it or be only dots, which no address can hold.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassDelete`

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/classes/merge`

Merge classes into one

Fold ``sources`` into ``target`` ("van" -> "car"); ``target`` is created if missing.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassMerge`

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/classes/rename`

Rename a class, whatever its name

Every annotation and suggestion carrying the class is relabelled. The name is in the body, so it may
have a slash in it or be only dots, which no address can hold.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassRenameByName`

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/classes/requests`

Ask for a change of a locked class list

Where the class list is locked for you, send the change to whoever decides on it. Nothing is changed
until they approve. A change refused with `classes_locked` has these bodies in `context.changes`.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `object`

| Status | Returns |
|---|---|
| 202 | `ClassRequestOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/classes/{class_name}`

Delete a class

Refused while annotations use the class, unless ``delete_annotations``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `class_name` | path | yes | string |
| `delete_annotations` | query | no | boolean |
| `dry_run` | query | no | boolean |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/classes/{class_name}/rename`

Rename a class

Every annotation and suggestion carrying the class is relabelled.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `class_name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassRename`

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/flags`

Review flags

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `open` | query | no | boolean |
| `image` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `FlagOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/flags/{flag_id}/resolve`

Resolve a review flag

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `flag_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `FlagResolve`

| Status | Returns |
|---|---|
| 200 | `FlagOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/guide`

The labelling guide

Its text and version, and whether you have acknowledged that version.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `GuideOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/guide`

Replace the labelling guide

Class definitions and edge cases, read by annotators and agents first. A change is a
new version, which the editor shows again to everyone who had read the last one.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `LabelingGuide`

| Status | Returns |
|---|---|
| 200 | `GuideOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/guide/ack`

Acknowledge the labelling guide

Record that you read the guide; the editor stops opening it until it changes. Viewers may too.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `GuideAck`

| Status | Returns |
|---|---|
| 200 | `GuideOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/detect`

Detect objects in one image now

Run the detector on this image with any prompt and return what it finds.

Nothing is stored unless ``save_as_predictions``: try a prompt on a few
images, look at the results, then run the batch with the prompt that worked.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DetectRequest`

| Status | Returns |
|---|---|
| 200 | `DetectOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/flags`

Flag an image or annotation for human review

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `FlagIn`

| Status | Returns |
|---|---|
| 201 | `FlagOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/similarity/index`

Compute CLIP embeddings for the project's images

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/similarity/search`

Find similar images

By example image or by text ("a forklift carrying pallets").

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SimilarityQuery`

| Status | Returns |
|---|---|
| 200 | `SimilarImage[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Classes

#### `GET /api/v1/projects/{name}/classes/{class_name}/schema`

A class's attribute schema and skeleton

The class's attributes and its keypoint skeleton, in the task ``?task=`` names (else the first). The ``ETag`` header
is that of the project's schema: send it back as ``If-Match`` when you change the class.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `class_name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ClassSchemaOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/classes/{class_name}/schema`

Change a class's attribute schema and skeleton

Replace the class's attributes and/or skeleton. Omit a field to keep it; send
``attributes: []`` or ``skeleton: null`` to clear it. Attributes are checked against
the field engine; ``skeleton`` takes a template object or the preset ``coco17``. ``If-Match``
with the ``ETag`` you read refuses the change (412) if someone changed the project's schema since.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `class_name` | path | yes | string |
| `task` | query | no | string |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassSchemaIn`

| Status | Returns |
|---|---|
| 200 | `ClassSchemaOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Columns

#### `GET /api/v1/projects/{name}/columns`

A project's custom columns

Up to 10 custom grid columns, in order, each with its source, format and flags.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectColumnOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/columns`

Add a custom column

At most 10 columns per project (a further one answers 422). Values for existing items are
computed by a background job (``X-Job-ID`` header), shown in the activity tray.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ColumnCreate`

| Status | Returns |
|---|---|
| 201 | `ProjectColumnOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/projects/{name}/columns/{key}`

Change a custom column

Rename, reorder or change its source/format/flags. A source or format change recomputes its
values in a background job (``X-Job-ID``).

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `key` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ColumnUpdate`

| Status | Returns |
|---|---|
| 200 | `ProjectColumnOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/columns/{key}`

Delete a custom column

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `key` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Comments

#### `GET /api/v1/projects/{name}/comments`

Comments across the project

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `unresolved` | query | no | boolean |
| `mentions` | query | no | string |
| `kind` | query | no | `comment` | `issue` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `CommentOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/projects/{name}/comments/{comment_id}`

Edit, resolve or reopen a comment

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `comment_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `CommentPatch`

| Status | Returns |
|---|---|
| 200 | `CommentOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/comments/{comment_id}`

Delete a comment

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `comment_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/comments`

An image's comments

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `CommentOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/comments`

Comment on an image

``@username`` names a member of the project's workspace, who then finds it under
``GET /comments?mentions=me``. ``kind: issue`` files an issue, under a ``category``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `CommentCreate`

| Status | Returns |
|---|---|
| 201 | `CommentOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Depth

#### `POST /api/v1/projects/{name}/depth`

Estimate depth for the whole project

Run the depth pass over every image that does not have one yet.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DepthRequest`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/depth/models`

Depth models available

The catalogue, best first.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DepthModelOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/box3d`

Stand a 3D box in a 2D rectangle

Turn a rectangle drawn on the photograph into a metric 3D box.

Synchronous and `def`, like the depth estimate it leans on: the work is
numpy over a cached array, and Starlette runs a sync handler in its
threadpool rather than stalling the event loop.

A read where the image has a depth map: it measures, and stores no
annotation. Without one the map is estimated and stored, which needs the
right to write.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `LiftRequest`

| Status | Returns |
|---|---|
| 200 | `Box3DIn` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/camera`

The camera a point cloud is unprojected with

What the cloud was built with: the inferred camera, or an assumed one.

`inferred` tells the viewer which it got, so it can show the field-of-view
control only when there is nothing better to use.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `hfov` | query | no | number |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `CameraOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/depth`

An image's cached depth map

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DepthOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/depth`

Estimate depth for one image

Estimate, or return what is cached.

Synchronous and `def`, not `async def`: the model takes a second or two,
and Starlette runs a sync handler in its threadpool rather than stalling
the event loop for every other request.

Returning what is cached is a read, despite the POST. Estimating stores the
map, and needs the right to write.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DepthRequest`

| Status | Returns |
|---|---|
| 200 | `DepthOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/depth/preview`

The depth map as a colour image

The Depth view's image.

The stored map is a 16-bit PNG, which a browser renders as a flat grey
smear: the sky and the near kerb come out nearly the same shade because
the range is linear in metres and most of it is spent on the far field.
This serves the same data inverse-scaled and colour-mapped, with the
pixels the model could not judge painted flat rather than coloured as if
it had.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/pointcloud`

Depth unprojected into points

A packed binary cloud: a 64-byte header, then positions, then colours.

The header holds the camera and the turn that stands the view on the floor
seen in the photograph (the camera's own down when there is none); the
points stay in the camera frame the boxes are stored in.

Binary rather than JSON because 250 000 points is 3 MB packed and roughly
25 MB as text, and the browser can hand the bytes straight to a
``Float32Array``. An image without a depth map gets one, which needs the
right to write.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `stride` | query | no | integer |
| `hfov` | query | no | number |
| `max_depth` | query | no | number |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Incidents

#### `POST /api/v1/client-errors`

Report an error a browser met; ten a minute per account

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `ClientErrorIn`

| Status | Returns |
|---|---|
| 202 | `ClientErrorOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |
| 429 | `ErrorResponse` |

### Me

#### `GET /api/v1/me/2fa`

Two-step sign-in status

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TwoFactorStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/2fa/confirm`

Finish setup with the app's first code

**Body** (`application/json`): `TwoFactorCode`

| Status | Returns |
|---|---|
| 200 | `RecoveryCodes` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/2fa/disable`

Turn two-step sign-in off

**Body** (`application/json`): `PasswordConfirm`

| Status | Returns |
|---|---|
| 200 | `TwoFactorStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |
| 429 | `ErrorResponse` |

#### `POST /api/v1/me/2fa/enrol`

Start setting up an authenticator app

| Status | Returns |
|---|---|
| 200 | `TwoFactorEnrolment` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/2fa/recovery-codes`

Replace your recovery codes

**Body** (`application/json`): `PasswordConfirm`

| Status | Returns |
|---|---|
| 200 | `RecoveryCodes` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |
| 429 | `ErrorResponse` |

#### `GET /api/v1/me/passkeys`

Your passkeys

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `PasskeyOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/passkeys`

Add a passkey

**Body** (`application/json`): `PasskeyCreate`

| Status | Returns |
|---|---|
| 201 | `PasskeyOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/passkeys/options`

Options for navigator.credentials.create

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/me/passkeys/{passkey_id}`

Rename a passkey

| Parameter | In | Required | Type |
|---|---|---|---|
| `passkey_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `PasskeyRename`

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/me/passkeys/{passkey_id}`

Remove a passkey

| Parameter | In | Required | Type |
|---|---|---|---|
| `passkey_id` | path | yes | integer |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/password`

Change your password

Every other browser is signed out; this one stays signed in.

**Body** (`application/json`): `PasswordChange`

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |
| 429 | `ErrorResponse` |

#### `GET /api/v1/me/sessions`

Where you are signed in

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `SessionOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/sessions/revoke-others`

Sign out everywhere else

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/me/sessions/{session_id}`

Sign a browser out

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/me/tokens`

Your access tokens

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TokenOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/tokens`

Create a fine-grained access token (shown once)

**Body** (`application/json`): `TokenIn`

| Status | Returns |
|---|---|
| 201 | `TokenCreated` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/me/tokens/{token_id}`

Revoke an access token

A read-only token may revoke itself, as signing out of the CLI does, and no other.

| Parameter | In | Required | Type |
|---|---|---|---|
| `token_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TokenOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Media

#### `GET /api/v1/projects/{name}/grid-view`

My layout of the image browser

Columns and cards per row, saved per person and per project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `GridView` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/grid-view`

Save my layout of the image browser

Anyone who can open the project may arrange it for themselves, viewers included.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `GridView`

| Status | Returns |
|---|---|
| 200 | `GridView` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images`

List images

A plain list, for scripts and the SDK. Filtering and slicing happen in SQL.

The browser uses ``/images/page``, which is always bounded.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `order` | query | no | string |
| `sort` | query | no | string |
| `columns` | query | no | string |
| `random` | query | no | integer |
| `seed` | query | no | integer |
| `limit` | query | no | integer |
| `offset` | query | no | integer |
| `after` | query | no | string |
| `annotated` | query | no | boolean |
| `predicted` | query | no | boolean |
| `reviewed` | query | no | boolean |
| `has_class` | query | no | string |
| `min_confidence` | query | no | number |
| `max_confidence` | query | no | number |
| `min_boxes` | query | no | integer |
| `max_boxes` | query | no | integer |
| `flagged` | query | no | boolean |
| `origin` | query | no | string |
| `search` | query | no | string |
| `text` | query | no | string |
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `stage` | query | no | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` |
| `queue` | query | no | `annotate` | `review` |
| `split` | query | no | string |
| `filter` | query | no | string[] |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImageOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images`

Upload images directly

Straightforward path for scripts and the SDK.
Browsers use the resumable ``/uploads`` endpoints instead, which survive a
dropped connection mid-file.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_upload_images`

| Status | Returns |
|---|---|
| 201 | `UploadResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/images`

Delete images

Remove images from disk and the database; annotations cascade.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DeleteImagesRequest`

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/archive`

Download images as a zip

The selected images' files. Those that are gone are named as in an export of the annotations.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DeleteImagesRequest`

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/counts`

Image totals by status

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `annotated` | query | no | boolean |
| `predicted` | query | no | boolean |
| `reviewed` | query | no | boolean |
| `has_class` | query | no | string |
| `min_confidence` | query | no | number |
| `max_confidence` | query | no | number |
| `min_boxes` | query | no | integer |
| `max_boxes` | query | no | integer |
| `flagged` | query | no | boolean |
| `origin` | query | no | string |
| `search` | query | no | string |
| `text` | query | no | string |
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `stage` | query | no | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` |
| `queue` | query | no | `annotate` | `review` |
| `split` | query | no | string |
| `filter` | query | no | string[] |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImageCountsOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/page`

One page of images

Bounded and cursor-based, so the millionth image costs what the first does. Custom columns
sort with ``sort=col:<key>``/``-col:<key>`` and filter with ``filter=col.<key>[__op]=value``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `order` | query | no | string |
| `sort` | query | no | string |
| `columns` | query | no | string |
| `limit` | query | no | integer |
| `after` | query | no | string |
| `offset` | query | no | integer |
| `annotated` | query | no | boolean |
| `predicted` | query | no | boolean |
| `reviewed` | query | no | boolean |
| `has_class` | query | no | string |
| `min_confidence` | query | no | number |
| `max_confidence` | query | no | number |
| `min_boxes` | query | no | integer |
| `max_boxes` | query | no | integer |
| `flagged` | query | no | boolean |
| `origin` | query | no | string |
| `search` | query | no | string |
| `text` | query | no | string |
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `stage` | query | no | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` |
| `queue` | query | no | `annotate` | `review` |
| `split` | query | no | string |
| `filter` | query | no | string[] |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImagePage` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/position`

Where an image is in the list

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | query | yes | string |
| `order` | query | no | string |
| `sort` | query | no | string |
| `annotated` | query | no | boolean |
| `predicted` | query | no | boolean |
| `reviewed` | query | no | boolean |
| `has_class` | query | no | string |
| `min_confidence` | query | no | number |
| `max_confidence` | query | no | number |
| `min_boxes` | query | no | integer |
| `max_boxes` | query | no | integer |
| `flagged` | query | no | boolean |
| `origin` | query | no | string |
| `search` | query | no | string |
| `text` | query | no | string |
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `stage` | query | no | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` |
| `queue` | query | no | `annotate` | `review` |
| `split` | query | no | string |
| `filter` | query | no | string[] |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImagePosition` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/render`

The image with its annotations drawn, as a JPEG

Each box carries its id (``#14 person 0.83``), so a vision model can
refer to exactly one row. Response headers give the transform back to
image pixels: ``image = rendered / X-Render-Scale + X-Render-Offset``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `overlay` | query | no | `annotations` | `predictions` | `both` | `none` |
| `max_side` | query | no | integer |
| `numbered` | query | no | boolean |
| `crop` | query | no | string |
| `ref` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/images/{filename}/thumbnail`

A small preview of the image

A WebP no larger than 256 px, made on first request and kept beside the project.

It never changes, so browsers may keep it for a year. A 3D scene's is drawn when it is
converted: until then the answer is 202 with one empty pixel, to be asked for again.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 202 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/videos`

List videos

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `VideoOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/frames`

List registered frames

Go to a frame by its ``seek_to``, not by its number and the ``fps``: the rate of many phone recordings varies.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `FrameOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/frames/{frame_number}/picture`

The picture of a frame, as a JPEG

The one that is tracked and exported, for a browser that shows another or none.
A frame whose picture is damaged, or that comes after the last one in the file, answers 400.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `frame_number` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Meta

#### `GET /api/v1/devices`

What jobs, or this host, can run on

| Parameter | In | Required | Type |
|---|---|---|---|
| `on` | query | no | `jobs` | `server` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DeviceInfo` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/health`

Liveness probe

| Status | Returns |
|---|---|
| 200 | `Health` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/jobs`

List active jobs

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/jobs/{job_id}`

Poll a job

| Parameter | In | Required | Type |
|---|---|---|---|
| `job_id` | path | yes | string |
| `wait` | query | no | number |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/jobs/{job_id}`

Cancel a job

| Parameter | In | Required | Type |
|---|---|---|---|
| `job_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/me`

The signed-in account

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Account` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/me/api-key`

Issue a new API key

Replaces any existing key; the old one stops working immediately. Shown once.

| Status | Returns |
|---|---|
| 200 | `ApiKey` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/me/preferences`

Your display preferences

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Preferences` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/me/preferences`

Change some display preferences

Any subset of the fields of ``Preferences``; the others keep their value.

They apply on every project, on top of each project's annotation layout:
opacity and thickness scale what the project sets, they never replace it.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `object`

| Status | Returns |
|---|---|
| 200 | `Preferences` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/me/preferences`

Back to the default preferences

Your shortcuts stay: ``PUT /me/shortcuts`` with ``{}`` resets those.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Preferences` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/me/shortcuts`

The editors' actions and your keys

Every action with the keys it answers to for you, and where a project's class takes one of yours.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Shortcuts` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/me/shortcuts`

Replace your keys

Your own keys, by action id; the actions left out go back to their default, so ``{}`` resets them all.

Refused (400): a key another action has, one the browser keeps, and digits,
which pick classes, fields and tasks.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `ShortcutsReplace`

| Status | Returns |
|---|---|
| 200 | `Shortcuts` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/me/shortcuts`

Change some of your keys

Only the actions named: their new keys, ``[]`` for none, ``null`` for the default.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `ShortcutsPatch`

| Status | Returns |
|---|---|
| 200 | `Shortcuts` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/models`

Installed inference backends

Optional backends appear with ``available: false`` and their missing
imports, rather than failing only once a job is submitted.

| Parameter | In | Required | Type |
|---|---|---|---|
| `on` | query | no | `jobs` | `server` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ModelCatalog` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/tracking`

Video tracking methods this host can run

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TrackingOptions` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Ocr

#### `POST /api/v1/projects/{name}/images/{filename}/ocr`

Read text on an image, or in one region of it

Runs a local OCR engine (RapidOCR by default, docTR or Tesseract) and returns the
transcription and its regions in image pixels. Nothing is stored: write annotations or
suggestions to keep it. With ``region`` only that part of the image is read.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `OcrRequest`

| Status | Returns |
|---|---|
| 200 | `OcrResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/reading-order`

Set the reading order of an image's text regions

Numbers the named annotations 1..n, in the order given.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ReadingOrderRequest`

| Status | Returns |
|---|---|
| 200 | `ReadingOrderResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/text`

Search the project's transcriptions

Every annotation and suggestion whose transcription contains ``q``, across the project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `q` | query | yes | string |
| `limit` | query | no | integer |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TextSearch` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Organisations

#### `GET /api/v1/orgs`

Workspaces you belong to

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `OrganisationOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/orgs`

Create a shared workspace

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `OrganisationCreate`

| Status | Returns |
|---|---|
| 201 | `OrganisationOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/orgs/{slug}/invitations`

Pending invitations

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `InvitationOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/orgs/{slug}/invitations`

Invite by email, or make an invite link

An address that already has an account is added at once; any other gets a link to pass on.

A member is refused with 409: ``PUT /orgs/{slug}/members`` changes their role.

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `InvitationIn`

| Status | Returns |
|---|---|
| 201 | `InvitationCreated` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/orgs/{slug}/invitations/{invitation_id}`

Cancel a pending invitation

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `invitation_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/orgs/{slug}/logo`

The workspace's logo

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/orgs/{slug}/logo`

Upload a logo (owners)

Any image Pillow reads, up to 2 MB; stored as a square PNG of 256 pixels at most.

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_put_logo`

| Status | Returns |
|---|---|
| 200 | `OrganisationOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/orgs/{slug}/logo`

Go back to the generated emblem

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `OrganisationOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/orgs/{slug}/members`

List members

Their names and email addresses, which a token limited to some projects is not given.

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `MemberOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/orgs/{slug}/members`

Add an existing account, or change its role

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `MemberUpsert`

| Status | Returns |
|---|---|
| 200 | `MemberOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/orgs/{slug}/members/{username}`

Remove a member

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `username` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Other

#### `GET /`

Root

| Status | Returns |
|---|---|
| 200 | `object` |

#### `GET /admin`

Admin Console

The admin console, for install administrators; anyone else gets a page saying why not.

| Parameter | In | Required | Type |
|---|---|---|---|
| `section` | query | no | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /admin/{section}`

Admin Section

The admin console, for install administrators; anyone else gets a page saying why not.

| Parameter | In | Required | Type |
|---|---|---|---|
| `section` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /annotation/{project_name}`

Annotation

Annotation workspace for one project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `project_name` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /auth/2fa`

Auth.Two Factor

| Status | Returns |
|---|---|
| 200 | `string` |

#### `POST /auth/2fa`

Auth.Two Factor Post

**Body** (`application/x-www-form-urlencoded`): `Body_auth_two_factor_post_auth_2fa_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/invite/{token}`

Invitation

An invitation link: a signed-in account is asked to accept it; anyone else signs up (or in) first.

Opening the link joins nobody: a page on another site can send a signed-in
browser here, and its cookie comes along on that navigation.

| Parameter | In | Required | Type |
|---|---|---|---|
| `token` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /auth/invite/{token}`

Invitation Accept

Accept an invitation. A POST, so the session cookie (SameSite=Lax) only comes from this site's own form.

| Parameter | In | Required | Type |
|---|---|---|---|
| `token` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/login`

Auth.Login

| Status | Returns |
|---|---|
| 200 | `string` |

#### `POST /auth/login`

Auth.Login Post

**Body** (`application/x-www-form-urlencoded`): `Body_auth_login_post_auth_login_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/logout`

Auth.Logout

| Status | Returns |
|---|---|
| 200 | `object` |

#### `POST /auth/passkey`

Auth.Passkey Post

A verified passkey is both factors: it signs in without a password or code.

**Body** (`application/json`): `PasskeySignIn`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /auth/passkey/options`

Auth.Passkey Options

| Status | Returns |
|---|---|
| 200 | `object` |

#### `GET /auth/profile`

Auth.Profile

The profile moved into Settings; old links and bookmarks still land there.

| Status | Returns |
|---|---|
| 200 | `object` |

#### `POST /auth/profile`

Auth.Profile Post

Name, email and company. The password, API key and sign-in methods live under Security.

**Body** (`application/x-www-form-urlencoded`): `Body_auth_profile_post_auth_profile_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/register`

Auth.Register

| Parameter | In | Required | Type |
|---|---|---|---|
| `invite` | query | no | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `POST /auth/register`

Auth.Register Post

Make the account and sign it in. The page asks for no name: the username stands for it until there is one.

**Body** (`application/x-www-form-urlencoded`): `Body_auth_register_post_auth_register_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/reset_password`

Auth.Reset Password

| Status | Returns |
|---|---|
| 200 | `string` |

#### `POST /auth/reset_password`

Auth.Reset Password Post

Change a password, given the current one.

It used to set any account's password from its name alone, so anyone who
could reach the server could take over any account. A forgotten password
is now reset by an administrator: ``visiofirm users passwd <user>``.

**Body** (`application/x-www-form-urlencoded`): `Body_auth_reset_password_post_auth_reset_password_post`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /auth/signed-in`

Auth.Signed In

Where signing in for a page in another tab ends: that page hears of it, and goes on.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /dashboard/`

Dashboard

Project grid: the active projects, or with ``?archived=1`` the archived ones, in the chosen workspace.

| Parameter | In | Required | Type |
|---|---|---|---|
| `archived` | query | no | boolean |
| `workspace` | query | no | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /projects/new`

New Project

The project types side by side, and the form that creates one.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /projects/{filename}`

Serve Project File

Serve an image or video out of a project folder.

Authorisation and path containment happen here regardless of who
performs the transfer: with ``media_accel_prefix`` set, nginx does the
I/O via X-Accel-Redirect, so the files stay unreachable without a
session but never occupy the event loop.

The path is resolved before containment is checked, so "..", symlinks
and percent-encoded separators cannot escape the projects root --
unauthenticated GET /projects/../../etc/passwd used to return the file.

| Parameter | In | Required | Type |
|---|---|---|---|
| `filename` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /projects/{name}/analytics`

Project Analytics

Per-person and per-day analytics for one project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /projects/{name}/runs`

Project Runs

Prediction runs, evaluation against the Final set and saved evaluations.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /projects/{name}/settings`

Project Settings

One project's settings: general, classes, annotation layout, pre-annotation and the Danger Zone.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |

| Status | Returns |
|---|---|
| 200 | `string` |
| 422 | `HTTPValidationError` |

#### `GET /settings`

Settings

| Status | Returns |
|---|---|
| 200 | `object` |

#### `GET /settings/account`

Account Settings

Name, email and company.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /settings/admin`

Admin Settings

Install settings moved into the admin console; old links land on its agents section.

| Status | Returns |
|---|---|
| 200 | `object` |

#### `GET /settings/assistant`

Assistant Settings

LLM endpoints for the chat panel and MCP setup for external agents.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /settings/organisations`

Organisation Settings

The workspaces this account belongs to, and their members.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /settings/preferences`

Preferences Settings

How the editor draws, for this account.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /settings/security`

Security Settings

Password, passkeys, two-step sign-in, sessions and access tokens.

| Status | Returns |
|---|---|
| 200 | `string` |

#### `GET /settings/shortcuts`

Shortcuts Settings

The editors' keys, for this account.

| Status | Returns |
|---|---|
| 200 | `string` |

### Prediction Runs

#### `GET /api/v1/projects/{name}/evaluations`

List evaluations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `run_id` | query | no | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `EvaluationOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/evaluations/{evaluation_id}`

One evaluation

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `evaluation_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `EvaluationOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/runs`

List model runs

Every pre-annotation, detection, tracker, agent and import write, newest first.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `kind` | query | no | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `PredictionRunOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/runs/{run_id}`

One model run

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `run_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `PredictionRunOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/runs/{run_id}/evaluate`

Evaluate a model run against the Final set

Per task: per-class precision, recall, F1, AP, mAP@.5 and mAP@.5:.95, a confusion
matrix and per-item FP/FN counts; OCR adds detection F1, CER and WER per language.
``baseline_run_id`` evaluates a second run side by side.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `run_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `EvaluationRequest`

| Status | Returns |
|---|---|
| 201 | `EvaluationOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/uncertainty`

Images to label next by uncertainty

Active-learning lite: least confident (lowest top confidence), margin (top minus
next distinct confidence) or images with no suggestion above ``threshold``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `order` | query | no | string |
| `threshold` | query | no | number |
| `run_id` | query | no | string |
| `task` | query | no | string |
| `limit` | query | no | integer |
| `offset` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `UncertaintyOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Projects

#### `GET /api/v1/projects`

List projects

Every project in a workspace the signed-in account belongs to.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSummary[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects`

Create a project

Create a project, importing an upload into it when one is given.

Declared ``def``: importing reads every image, which must not stall the
event loop for everyone else.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `ProjectCreate`

| Status | Returns |
|---|---|
| 201 | `ProjectDetail` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/sample`

Get a sample project to practise on

A small project of drawings, some labelled and some with suggestions to check; no model is needed.

It is an ordinary project of yours, to change and delete as you like. Asked for
again in the same workspace, it is the one you already have.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SampleProjectCreate`

| Status | Returns |
|---|---|
| 200 | `SampleProject` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/suggest-name`

A project name that is still free

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `SuggestedName` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}`

Project detail

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectDetail` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}`

Delete a project

Images, videos, annotations and versions, for good. Owners only; works on an archived project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/archive`

Archive a project (read-only)

Hidden from the dashboard by default; it can still be read and exported, never changed.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/class-balance`

Class balance and what to do about it

Per class of one task (``?task=``, else the first): annotations, images, sizes (COCO
small/medium/large), share and whether it is short; for video, frames and tracks; then the
imbalance ratio and suggested next steps.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ClassBalance` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/classes`

List classes

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `string[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/classes`

Add classes

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassesAdd`

| Status | Returns |
|---|---|
| 200 | `ClassesResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/classes`

Reorder classes

Every class, in the order that numbers them in a YOLO export. Rename, merge and delete are below.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassesOrder`

| Status | Returns |
|---|---|
| 200 | `string[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/exports`

Export annotations

Build the dataset archive and stream it back.

It has the annotated images, and those approved or done with nothing on them; with ``unannotated`` the others
too. The header ``X-Export-Contents`` is their number, as ``/exports/contents`` gives it beforehand.

When files of the project are gone, ``missing_files.txt`` in the archive names them, and the header
``X-Missing-Files`` is their ``count`` and the first ``names``, as JSON.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ExportRequest`

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/exports/contents`

What an export would hold

How many images an export has, and how many are left out as nobody annotated them. Nothing is built.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ExportScope`

| Status | Returns |
|---|---|
| 200 | `ExportContents` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/exports/{token}/{filename}`

Download an export built earlier

The archive the ``export_dataset`` tool or a bulk export built, for a day after;
for anyone who may export the project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `token` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/imports`

Import an upload

Add an upload's images, videos, 3D scenes and annotations to an existing project.

Declared ``def`` for the same reason as project creation.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ImportRequest`

| Status | Returns |
|---|---|
| 200 | `ImportResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/settings`

Project settings

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/projects/{name}/settings`

Change project settings

Display name, description, labelling guide, annotation layout, pre-annotation defaults.

Only the fields sent change. The folder -- the name in every URL -- never does.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ProjectSettingsUpdate`

| Status | Returns |
|---|---|
| 200 | `ProjectSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/statistics`

Annotation progress and class balance

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectStatisticsOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/style`

Save annotation display style

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationStyle`

| Status | Returns |
|---|---|
| 200 | `Saved` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/transfer`

Transfer a project

To a workspace you own, or to a person's personal workspace. Their members' roles apply from then on.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ProjectTransfer`

| Status | Returns |
|---|---|
| 200 | `ProjectOwner` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/unarchive`

Make an archived project writable

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/visibility`

Change who can see a project

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `VisibilityChange`

| Status | Returns |
|---|---|
| 200 | `ProjectSettings` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Responses

#### `POST /api/v1/projects/{name}/items/meta`

Set metadata on many items

Set metadata by filename for many items at once, as a CSV/JSON sidecar does on upload.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ItemsMetaIn`

| Status | Returns |
|---|---|
| 200 | `MetaApplied` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/projects/{name}/items/{item_id}/meta`

Change an item's metadata

Read-only item metadata (device, site, shift...). Merges keys; a null value removes one.
``replace=true`` replaces the whole metadata object.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `item_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `ItemMetaPatch`

| Status | Returns |
|---|---|
| 200 | `ItemMetaOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/items/{item_id}/response`

One item's response

The item's field values and, on video, its timeline events and segments. The ``ETag`` header
fingerprints them; send it back as ``If-Match`` on a write to refuse a stale write.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `item_id` | path | yes | integer |
| `set` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ItemResponseOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/items/{item_id}/response`

Write an item's response

Replace the item's answers. Values are validated against the schema; blocking issues answer 400
with ``context.issues``; warnings are returned in ``validation`` and column values are refreshed
in the same transaction.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `item_id` | path | yes | integer |
| `set` | query | no | integer |
| `draft` | query | no | boolean |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ItemResponseSave`

| Status | Returns |
|---|---|
| 200 | `ItemResponseOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/items/{item_id}/response:validate`

Validate an item response without saving it

Inline field validation and the summary chip: blocking and warning issues against the schema.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `item_id` | path | yes | integer |
| `set` | query | no | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `ItemResponseSave`

| Status | Returns |
|---|---|
| 200 | `ResponseValidation` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Scenes

#### `GET /api/v1/projects/{name}/scenes/{filename}`

A scene's state and contents

Ready, still converting (with the job's progress), or failed (with why).

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `SceneOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/scenes/{filename}/click-box`

One click: the box round an object

The floor or table under the click is set aside, the points joined to it
are the object, and the box is fitted to them. ``def``: it is numpy and scipy.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ScenePoint`

| Status | Returns |
|---|---|
| 200 | `Box3DIn` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/scenes/{filename}/convert`

Convert a scene again

Retry a conversion that failed or never ran. Boxes stay: they are in the file's frame.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SceneConvert`

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/scenes/{filename}/data`

A converted scene, as the viewer streams it

The packed scene: a 112-byte header, the preview level, the rest, the triangles.

Layout in ``visiofirm.services.scenes``. The length is known up front, so
the browser can show how much of it has arrived.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/scenes/{filename}/fit-box`

Fit a box to the points inside it

Shrink or grow a box to the points within it, keeping its orientation.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `Box3DIn`

| Status | Returns |
|---|---|
| 200 | `Box3DIn` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/scenes/{filename}/up`

Level a scene's view on another up

Take another file axis as up, read it off the scan again, or flip it.

Only the view changes: the points and every box keep their coordinates.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SceneUpIn`

| Status | Returns |
|---|---|
| 200 | `SceneOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Schema

#### `GET /api/v1/projects/{name}/schema`

The project's schema (project.json)

Tasks (with their classes and object attributes), item fields, custom columns and field weights.
The ``ETag`` header changes with every version; send it back as ``If-Match`` when you change the schema.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `version` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSchemaDocument` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/projects/{name}/schema`

Change the project's schema

Apply a new ``project.json``. Additive changes apply at once; removing or retyping a field,
option, task or class answers 409 with an impact preview until ``confirm=true`` and a strategy
(``archive`` keeps old values/tasks; ``map`` reconciles or drops incompatible data). ``dry_run``
returns the preview without changing anything. ``If-Match`` with the ``ETag`` you read refuses the
change (412) if someone changed the schema since: without it, what they added is taken away again.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `dry_run` | query | no | boolean |
| `confirm` | query | no | boolean |
| `strategy` | query | no | `archive` | `map` |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SchemaUpdate`

| Status | Returns |
|---|---|
| 200 | `SchemaApplyResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 412 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/schema/versions`

A project's schema versions

Every snapshot of ``project.json``, oldest first, with the current version marked.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `SchemaVersionOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Segment

#### `POST /api/v1/projects/{name}/images/{filename}/segment`

Segment the object under a click

The object at the clicked points, as an outline and its bounds, and
with ``mask`` as its pixels too.

The first click on an image encodes it (tens of milliseconds on a GPU,
about a second on a CPU); later clicks on the same image reuse that.
With ``box3d`` the mask is also lifted into a metric 3D box, using the
image's depth map; an image without one gets it, which needs the right
to write.

Synchronous and ``def``: the work is GPU-bound, and Starlette runs a sync
handler in its threadpool rather than stalling the event loop.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentRequest`

| Status | Returns |
|---|---|
| 200 | `SegmentOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/segment/prepare`

Load the click model and encode an image ahead of a click

Sent when the annotator picks the one-click tool or moves to another
image with it, so the first click does not also pay for loading the model.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/segment/heartbeat`

Keep the click model loaded while an editor is open

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/segment/release`

An editor closed; drop the click model if no other is open

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Tasks

#### `GET /api/v1/annotation-types`

The annotation types

Every type a task can have: its media, scope, geometry and options (as JSON Schema),
export formats and pre-annotators. Types from plugins are listed too (provisional API).

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationTypeOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/tasks`

A project's tasks

In their order, each with its type, options and classes. A preset has one.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `archived` | query | no | boolean |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TaskOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/tasks`

Add a task

Boxes, rotated boxes, polygons and image classification can share an image project;
semantic masks and 3D boxes keep a project of their own for now.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `TaskCreate`

| Status | Returns |
|---|---|
| 201 | `TaskOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/projects/{name}/tasks/{key}`

Change a task

Rename it, change its options, move it, or archive it and bring it back.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `key` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `TaskUpdate`

| Status | Returns |
|---|---|
| 200 | `TaskOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/tasks/{key}`

Delete or archive a task

A task with no annotations is deleted, with its classes. One holding annotations
answers 409 with what it holds; send ``archive=true`` to archive it, keeping its work.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `key` | path | yes | string |
| `archive` | query | no | boolean |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TaskOut` |
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Templates

#### `GET /api/v1/templates`

List templates

The five built-in templates (Driving scenes, Retail shelf audit, Medical study,
Street multimodal, Count events in a video) and every saved custom template.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TemplateOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/templates`

Save a template

Save a ``project.json`` as a template: copy it from a project (``project``) or give a document.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `TemplateCreate`

| Status | Returns |
|---|---|
| 201 | `TemplateOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/templates/{key}`

One template

| Parameter | In | Required | Type |
|---|---|---|---|
| `key` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TemplateOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/templates/{key}`

Delete a saved template

Built-in templates cannot be deleted.

| Parameter | In | Required | Type |
|---|---|---|---|
| `key` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Tracks

#### `PATCH /api/v1/projects/{name}/tracks/{track_id}`

Change a track's label or attributes

Another class is of all its objects, on every frame at once.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `track_id` | path | yes | integer |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `TrackUpdate`

| Status | Returns |
|---|---|
| 200 | `TrackOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/projects/{name}/tracks/{track_id}/attributes`

Set an attribute on a track, for one frame, until the next change or to the end

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `track_id` | path | yes | integer |
| `task` | query | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `TrackAttributeSet`

| Status | Returns |
|---|---|
| 200 | `TrackAttributeOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/tracks/{track_id}/delete`

Delete a track

All its objects go with it, on every frame at once; suggestions among them are rejected.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `track_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `WholeTrackChange`

| Status | Returns |
|---|---|
| 200 | `TrackChanged` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/tracks/{track_id}/merge`

Merge a track into another one

All its objects go to the track ``into``, and it is gone. That one keeps its values, and gets those that
only the first has. Two tracks that share a frame are not merged: 409, with the ``frames``, and nothing
is changed. ``etags`` has the frames of both.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `track_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `TrackMerge`

| Status | Returns |
|---|---|
| 200 | `TrackChanged` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/tracks/{track_id}/split`

Split a track at a frame

What the track has from ``at_frame`` on goes to a new track of the same class and values, all of it or
nothing.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `track_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `TrackSplit`

| Status | Returns |
|---|---|
| 200 | `TrackChanged` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/tracks`

List a video's persistent tracks

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TrackOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/videos/{video_id}/tracks`

Start a track on a video

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `TrackCreate`

| Status | Returns |
|---|---|
| 201 | `TrackOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Uploads

#### `POST /api/v1/uploads`

Start an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 201 | `UploadCreated` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/uploads/{upload_id}`

Inspect an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `UploadStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/uploads/{upload_id}`

Discard an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/uploads/{upload_id}/annotations`

Preview the annotation files in an upload

Report what the uploaded annotation files contain, before importing.

ZIP and TAR archives are looked into. ``classes`` of the answer can be sent with
``attributes`` to ``POST /projects``: the import then finds every class it needs.

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `classes` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationSummary` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/uploads/{upload_id}/batch`

Send several small files at once

Store a batch of whole files in one request.

Importing hundreds of photos one request per file is slow and, behind a
proxy, fragile; the browser groups small files into batches of a few
megabytes and sends only large ones as chunks. Each file is judged on its
own: one with an unusable name, type or size is reported in ``rejected``
and the rest of the batch is still stored.

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_put_batch`

| Status | Returns |
|---|---|
| 200 | `BatchStored` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PUT /api/v1/uploads/{upload_id}/chunks`

Send one chunk

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_put_chunk`

| Status | Returns |
|---|---|
| 200 | `ChunkAccepted` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/uploads/{upload_id}/files`

Assemble a file

Concatenate a file's chunks in order and verify it arrived intact.

Asked twice, as after a time-out, it is done once: the second gets the same answer, or a 409 while the
file is still being assembled.

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/x-www-form-urlencoded`): `Body_assemble`

| Status | Returns |
|---|---|
| 200 | `FileAssembled` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Versions

#### `GET /api/v1/projects/{name}/versions`

Versioning status of a branch

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `branch` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `VersionStatus` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/versions/commits`

History

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `ref` | query | no | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `CommitOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/versions/commits`

Commit

Snapshot the branch's annotations (``main``: the live annotations).

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `CommitIn`

| Status | Returns |
|---|---|
| 201 | `CommitOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/versions/commits/{sha}`

One commit

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `sha` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `CommitOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/versions/diff`

What changed between two versions

Per image: annotations added, removed, relabelled ("van -> car") and moved.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `from` | query | no | string |
| `to` | query | no | string |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/versions/refs`

Branches and tags

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `kind` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `RefOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/versions/tags`

Tag a version

A tag names a commit forever; export from it for a reproducible dataset.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `TagIn`

| Status | Returns |
|---|---|
| 201 | `RefOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/projects/{name}/versions/tags/{tag}`

Delete a tag

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `tag` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Webhooks

#### `GET /api/v1/deliveries`

Delivery log across subscriptions

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | query | no | integer |
| `project` | query | no | string |
| `org` | query | no | string |
| `status` | query | no | `pending` | `success` | `failed` |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `WebhookDelivery[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/webhooks`

List webhook subscriptions

| Parameter | In | Required | Type |
|---|---|---|---|
| `project` | query | no | string |
| `org` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `WebhookOut[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/webhooks`

Create a webhook subscription

Project-scoped when ``project`` is given, else workspace-scoped (``org``, or the
caller's personal workspace). The answer carries the signing ``secret`` once.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `WebhookCreate`

| Status | Returns |
|---|---|
| 201 | `WebhookCreated` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/webhooks/events`

The events a webhook can subscribe to

The documented event names; a subscription may name them, or a glob such as
``annotations.*`` or ``*`` for every one of them.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `WebhookEvents` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/webhooks/{webhook_id}`

One webhook subscription

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `WebhookOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `PATCH /api/v1/webhooks/{webhook_id}`

Change a webhook subscription

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `WebhookUpdate`

| Status | Returns |
|---|---|
| 200 | `WebhookOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `DELETE /api/v1/webhooks/{webhook_id}`

Delete a webhook subscription and its delivery log

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/webhooks/{webhook_id}/deliveries`

A subscription's delivery log, newest first

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | path | yes | integer |
| `status` | query | no | `pending` | `success` | `failed` |
| `limit` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `WebhookDelivery[]` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver`

Deliver a past event again

Creates a new delivery with the same payload and schedules it.

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | path | yes | integer |
| `delivery_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 202 | `WebhookDelivery` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/webhooks/{webhook_id}/secret`

Replace a webhook's signing secret

For a secret that was lost or leaked. The new one is in this answer and nowhere else;
the old one stops signing at once.

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `WebhookCreated` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/webhooks/{webhook_id}/test`

Send a test delivery

POSTs a synthetic ``webhook.test`` event once, synchronously, and returns its log row.

| Parameter | In | Required | Type |
|---|---|---|---|
| `webhook_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `WebhookDelivery` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

### Workflow

#### `POST /api/v1/projects/{name}/assignments`

Assign images

Give images to people to annotate or review, replacing their open tasks of that kind;
``to: []`` returns them to the pool. ``split`` shares them evenly. Needs the review permission.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AssignmentCreate`

| Status | Returns |
|---|---|
| 200 | `AssignmentResult` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/claim`

Claim an image

Say you have the image open, and renew that every few minutes: a claim lapses ten
minutes after the last one. Others see it; it never blocks anyone's save.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImageTask` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/release`

Release an image

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/review`

Accept or reject an image

Accept a submitted image, or reject it with a comment, which becomes an issue on it; the
image goes back for rework as the project's rule says, or to ``assignee``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ReviewDecision`

| Status | Returns |
|---|---|
| 200 | `ImageTask` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/images/{filename}/skip`

Skip an image

Leave the image for now; the project decides whether it comes back to you. A reason
is posted as a comment, and the project may require one.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `SkipRequest`

| Status | Returns |
|---|---|
| 200 | `ImageTask` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `GET /api/v1/projects/{name}/queue`

Your queue

How many images your queue holds, how many are assigned to you by name, and the
project's task limit. While images are assigned to you to annotate, your queue is those, what you have
begun and what came back to you; the pool, assigned to nobody, follows once they are done. The same
queue is behind `/queue/next`, `/images?queue=annotate` and a bulk action's `queue`.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `kind` | query | no | `annotate` | `review` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `QueueOut` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |

#### `POST /api/v1/projects/{name}/queue/next`

Take the next task

The next image of your queue, claimed for you: what is assigned to you first, then
rework and what you have begun, and once nothing is assigned to you, the pool. ``image`` is null
when the queue is empty or you reached the limit. ``order`` picks by uncertainty instead (active
learning lite): what is assigned to you and rework still come first, and what you have begun is
ranked among the rest.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `kind` | query | no | `annotate` | `review` |
| `order` | query | no | string |
| `threshold` | query | no | number |
| `task` | query | no | string |
| `run_id` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `NextTask` |
| 400 | `ErrorResponse` |
| 401 | `ErrorResponse` |
| 403 | `ErrorResponse` |
| 404 | `ErrorResponse` |
| 409 | `ErrorResponse` |
| 422 | `ErrorResponse` |


## Models

### `AcceptPredictionsRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `min_confidence` | number | no | Only suggestions this sure. 0.5 when left out; no limit when ``annotation_ids`` names them. |
| `video_id` | integer | no |  |
| `images` | string[] | no | Only suggestions on these files. |
| `annotation_ids` | integer[] | no | Only these suggestions. |
| `origin` | string | no | Only suggestions from this origin; '*' is a wildcard. |
| `classes` | string[] | no | Only suggestions of these classes. |
| `run_id` | string | no | Only suggestions from this run. |
| `dry_run` | boolean | no | Report what would be accepted and change nothing. |

### `Accepted`

| Field | Type | Required | Description |
|---|---|---|---|
| `accepted` | integer | yes | Suggestions accepted as annotations. |
| `dry_run` | boolean | no |  |
| `would_accept` | integer | no |  |

### `Account`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `username` | string | yes |  |
| `email` | string | yes |  |
| `first_name` | string | yes |  |
| `last_name` | string | yes |  |
| `company` | string | no |  |
| `avatar` | string | yes |  |
| `has_api_key` | boolean | no | The key itself is shown once, when it is issued. |

### `AdminList`

| Field | Type | Required | Description |
|---|---|---|---|
| `install_admins` | integer[] | yes |  |

### `AdminOrg`

| Field | Type | Required | Description |
|---|---|---|---|
| `slug` | string | yes |  |
| `name` | string | yes |  |
| `personal` | boolean | yes |  |
| `owners` | string[] | yes |  |
| `members` | integer | yes |  |
| `projects` | integer | yes |  |
| `bytes` | integer | yes |  |
| `created_at` | string | yes |  |

### `AdminProject`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | The folder, as the API names projects. |
| `title` | string | yes |  |
| `org` | string | yes |  |
| `setup_type` | string | yes |  |
| `images` | integer | yes |  |
| `bytes` | integer | yes |  |
| `created_by` | string | yes |  |
| `created_at` | string | yes |  |
| `archived` | boolean | yes |  |

### `AdminSettings`

| Field | Type | Required | Description |
|---|---|---|---|
| `agents_enabled` | boolean | yes |  |
| `agents_may_administer` | boolean | yes | Whether MCP agents and the assistant may use administrator tools. |
| `install_admins` | integer[] | yes |  |
| `signup` | SignupSettings | yes |  |

### `AdminToken`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `kind` | string | yes |  |
| `name` | string | yes |  |
| `scopes` | string[] | yes |  |
| `projects` | string[] | yes |  |
| `client_id` | string | yes |  |
| `expires_at` | string | yes |  |
| `created_at` | string | yes |  |
| `last_used_at` | string | yes |  |
| `revoked` | boolean | yes |  |
| `owner` | string | yes |  |

### `AdminTokenIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `expires_in_days` | integer | no |  |

### `AdminUser`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `username` | string | yes |  |
| `email` | string | yes |  |
| `name` | string | yes |  |
| `created_at` | string | yes |  |
| `last_seen_at` | string | yes |  |
| `admin` | boolean | yes |  |
| `disabled` | boolean | yes |  |
| `two_factor` | boolean | yes |  |
| `organisations` | integer | yes |  |
| `projects` | integer | yes | Projects this account created. |

### `Admins`

| Field | Type | Required | Description |
|---|---|---|---|
| `user_ids` | integer[] | yes |  |

### `AgentConversation`

| Field | Type | Required | Description |
|---|---|---|---|
| `session` | AgentSession | yes |  |
| `messages` | AgentMessage[] | yes |  |

### `AgentDecided`

| Field | Type | Required | Description |
|---|---|---|---|
| `ok` | boolean | yes |  |

### `AgentMessage`

| Field | Type | Required | Description |
|---|---|---|---|
| `seq` | integer | yes |  |
| `role` | `user` | `assistant` | `tool` | `event` | yes |  |
| `content` | object | yes |  |
| `created_at` | string | yes |  |

### `AgentMessageSent`

| Field | Type | Required | Description |
|---|---|---|---|
| `seq` | integer | yes | The message's number: read the reply with after=seq. |
| `provider` | AgentProvider | yes |  |

### `AgentProvider`

An LLM endpoint to chat through. Its key is never read back, only whether it has one.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `base_url` | string | yes |  |
| `model` | string | yes |  |
| `vision` | boolean | yes |  |
| `source` | string | yes | user: your own; org: offered by your workspace. |
| `is_local` | boolean | yes | Served from this machine or a private network. |
| `has_key` | boolean | yes |  |

### `AgentProviderTest`

| Field | Type | Required | Description |
|---|---|---|---|
| `ok` | boolean | yes |  |
| `reply` | string | no | What the model said. |
| `tokens` | integer | no |  |
| `reason` | string | no | Why it did not answer, when it did not. |

### `AgentSession`

One conversation, or one run of an MCP client, and what it has used.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `project_id` | integer | yes |  |
| `project` | string | yes |  |
| `user_id` | integer | yes |  |
| `title` | string | yes |  |
| `channel` | string | yes |  |
| `status` | string | yes | idle, running, or waiting for an approval. |
| `running` | boolean | yes | Whether its worker is at work now. |
| `provider` | string | yes |  |
| `model` | string | yes |  |
| `ref` | string | yes |  |
| `prompt_tokens` | integer | yes |  |
| `completion_tokens` | integer | yes |  |
| `created_at` | string | yes |  |
| `updated_at` | string | yes |  |

### `AgentStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `agents_enabled` | boolean | yes |  |
| `configured` | boolean | yes | Whether an LLM endpoint is set up for you. |
| `chat_available` | boolean | yes |  |
| `providers` | AgentProvider[] | yes |  |
| `is_admin` | boolean | yes |  |
| `mcp_enabled` | boolean | yes |  |

### `AgentStopping`

| Field | Type | Required | Description |
|---|---|---|---|
| `stopping` | boolean | yes |  |

### `AgentsState`

| Field | Type | Required | Description |
|---|---|---|---|
| `agents_enabled` | boolean | yes |  |

### `AgentsSwitch`

| Field | Type | Required | Description |
|---|---|---|---|
| `enabled` | boolean | yes |  |

### `AggregateColumnSource`

An aggregate over a task's objects or timeline events.

``mean``, ``sum``, ``min`` and ``max`` aggregate the numeric/bool values of
an attribute (``field``); ``ratio`` is the share of objects whose attribute
is truthy or non-empty; ``text_ratio`` is the share with non-empty OCR text
and ``text_count`` how many have it.

| Field | Type | Required | Description |
|---|---|---|---|
| `type` | string | no |  |
| `task` | string | yes |  |
| `cls` | string | no | Only this class; every class when omitted. |
| `field` | string | no | Attribute key for mean/sum/min/max/ratio. |
| `op` | `count` | `mean` | `sum` | `min` | `max` | `ratio` | `text_ratio` | `text_count` | no |  |

### `AgreementColumnSource`

How far annotators agree on a task (or on one item field); give exactly one of them.

| Field | Type | Required | Description |
|---|---|---|---|
| `type` | string | no |  |
| `task` | string | no |  |
| `field` | string | no |  |

### `AnalyticsTotals`

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | integer | yes |  |
| `annotated_images` | integer | yes |  |
| `reviewed_images` | integer | yes |  |
| `objects` | integer | yes |  |
| `time_seconds` | number | yes |  |
| `time_per_image` | number | yes |  |
| `predictions_accepted` | integer | yes |  |
| `predictions_rejected` | integer | yes |  |
| `accept_rate` | number | yes |  |
| `agreement` | number | yes |  |

### `AnnotationBatch`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | object | no | Image filename to the annotations that replace its own. |
| `predictions` | object | no | Image filename to the suggestions that replace its earlier ones; annotations stay. |
| `mark_reviewed` | boolean | no | Mark the images given annotations as reviewed. |
| `origin` | string | no | Provenance of the suggestions; defaults to the caller. |
| `draft` | boolean | no | Keep work in progress without accepting anything: annotations sent with a confidence stay suggestions, and the images are not marked reviewed. Suggestions left out are dropped. |
| `if_match` | object | no | Image filename to the ETag it was read with: nothing is written if one changed since. |
| `stage` | object | no | Image filename to the stage it was read at: an approval sent twice then does not accept its own submission. |
| `ref` | string | no | Write the annotations to this branch instead of main. |

### `AnnotationIn`

One annotation as a client sends it.

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes | The class. One that no class can have, as it is longer than 255 characters or only dots, is refused (422) unless the project or the image has it already. |
| `type` | string | no |  |
| `bbox` | number[] | no | [x, y, width, height] in pixels. |
| `x` | number | no |  |
| `y` | number | no |  |
| `width` | number | no |  |
| `height` | number | no |  |
| `rotation` | number | no |  |
| `segmentation` | number[] | number[][] | no | Flat [x,y,...] or nested [[x,y,...]]. |
| `points` | object[] | number[][] | no |  |
| `box3d` | Box3DIn | no |  |
| `mask` | MaskIn | no | Semantic Segmentation: the class's pixels. |
| `confidence` | number | no |  |
| `origin` | string | no | Provenance of a suggestion sent with a confidence, e.g. 'tracker:csrt'. |
| `keyframe_frame` | integer | no | Frame this was drawn on. Interpolation and keyframe tracking need it. |
| `task` | string | no | Key of the task it answers; omit for the request's task, else the project's first. |
| `geometry` | object | no | Geometry of an annotation type beyond the built-in ones, as its geometry_schema describes. |
| `keypoints` | number[][] | object[] | no | Keypoints: [[x, y, v], ...] (or {x, y, v} objects) in the class skeleton's template order; v is 0 (not labelled), 1 (occluded) or 2 (visible). |
| `attributes` | object | no | Values for the class's attributes (see PUT .../classes/{name}/schema). |
| `text` | string | no | OCR: the transcription. |
| `reading_order` | integer | no | OCR: its place in the image's reading order, from 1. |
| `text_meta` | TextMeta | no | OCR: language, script, legibility, granularity. |
| `track_id` | integer | no | Video: the persistent track this object belongs to. |
| `run_id` | string | no | Model run this suggestion belongs to, when keeping its provenance. |

### `AnnotationOut`

One annotation as the API returns it.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | no |  |
| `image_id` | integer | no |  |
| `label` | string | yes |  |
| `type` | string | yes |  |
| `bbox` | number[] | no |  |
| `rotation` | number | no |  |
| `segmentation` | number[][] | no |  |
| `box3d` | Box3DIn | no |  |
| `mask` | MaskIn | no |  |
| `confidence` | number | no |  |
| `user_id` | integer | no |  |
| `origin` | string | no |  |
| `task_id` | integer | no | The task it answers; see the project's tasks. |
| `geometry` | object | no | Geometry of an annotation type beyond the built-in ones. |
| `keypoints` | number[][] | no | Keypoints: [[x, y, v], ...] in template order. |
| `attributes` | object | no | Values for the class's attributes. |
| `text` | string | no | OCR: the transcription. |
| `reading_order` | integer | no | OCR: its place in reading order, from 1. |
| `text_meta` | TextMeta | no | OCR: language, script, legibility, granularity. |
| `track_id` | integer | no | Video: the persistent track this object belongs to. |
| `run_id` | string | no | Model run that wrote this suggestion (and kept on accepted annotations). |

### `AnnotationPage`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationOut[] | yes |  |
| `predictions` | AnnotationOut[] | yes |  |
| `reviewed` | boolean | yes |  |
| `etag` | string | no | Send as If-Match to refuse a write on stale data. |
| `ref` | string | no |  |

### `AnnotationPatch`

Fields to change on one annotation; anything omitted is kept.

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | no | The class. One that no class can have, as it is longer than 255 characters or only dots, is refused (422) unless the project or the image has it already. |
| `bbox` | number[] | no | [x, y, width, height] in pixels. |
| `rotation` | number | no |  |
| `segmentation` | number[] | no |  |
| `box3d` | Box3DIn | no |  |
| `confidence` | number | no |  |
| `points` | object[] | number[][] | no |  |
| `keypoints` | number[][] | object[] | no |  |
| `attributes` | object | no |  |
| `text` | string | no |  |
| `reading_order` | integer | no |  |
| `text_meta` | TextMeta | no |  |
| `track_id` | integer | no |  |

### `AnnotationSave`

| Field | Type | Required | Description |
|---|---|---|---|
| `mark_reviewed` | boolean | no |  |
| `draft` | boolean | no | Keep work in progress without accepting anything: items sent with a confidence stay suggestions, and the image is not marked reviewed. Without it, a save is an approval and every item becomes the annotator's. |
| `annotations` | AnnotationIn[] | no |  |

### `AnnotationScope`

Which annotations a bulk change applies to. Filters combine with AND;
with none, every annotation of ``kind`` in the project matches.

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | string[] | no | Only on these files. |
| `annotation_ids` | integer[] | no | Only these ids. |
| `classes` | string[] | no | Only these classes. |
| `origin` | string | no | Only this origin; '*' is a wildcard. |
| `run_id` | string | no | Only suggestions of this run. |
| `kind` | `predictions` | `annotations` | `all` | no | predictions (suggestions nobody accepted yet), annotations (accepted) or all. |
| `dry_run` | boolean | no | Report what would change and change nothing. |

### `AnnotationSetCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `start` | `blank` | `predictions` | `final` | no | blank: an empty set. predictions: the image's suggestions, to correct. final: a copy of the final annotation. |

### `AnnotationSetOut`

One person's own annotation of one image.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `owner_id` | integer | yes |  |
| `owner` | string | yes | The annotator's full name. |
| `initials` | string | yes |  |
| `status` | `draft` | `submitted` | yes | draft: still being worked on. submitted: done, and counted in the agreement. |
| `objects` | integer | yes |  |
| `updated_at` | string | yes |  |
| `submitted_at` | string | yes |  |
| `mine` | boolean | yes | The set belongs to the caller. |
| `hidden` | boolean | yes | Blind mode keeps its objects from the caller until they submit their own set. |

### `AnnotationSetPage`

| Field | Type | Required | Description |
|---|---|---|---|
| `set` | AnnotationSetOut | yes |  |
| `annotations` | AnnotationOut[] | yes |  |

### `AnnotationSetSave`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationIn[] | no |  |
| `submit` | boolean | no | Mark the set done, so it counts in the agreement; false keeps it a draft. |

### `AnnotationSets`

An image's annotation sets, and what the caller may do with them.

| Field | Type | Required | Description |
|---|---|---|---|
| `sets` | AnnotationSetOut[] | yes |  |
| `blind` | boolean | yes | Annotators see no one else's set before submitting their own. |
| `can_review` | boolean | yes | The caller may merge the sets into the final annotation. |

### `AnnotationStyle`

| Field | Type | Required | Description |
|---|---|---|---|
| `style` | AnnotationStyleConfig | yes |  |

### `AnnotationStyleConfig`

The canvas's display settings, saved per project.

| Field | Type | Required | Description |
|---|---|---|---|
| `version` | integer | no |  |
| `defaults` | ClassStyle | no |  |
| `selected` | ClassStyle | no |  |
| `preannotation` | ClassStyle | no |  |
| `classes` | object | no |  |

### `AnnotationSummary`

What an upload's annotation files contain, before committing to import.

| Field | Type | Required | Description |
|---|---|---|---|
| `coco_files` | string[] | no |  |
| `yolo_files` | string[] | no |  |
| `annotated_images` | integer | no |  |
| `class_mapping` | object | no |  |
| `classes` | FoundClass[] | no | Every class the files list, in their order, also those that nothing has: a new project that takes them numbers them as the files do. |
| `ignored_files` | IgnoredAnnotationFile[] | no | Annotation files ignored or partly skipped, with the reason and entry count per file. |

### `AnnotationTypeOut`

One annotation type of the registry: what a task of it holds and how it travels.

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes |  |
| `version` | integer | yes |  |
| `label` | string | yes |  |
| `icon` | string | yes |  |
| `media` | `image` | `video` | `scene`[] | yes |  |
| `scope` | `object` | `item` | `timeline` | yes |  |
| `geometry_schema` | object | yes | JSON Schema of one annotation's geometry. |
| `config_schema` | object | yes | JSON Schema of a task's options. |
| `agreement` | string | yes | How two passes are compared; none keeps one annotation per item. |
| `export_formats` | object | yes | Each export format, and the media it serves. |
| `import_formats` | string[] | yes |  |
| `preannotators` | string[] | yes |  |
| `interpolates` | boolean | yes |  |
| `shares` | `image` | `video` | `scene`[] | yes | Media on which its tasks may share a project with other tasks; empty: a project of its own. |
| `builtin` | boolean | yes | Shipped with VisioFirm; others come from a plugin (provisional API). |

### `AnnotatorSettings`

How several people annotating the same image work together, per project.

| Field | Type | Required | Description |
|---|---|---|---|
| `blind` | boolean | no | Annotators see no one else's set of an image before submitting their own. |

### `ApiKey`

| Field | Type | Required | Description |
|---|---|---|---|
| `api_key` | string | yes |  |

### `AskToAdd`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | The task whose classes; the first when left out. |
| `action` | string | yes |  |
| `classes` | string[] | yes |  |

### `AskToDelete`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | The task whose classes; the first when left out. |
| `action` | string | yes |  |
| `name` | string | yes |  |
| `delete_annotations` | boolean | no |  |

### `AskToMerge`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | The task whose classes; the first when left out. |
| `action` | string | yes |  |
| `sources` | string[] | yes |  |
| `target` | string | yes |  |

### `AskToRecolour`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | The task whose classes; the first when left out. |
| `action` | string | yes |  |
| `name` | string | yes |  |
| `stroke_color` | string | no |  |
| `fill_color` | string | no |  |

### `AskToRename`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | The task whose classes; the first when left out. |
| `action` | string | yes |  |
| `from` | string | yes |  |
| `to` | string | yes |  |

### `AskToReorder`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | The task whose classes; the first when left out. |
| `action` | string | yes |  |
| `classes` | string[] | yes | Every class, in the order wanted. |

### `AssignmentCreate`

Hand images to people, or back to the pool.

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | string[] | yes | Filenames. |
| `to` | string[] | no | Usernames. Empty: back to the pool, where anyone may take them. |
| `kind` | `annotate` | `review` | no | To annotate, or to review. |
| `split` | boolean | no | Share the images evenly among the people, instead of giving each all of them. |

### `AssignmentResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | integer | yes | Images assigned, or returned to the pool. |
| `tasks` | integer | yes | Tasks opened: one per image and person. |

### `AttributeDef`

One field a class (or an item) asks for. Object attributes and item fields
share this definition, its value checks and its filters.

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes | Stable name, used as the value's key and in filters. |
| `type` | `select` | `choice` | `multi` | `bool` | `boolean` | `number` | `text` | `count` | `rating` | `date` | `datetime` | yes |  |
| `options` | string[] | no | The choices of a select or multi field. |
| `default` | JsonValue | no | Value a new object or item starts with. |
| `required` | boolean | no | Approving an object or item with no value for it is refused. |
| `scope` | `track` | `frame` | no | track: one value for a video track; frame: one per frame. |
| `hotkey` | string | no | Alt+<hotkey> toggles an object attribute; Shift+<hotkey> for an item field. |
| `description` | string | no |  |
| `min` | number | no | Smallest value of a number, count or rating. |
| `max` | number | no | Largest value of a number, count or rating. |
| `pattern` | string | no | Regular expression a text value must match whole. |
| `tolerance` | number | no | Agreement tolerance: numbers/dates in days for dates, ratings +-k. |
| `show_if` | ShowIf | no | Show only when another field on the same item/object has a value. |
| `group` | string | no | Side-panel group of this field. |
| `default_from` | string | no | Item fields: take the default from an item metadata key (meta.<key>). |
| `derive` | DeriveEvents | no | Count fields on video items: derive from an event task's events. |

### `AuditOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `ts` | string | yes |  |
| `username` | string | yes |  |
| `actor` | string | yes |  |
| `channel` | string | yes | web, api, mcp, agent, cli or system. |
| `action` | string | yes |  |
| `target` | string | yes |  |
| `details` | object | yes |  |

### `BackendInfo`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `available` | boolean | yes |  |
| `description` | string | yes |  |
| `missing` | string[] | no |  |

### `BatchSaved`

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | integer | yes | Images written. |
| `annotations` | integer | yes | Annotations written. |
| `predictions` | integer | yes | Suggestions written. |

### `BatchStored`

Outcome of sending several small files in one request.

| Field | Type | Required | Description |
|---|---|---|---|
| `stored` | FileAssembled[] | no |  |
| `rejected` | RejectedFile[] | no |  |

### `Body_assemble`

| Field | Type | Required | Description |
|---|---|---|---|
| `file_id` | string | yes |  |
| `filename` | string | yes |  |
| `total_chunks` | integer | yes |  |
| `checksum` | string | no | Optional MD5 of the whole file. |

### `Body_auth_login_post_auth_login_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `identifier` | string | yes |  |
| `password` | string | yes |  |
| `next` | string | no |  |

### `Body_auth_profile_post_auth_profile_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `first_name` | string | no |  |
| `last_name` | string | no |  |
| `email` | string | no |  |
| `company` | string | no |  |

### `Body_auth_register_post_auth_register_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `username` | string | yes |  |
| `email` | string | yes |  |
| `password` | string | yes |  |
| `first_name` | string | no |  |
| `last_name` | string | no |  |
| `company` | string | no |  |
| `invite` | string | no |  |

### `Body_auth_reset_password_post_auth_reset_password_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `identifier` | string | yes |  |
| `current_password` | string | yes |  |
| `password` | string | yes |  |
| `password_confirm` | string | yes |  |

### `Body_auth_two_factor_post_auth_2fa_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `code` | string | yes |  |

### `Body_put_batch`

| Field | Type | Required | Description |
|---|---|---|---|
| `files` | string[] | yes | Whole files, each under the upload limit. |

### `Body_put_chunk`

| Field | Type | Required | Description |
|---|---|---|---|
| `file_id` | string | yes | Client-chosen id, stable across a file's chunks. |
| `chunk_index` | integer | yes |  |
| `chunk` | string | yes |  |
| `filename` | string | no | The file's name, for GET /uploads/{id} to list it by until it is whole. |

### `Body_put_logo`

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | string | yes |  |

### `Body_put_mask`

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | string | yes | An indexed or greyscale PNG: index i + 1 is classes[i]. |

### `Body_upload_images`

| Field | Type | Required | Description |
|---|---|---|---|
| `files` | string[] | yes | One or more image files. |

### `Box3DIn`

An oriented 3D box in metres, in the camera frame.

| Field | Type | Required | Description |
|---|---|---|---|
| `cx` | number | yes |  |
| `cy` | number | yes |  |
| `cz` | number | yes | Metres in front of the camera; anywhere in a 3D scene. |
| `length` | number | yes | Extent along the view direction. |
| `width` | number | yes |  |
| `height` | number | yes |  |
| `yaw` | number | no | Radians about the camera's down axis. |
| `pitch` | number | no | Radians about the box's width axis, after yaw. |
| `roll` | number | no | Radians about the box's length axis, after pitch. |

### `BulkChange`

| Field | Type | Required | Description |
|---|---|---|---|
| `changed` | integer | no |  |
| `dry_run` | boolean | no |  |
| `would_change` | integer | no |  |
| `by_class` | object | no | Matching annotations per class. |
| `images` | string[] | no | Files they are on. |

### `BulkRequest`

Act on some selected images, or every image matching ``filter`` (all when absent).

| Field | Type | Required | Description |
|---|---|---|---|
| `action` | `assign` | `status` | `accept_predictions` | `discard_predictions` | `split` | `tag` | `flag` | `export` | `delete` | yes |  |
| `images` | string[] | no | Selected filenames. When given, only these are acted on; otherwise ``filter`` selects. |
| `filter` | FilterRule | FilterGroup | no | Structured rules selecting the matching images (same tree as /images/page). |
| `queue` | `annotate` | `review` | no | Only what the caller's queue holds: annotate or review. See `/queue`. |
| `to` | string[] | no | Usernames to assign to. |
| `kind` | `annotate` | `review` | no | assign: annotate or review. |
| `split_evenly` | boolean | no | assign: share the images out between the people. |
| `stage` | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` | no | status: the workflow stage to set. |
| `min_confidence` | number | no | accept_predictions: only suggestions this sure, 0.5 when left out. discard_predictions: only those this sure, every one when left out. |
| `origin` | string | no | accepted/discarded suggestions of this origin. |
| `classes` | string[] | no | Only these classes. |
| `split` | string | no | split: the split name to assign (train, val, test...); empty clears it. |
| `field` | string | no | tag: item field key (default: tags). |
| `value` | JsonValue | no | tag: the value (string or list of strings for a multi field). |
| `mode` | `set` | `add` | `remove` | no | tag: how to change the value. |
| `reason` | string | no |  |
| `format` | string | no | export: a format or VISIOFIRM_JSONL/PARQUET. |
| `tasks` | object | no | export: format per task key. |
| `split_choices` | string[] | no |  |
| `split_ratios` | object | no |  |
| `ref` | string | no |  |
| `extract_frames` | boolean | no |  |
| `semantic` | boolean | no |  |
| `unannotated` | boolean | no | export: also the images that nobody annotated, without labels. |

### `CameraOut`

The pinhole model a point cloud was unprojected with.

| Field | Type | Required | Description |
|---|---|---|---|
| `fx` | number | yes |  |
| `fy` | number | yes |  |
| `cx` | number | yes |  |
| `cy` | number | yes |  |
| `hfov_degrees` | number | yes |  |
| `inferred` | boolean | no | True when the depth backend estimated this camera rather than it being assumed. |
| `has_depth` | boolean | no | Whether the image has a depth map that can be shown. |

### `ChunkAccepted`

| Field | Type | Required | Description |
|---|---|---|---|
| `file_id` | string | yes |  |
| `chunk_index` | integer | yes |  |
| `received` | integer | yes |  |

### `ClassBalance`

How the labels are spread over classes, sizes and images, and what to do about it.

| Field | Type | Required | Description |
|---|---|---|---|
| `setup_type` | SetupType | yes |  |
| `unit` | `image` | `frame` | yes |  |
| `total_images` | integer | yes |  |
| `labelled_images` | integer | yes |  |
| `unlabelled_images` | integer | yes |  |
| `instances` | integer | yes |  |
| `predictions` | integer | yes |  |
| `objects_per_image` | number | yes | Mean accepted annotations per labelled image. |
| `max_objects_per_image` | integer | yes |  |
| `imbalance_ratio` | number | yes | Largest class over smallest non-empty class; None with fewer than two labelled classes. |
| `classes` | ClassBalanceRow[] | yes |  |
| `suggestions` | string[] | yes |  |

### `ClassBalanceRow`

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes |  |
| `instances` | integer | yes | Accepted annotations of this class. |
| `images` | integer | yes | Images (frames, in a video project) carrying at least one. |
| `predictions` | integer | yes | Suggestions of this class still waiting for review. |
| `share` | number | yes | Fraction of all accepted annotations, 0 to 1. |
| `under_represented` | boolean | yes | None at all, under half the mean per class, or the largest class has 3 times as many. |
| `sizes` | SizeBuckets | no | None where annotations have no extent. |
| `example_image` | string | no | An image carrying it, for similarity search. |
| `frames` | integer | no | Video: frames carrying it, keyframes or tracked. |
| `tracks` | integer | no | Video: unbroken runs of frames, per video. |

### `ClassChange`

| Field | Type | Required | Description |
|---|---|---|---|
| `changed` | integer | yes | Annotations relabelled or removed. |
| `dry_run` | boolean | no |  |
| `classes` | string[] | yes |  |

### `ClassDelete`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `delete_annotations` | boolean | no | Also delete annotations using it. |
| `dry_run` | boolean | no |  |

### `ClassDoc`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `attributes` | AttributeDef[] | no |  |
| `skeleton` | Skeleton | no |  |
| `hotkey` | string | no |  |

### `ClassLockOut`

Why you may not change the classes: your role, or a locked class list.

| Field | Type | Required | Description |
|---|---|---|---|
| `reason` | string | yes |  |
| `can_ask` | boolean | yes | You can ask for a change: POST /projects/{name}/classes/requests. |
| `decided_by` | string | yes | Who decides on what you ask for. |

### `ClassMerge`

| Field | Type | Required | Description |
|---|---|---|---|
| `sources` | string[] | yes |  |
| `target` | string | yes |  |
| `dry_run` | boolean | no |  |

### `ClassMetrics`

One class's detection (or classification) scores.

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes |  |
| `ground_truth` | integer | no |  |
| `predictions` | integer | no |  |
| `tp` | integer | no |  |
| `fp` | integer | no |  |
| `fn` | integer | no |  |
| `precision` | number | no |  |
| `recall` | number | no |  |
| `f1` | number | no |  |
| `ap` | number | no | Average precision at the evaluation IoU threshold (or confidence AP for classes). |
| `ap50` | number | no |  |

### `ClassRename`

| Field | Type | Required | Description |
|---|---|---|---|
| `new_name` | string | yes |  |
| `dry_run` | boolean | no |  |

### `ClassRenameByName`

| Field | Type | Required | Description |
|---|---|---|---|
| `new_name` | string | yes |  |
| `dry_run` | boolean | no |  |
| `name` | string | yes | The class as it is called now. |

### `ClassRequestOut`

A change of a locked class list that waits for a decision.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | string | yes |  |
| `action` | string | yes |  |
| `decided_by` | string | yes | Who decides. |

### `ClassSchemaIn`

What to change on a class's schema; an omitted field keeps its value.

| Field | Type | Required | Description |
|---|---|---|---|
| `attributes` | AttributeDef[] | no | The class's attributes, replacing its list; [] clears it. |
| `skeleton` | Skeleton | string | no | A skeleton template, a preset name ('coco17'), or null to clear it. |
| `hotkey` | string | no | A letter or a digit from 1 to 9, alone or with Shift ('c', 'shift+3'), or null for none. |

### `ClassSchemaOut`

A class's attribute schema, its skeleton template and its own key.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `attributes` | AttributeDef[] | no |  |
| `skeleton` | Skeleton | no |  |
| `hotkey` | string | no | The key that picks it, besides 1-9 by position. |

### `ClassStyle`

How one class is drawn. Every field falls back to ``defaults``.

Open to extra keys, unlike the rest of the schema: this is presentation
state the canvas owns, and a browser running yesterday's bundle must not
have its settings silently dropped by today's server.

| Field | Type | Required | Description |
|---|---|---|---|
| `stroke_color` | string | no |  |
| `fill_color` | string | no |  |
| `stroke_width` | number | no |  |
| `fill_opacity` | number | no |  |
| `render_mode` | `outline` | `fill` | `outline_fill` | no |  |
| `dash` | number[] | no |  |

### `ClassesAdd`

| Field | Type | Required | Description |
|---|---|---|---|
| `classes` | string[] | yes |  |

### `ClassesOrder`

| Field | Type | Required | Description |
|---|---|---|---|
| `classes` | string[] | yes | Every class of the project, in the new order (it numbers a YOLO export). |

### `ClassesResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `added` | integer | yes |  |
| `classes` | string[] | yes |  |

### `ClientErrorIn`

What a browser reports: an uncaught error, a rejected promise, a failed request or a broken image.

| Field | Type | Required | Description |
|---|---|---|---|
| `kind` | `error` | `rejection` | `http` | `image` | yes |  |
| `name` | string | yes | The error's name, e.g. TypeError. |
| `message` | string | yes |  |
| `stack` | string | no |  |
| `page` | string | yes | location.pathname of the page. |
| `request_id` | string | no | A failed request's id: its breadcrumbs join that request's server incident. |
| `method` | string | no |  |
| `url` | string | no | A failed request's path. |
| `status` | integer | no |  |
| `breadcrumbs` | Crumb[] | no |  |

### `ClientErrorOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `incident` | string | yes | The incident it was filed under. |

### `ColumnCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | no |  |
| `name` | string | yes |  |
| `source` | object | yes |  |
| `format` | `text` | `number` | `percent` | `ratio` | `date` | `datetime` | `choice` | `boolean` | `badge` | no |  |
| `position` | integer | no |  |
| `sortable` | boolean | no |  |
| `filterable` | boolean | no |  |
| `show_in_grid` | boolean | no |  |
| `show_in_editor` | boolean | no |  |

### `ColumnDoc`

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes |  |
| `name` | string | yes |  |
| `source` | object | yes |  |
| `format` | `text` | `number` | `percent` | `ratio` | `date` | `datetime` | `choice` | `boolean` | `badge` | no | How the value is shown; derived from the source/field when omitted. |
| `position` | integer | no |  |
| `sortable` | boolean | no |  |
| `filterable` | boolean | no |  |
| `show_in_grid` | boolean | no |  |
| `show_in_editor` | boolean | no |  |

### `ColumnUpdate`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no |  |
| `source` | object | no |  |
| `format` | `text` | `number` | `percent` | `ratio` | `date` | `datetime` | `choice` | `boolean` | `badge` | no |  |
| `position` | integer | no |  |
| `sortable` | boolean | no |  |
| `filterable` | boolean | no |  |
| `show_in_grid` | boolean | no |  |
| `show_in_editor` | boolean | no |  |

### `ColumnValueOut`

One custom column's materialised value on an item.

| Field | Type | Required | Description |
|---|---|---|---|
| `num` | number | no | Sortable/filterable number; null for text-only values. |
| `text` | string | no | Display text. |

### `CommentCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `body` | string | yes | Plain text; @username names a member. |
| `parent_id` | integer | no | Reply in this comment's thread. |
| `x` | number | no |  |
| `y` | number | no |  |
| `kind` | `comment` | `issue` | no |  |
| `category` | `wrong_class` | `missing_object` | `extra_object` | `inaccurate_shape` | `other` | no | An issue's category; 'other' if left out. |

### `CommentOut`

One remark on an image; replies carry the id of the comment that opened their thread.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `kind` | `comment` | `issue` | no | issue: something is wrong, under a category. |
| `category` | `wrong_class` | `missing_object` | `extra_object` | `inaccurate_shape` | `other` | no |  |
| `image` | string | yes | The image's filename. |
| `parent_id` | integer | yes |  |
| `author_id` | integer | yes |  |
| `author` | string | yes | The author's full name. |
| `initials` | string | yes |  |
| `body` | string | yes |  |
| `x` | number | yes | Where on the image it is pinned, in pixels; null for the whole image. |
| `y` | number | yes |  |
| `mentions` | string[] | yes | Usernames the comment names with @username. |
| `created_at` | string | yes |  |
| `updated_at` | string | yes |  |
| `resolved` | boolean | yes |  |
| `mine` | boolean | yes |  |

### `CommentPatch`

| Field | Type | Required | Description |
|---|---|---|---|
| `body` | string | no |  |
| `resolved` | boolean | no | Resolve or reopen the thread. |

### `CommitIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `message` | string | yes |  |
| `branch` | string | no |  |
| `allow_empty` | boolean | no |  |

### `CommitOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `sha` | string | yes |  |
| `parent` | string | yes |  |
| `merge_parent` | string | no |  |
| `branch` | string | yes |  |
| `message` | string | yes |  |
| `author_id` | integer | yes |  |
| `origin` | string | no |  |
| `created_at` | string | yes |  |
| `stats` | object | no |  |

### `CompareObject`

One object as the participants drew it, matched by overlap.

| Field | Type | Required | Description |
|---|---|---|---|
| `state` | `agreed` | `conflict` | `missing` | yes | agreed: everyone drew it with one label. conflict: the labels differ. missing: someone did not draw it. |
| `label` | string | yes | The label most participants gave it. |
| `iou` | number | yes | The smallest overlap between a member and the first one drawn. |
| `cer` | number | no | OCR: the largest pairwise character error rate between the members' transcriptions. |
| `members` | object | yes | Each participant's shape, by participant key. |
| `merged` | AnnotationOut | yes | What to keep: boxes averaged over the winning label's voters. |

### `CompareParticipant`

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes | 'set:<id>' for a person's set, 'final' or 'ai'. |
| `name` | string | yes |  |
| `initials` | string | no |  |

### `Comparison`

An image's annotations side by side, object by object.

| Field | Type | Required | Description |
|---|---|---|---|
| `participants` | CompareParticipant[] | yes |  |
| `objects` | CompareObject[] | yes |  |
| `pairwise` | PairAgreement[] | yes |  |
| `agreement` | number | yes | Mean pairwise F1 between the people; null under two. |
| `agreement_ai` | number | yes | The same with the suggestions as one more participant. |
| `fields` | FieldComparison[] | no | Field-by-field values and agreement for the item's fields. |
| `tasks` | TaskAgreement[] | no | Per-task agreement, with each task's agreement weight. |

### `ConfusionMatrix`

Ground-truth class by predicted class, with ``background`` for missed and spurious objects.

| Field | Type | Required | Description |
|---|---|---|---|
| `labels` | string[] | yes | The task's classes in order, any extra labels seen, then 'background'. |
| `matrix` | integer[][] | yes | Rows are ground truth, columns suggestions. |

### `ConnectedAgent`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes | The MCP client the token was made for. |
| `owner` | string | yes |  |
| `last_used_at` | string | yes |  |

### `Count`

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes |  |
| `count` | integer | yes |  |

### `CountColumnSource`

How many objects a task has (optionally of one class), or its timeline items.

| Field | Type | Required | Description |
|---|---|---|---|
| `type` | string | no |  |
| `task` | string | yes |  |
| `cls` | string | no | A class name of the task; every class when omitted. |

### `Crumb`

One thing that happened before an error: an API call, an editor action, a page load.

| Field | Type | Required | Description |
|---|---|---|---|
| `ts` | string | yes |  |
| `kind` | `api` | `action` | `nav` | yes |  |
| `message` | string | yes |  |
| `status` | integer | no |  |
| `ms` | integer | no |  |

### `DayAnalytics`

| Field | Type | Required | Description |
|---|---|---|---|
| `day` | string | yes | YYYY-MM-DD, in the report's time zone. |
| `images` | integer | yes | Images that received human annotations that day. |
| `objects` | integer | yes | Human annotations created or updated that day. |
| `time_seconds` | number | yes | Active time reported that day. |
| `reviewed` | integer | yes | Images approved that day. |
| `predictions_accepted` | integer | no |  |
| `predictions_rejected` | integer | no |  |

### `DecisionIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `tool_call_id` | string | yes |  |
| `approve` | boolean | yes |  |
| `provider_id` | integer | no |  |

### `DeleteImagesRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | string[] | yes |  |
| `dry_run` | boolean | no | Count what would be deleted; change nothing. |

### `Deleted`

| Field | Type | Required | Description |
|---|---|---|---|
| `deleted` | integer | yes |  |
| `dry_run` | boolean | no |  |
| `would_delete` | integer | no |  |

### `DepthModelOut`

One depth backend on offer.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `label` | string | yes |  |
| `backend` | `moge` | `yolo` | yes |  |
| `parameters_m` | number | yes | Parameter count, in millions. |
| `predicts_intrinsics` | boolean | yes | Whether it infers the camera, making the field of view setting unnecessary. |
| `note` | string | yes |  |
| `default` | boolean | yes |  |

### `DepthOut`

Where an image's depth map is and what it spans.

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `model` | string | yes |  |
| `min_depth` | number | yes | Nearest estimated depth, in metres. |
| `max_depth` | number | yes |  |
| `width` | integer | yes |  |
| `height` | integer | yes |  |
| `url` | string | yes | The 16-bit PNG, scaled between min and max depth. |
| `preview_url` | string | no | The same map colour-mapped for display; what the Depth view shows. |
| `camera` | CameraOut | no | The camera the backend inferred, if it inferred one. |

### `DepthRequest`

Ask for one image's depth map.

| Field | Type | Required | Description |
|---|---|---|---|
| `model` | string | no | A name from GET /depth/models. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `refresh` | boolean | no | Re-estimate even if one is cached. |

### `DeriveEvents`

A count field derived from one of the video's event tasks.

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | yes | Key of the event task. |
| `mode` | `must_match` | `suggest` | no | must_match: a mismatching count blocks; suggest: it only warns. |

### `DetectOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `detections` | AnnotationOut[] | yes |  |
| `saved` | integer | no |  |

### `DetectRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `prompt` | string | no | Free text, comma-separated phrases; results are labelled with the phrase. |
| `classes` | string[] | no | Project classes to look for (default: all). |
| `prompt_map` | object | no | Phrase per class, e.g. {'worker': 'person wearing a hard hat'}. |
| `mode` | `zero-shot` | `custom-model` | `clip` | no |  |
| `model` | string | no |  |
| `box_threshold` | number | no |  |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `save_as_predictions` | boolean | no | Also store the results as suggestions (replacing this image's earlier ones). |

### `DeviceInfo`

| Field | Type | Required | Description |
|---|---|---|---|
| `device` | string | yes | Resolved device and precision for this host. |
| `cuda_available` | boolean | yes |  |
| `gpu` | `cuda` | `mps` | no | The GPU this host has: NVIDIA's (cuda), Apple's (mps) or none. |
| `inference_installed` | boolean | yes |  |
| `workers` | integer | no | How many workers there are for this, where jobs go to workers: listed is what all of them have. 0: none is running. Null: the server runs the jobs itself, or was asked about itself. |

### `ErrorResponse`

| Field | Type | Required | Description |
|---|---|---|---|
| `error` | string | yes | Stable machine-readable code. |
| `detail` | string | yes |  |
| `context` | object | no |  |
| `request_id` | string | yes | The request's id, also in the X-Request-ID header; the server's log has it on every line. |
| `incident` | string | no | Set for unexpected failures; quote it in bug reports. |

### `EvaluationOut`

A stored evaluation of one run (and optionally a baseline run).

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `project` | string | yes |  |
| `run_id` | string | yes |  |
| `baseline_run_id` | string | no |  |
| `task` | string | no |  |
| `parameters` | object | no |  |
| `created_by` | integer | no |  |
| `created_by_name` | string | no |  |
| `created_at` | string | yes |  |
| `result` | EvaluationResult | yes |  |
| `baseline` | EvaluationResult | no |  |
| `outdated` | boolean | no | Measured in another way than evaluations are now: not to be compared with a new one. |
| `repeatable` | boolean | no | For an outdated one: what it measured is still stored, so that evaluating with the same parameters gives figures of today's method, against today's Final annotations. |

### `EvaluationRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | Evaluate only this task; all when omitted. |
| `baseline_run_id` | string | no | Also evaluate this run and return it side by side. |
| `iou_threshold` | number | no |  |
| `confidence_threshold` | number | no |  |

### `EvaluationResult`

A run evaluated per task against the Final (human) annotations.

| Field | Type | Required | Description |
|---|---|---|---|
| `run_id` | string | yes |  |
| `method` | integer | no | The way it was measured. Figures are only to be compared with those of the same method; 1 is every version before 2.0.0. |
| `task` | string | no | The task key this evaluation was limited to, if any. |
| `tasks` | TaskEvaluation[] | no |  |

### `ExportContents`

How many images an archive holds, and which are left out as nobody annotated them.

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | integer | yes | In the archive: the annotated, the empty and the unannotated ones. |
| `annotated` | integer | yes | With annotations of people. |
| `empty` | integer | yes | Approved or done with nothing on them: true negatives. |
| `unannotated` | integer | yes | In the archive although nobody annotated them, as asked. |
| `left_out` | integer | yes | Of those asked for, not in the archive as nobody annotated them. |

### `ExportRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `format` | string | no | Every task's format; or 'VISIOFIRM_JSONL' / 'VISIOFIRM_PARQUET' for every task in one file. |
| `tasks` | object | no | Task key to format, for the tasks to export; omit for every task, in ``format``. An image that only another task annotated is not annotated for these. |
| `images` | string[] | no | Image filenames (or server paths) to export; all when omitted. |
| `unannotated` | boolean | no | Also the images that nobody annotated, without labels. Those approved or done with nothing on them are always in the archive. |
| `ref` | string | no | Export a tag, branch or commit instead of the live annotations. |
| `videos` | string[] | no | Video filenames (or server paths) to export; all when omitted. |
| `split_choices` | string[] | no |  |
| `split_ratios` | object | no |  |
| `extract_frames` | boolean | no |  |
| `semantic` | boolean | no |  |

### `ExportScope`

Which images an export is of.

| Field | Type | Required | Description |
|---|---|---|---|
| `format` | string | no | Every task's format; or 'VISIOFIRM_JSONL' / 'VISIOFIRM_PARQUET' for every task in one file. |
| `tasks` | object | no | Task key to format, for the tasks to export; omit for every task, in ``format``. An image that only another task annotated is not annotated for these. |
| `images` | string[] | no | Image filenames (or server paths) to export; all when omitted. |
| `unannotated` | boolean | no | Also the images that nobody annotated, without labels. Those approved or done with nothing on them are always in the archive. |
| `ref` | string | no | Export a tag, branch or commit instead of the live annotations. |

### `Exporters`

| Field | Type | Required | Description |
|---|---|---|---|
| `sentry` | boolean | yes |  |
| `opentelemetry` | boolean | yes |  |

### `FieldColumnSource`

An item field's value, editable in the editor.

| Field | Type | Required | Description |
|---|---|---|---|
| `type` | string | no |  |
| `field` | string | yes |  |

### `FieldComparison`

How the participants' values for one field agree.

| Field | Type | Required | Description |
|---|---|---|---|
| `field` | string | yes |  |
| `type` | string | yes |  |
| `weight` | number | no |  |
| `values` | object | no | Each participant's value, by key. |
| `agreement` | number | no | Mean pairwise score, 0..1. |
| `merged` | JsonValue | no | What most participants answered; null when no answer has a majority. |

### `FileAssembled`

| Field | Type | Required | Description |
|---|---|---|---|
| `filename` | string | yes |  |
| `size` | integer | yes |  |

### `FilterGroup`

Rules combined with AND, OR or NOT. Groups nest.

| Field | Type | Required | Description |
|---|---|---|---|
| `op` | `and` | `or` | `not` | no |  |
| `rules` | FilterRule | FilterGroup[] | no |  |

### `FilterRule`

One filter rule of the image browser.

``key`` names the thing filtered (class, attribute, tag, annotator, reviewer,
status, stage, confidence, agreement, comments, size, origin, updated,
similarity, col, field, meta, text, split, flagged, objects, predictions,
filename, track, id). ``op`` is the comparison; ``value`` its operand.

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes |  |
| `op` | `eq` | `ne` | `in` | `not_in` | `gte` | `gt` | `lte` | `lt` | `between` | `contains` | `has` | `exists` | no |  |
| `value` | JsonValue | no |  |
| `name` | string | no |  |
| `column` | string | no |  |
| `task` | string | no |  |
| `class` | string | no |  |
| `dimension` | `width` | `height` | `area` | `min_side` | `max_side` | no |  |
| `target` | `agreement` | `agreement_ai` | no |  |
| `image` | string | no |  |
| `text` | string | no |  |
| `min_score` | number | no | Similarity: the least score (default 0). For an example image; a text scores 0.2 to 0.3 with the images it describes and little less with the others, so give it a limit instead. |
| `limit` | integer | no | Similarity: keep at most this many matches (default 1000). |
| `tz` | string | no | updated: IANA time zone the days are in, such as Europe/Paris; UTC when omitted. |
| `kind` | `any` | `comment` | `issue` | no |  |

### `FlagIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `reason` | string | yes |  |
| `annotation_id` | integer | no |  |

### `FlagOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `image_id` | integer | yes |  |
| `image` | string | no |  |
| `annotation_id` | integer | yes |  |
| `reason` | string | yes |  |
| `origin` | string | yes |  |
| `created_by` | integer | yes |  |
| `created_at` | string | yes |  |
| `resolved_at` | string | no |  |
| `resolved_by` | integer | no |  |
| `resolution` | string | no |  |

### `FlagResolve`

| Field | Type | Required | Description |
|---|---|---|---|
| `resolution` | string | no |  |

### `FoundClass`

A class that an upload's annotation files list.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `attributes` | AttributeDef[] | no | Attributes that take the values the files have for this class. |

### `FrameAnnotations`

One frame's annotations, split by who made them.

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationOut[] | no |  |
| `predictions` | AnnotationOut[] | no |  |
| `etag` | string | no | Send as If-Match to refuse a save of the frame on stale data. |

### `FrameOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `frame_number` | integer | yes |  |
| `timestamp` | number | yes | When the frame begins, in seconds from the video's first picture. |
| `seek_to` | number | yes | Go here to see the frame's picture, in seconds from the video's first one. |
| `subsampled` | boolean | yes |  |
| `reviewed` | boolean | no | The annotation of the frame was approved. |
| `beginning_is_damaged` | boolean | no | The video's first pictures cannot be shown. A player may then count from the first that can: take the frames' pictures from the server. |

### `FrameSave`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationIn[] | yes | All that is to be on the frame. |
| `etag` | string | no | The frame's ``etag`` as you read it: 409 where somebody saved it since. |

### `GithubIssue`

| Field | Type | Required | Description |
|---|---|---|---|
| `title` | string | yes |  |
| `body` | string | yes | Markdown without tokens, e-mails, cache paths or file names. |
| `url` | string | yes | A new-issue link with the title and body filled in. |

### `GridView`

How one person lays out one project's image browser. Saving one keeps the fields left out.

| Field | Type | Required | Description |
|---|---|---|---|
| `columns` | string[] | no | Shown columns, in order; empty means the default. |
| `per_row` | integer | no | Cards per row; null follows the thumbnail-size preference. |
| `filter` | JsonValue | no | The saved structured filter tree (same shape as the filter= parameter). |
| `sort` | string | no | The saved sort order (updated, -confidence, col:<key>...) |

### `GuideAck`

| Field | Type | Required | Description |
|---|---|---|---|
| `version` | integer | no | The version you read; refused (409) when the guide changed since. Omit for the latest. |

### `GuideOut`

The labelling guide, and whether you have read this version of it.

| Field | Type | Required | Description |
|---|---|---|---|
| `guide` | string | yes |  |
| `version` | integer | no | Counts the guide's changes; null before the first. |
| `updated_at` | string | no |  |
| `updated_by` | string | no |  |
| `acknowledged` | boolean | no |  |
| `acknowledged_at` | string | no |  |
| `required` | boolean | no | You must have read this version before you annotate: a plugin's rule. |
| `acknowledged_version` | integer | no | The latest version you read; older than `version` when it changed since. |

### `HTTPValidationError`

| Field | Type | Required | Description |
|---|---|---|---|
| `detail` | ValidationError[] | no |  |

### `Health`

| Field | Type | Required | Description |
|---|---|---|---|
| `status` | string | yes |  |
| `version` | string | yes |  |

### `IgnoredAnnotationFile`

An annotation file that was skipped, wholly or in part, and why.

| Field | Type | Required | Description |
|---|---|---|---|
| `filename` | string | yes |  |
| `reason` | string | yes | Why the file or its entries were skipped, in words a person can read. |
| `skipped` | integer | no | Annotation entries skipped; 0 when the whole file was ignored. |
| `total` | integer | no | Annotation entries the file held; 0 when it could not be read. |

### `ImageAnnotationSave`

| Field | Type | Required | Description |
|---|---|---|---|
| `mark_reviewed` | boolean | no |  |
| `draft` | boolean | no | Keep work in progress without accepting anything: items sent with a confidence stay suggestions, and the image is not marked reviewed. Without it, a save is an approval and every item becomes the annotator's. |
| `annotations` | AnnotationIn[] | no |  |
| `stage` | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` | no | With an approval, the stage the image was at when the person approved it. One that was submitted since stays waiting for review; without this, a reviewer's approval accepts it. |

### `ImageCountsOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `total` | integer | yes |  |
| `done` | integer | yes | Annotated or reviewed. |
| `pre_annotated` | integer | yes | Suggestions waiting for review, nothing else. |
| `unannotated` | integer | yes |  |
| `matching` | integer | yes | Images matching the filters of this request. |

### `ImageHistory`

| Field | Type | Required | Description |
|---|---|---|---|
| `saves` | SavedAnnotation[] | yes | Newest first. |

### `ImageOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `filename` | string | yes |  |
| `url` | string | yes |  |
| `thumbnail` | string | no | A small cached WebP preview, for grids. |
| `width` | integer | yes |  |
| `height` | integer | yes |  |
| `annotated` | boolean | no |  |
| `predicted` | boolean | no |  |
| `reviewed` | boolean | no |  |
| `annotator` | string | no | Initials of whoever approved the image. |
| `objects` | integer | no | Human annotations. |
| `predictions` | integer | no | Suggestions waiting for review. |
| `max_confidence` | number | no |  |
| `min_confidence` | number | no | Lowest confidence among the image's suggestions. |
| `uncertainty` | number | no | How unsure the suggestions are on average, 0..1 (highest at confidence 0.5); null when none. |
| `pre_annotator` | string | no | Origin of the model or agent output on the image, e.g. 'model:yolo11n'. |
| `classes` | string[] | no | Labels present, sorted. |
| `updated_at` | string | no |  |
| `open_flags` | integer | no |  |
| `annotators` | SetAnnotator[] | no | People who annotated the image on their own, oldest first. |
| `open_comments` | integer | no | Comment threads not resolved yet. |
| `agreement` | number | no | How far the annotators agree, 0..1; null until two of them submitted. |
| `agreement_ai` | number | no | The same with the suggestions counted as one more annotator. |
| `stage` | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` | no | Where the image stands: new, in_progress, submitted, in_review, rework, done. |
| `assignees` | TaskHolder[] | no | Open tasks on the image. |
| `claims` | TaskHolder[] | no | Who has the image open now (a soft claim, never a lock). |
| `open_issues` | integer | no | Open issues, the agents' review flags included. |
| `transcription` | string | no | OCR: the image's transcription in reading order, joined by newlines. |
| `columns` | object | no | Values of the project's custom columns, keyed by column key. |
| `fields` | object | no | The final answers to the project's item fields, such as its tags. |
| `split` | string | no | Dataset split assigned in bulk (train, val, test...); null when unassigned. |

### `ImagePage`

One page of the image browser.

| Field | Type | Required | Description |
|---|---|---|---|
| `items` | ImageOut[] | yes |  |
| `next_cursor` | string | no | Pass as ``after`` for the next page; null on the last page. |

### `ImagePosition`

| Field | Type | Required | Description |
|---|---|---|---|
| `index` | integer | yes | Zero-based position in the filtered, sorted list; null if absent. |

### `ImageTask`

One image in the team's workflow, as the caller sees it.

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `stage` | `new` | `in_progress` | `submitted` | `in_review` | `rework` | `done` | yes |  |
| `submitted_by` | string | yes | Who submitted it last. |
| `assignees` | TaskHolder[] | yes |  |
| `claims` | TaskHolder[] | yes | Who has it open now, the caller included. |
| `can_review` | boolean | yes | The caller may accept or reject it now. |

### `ImportRequest`

Add an existing upload's contents to a project already created.

| Field | Type | Required | Description |
|---|---|---|---|
| `upload_id` | string | yes |  |
| `target_fps` | number | no |  |
| `up_axis` | `auto` | `+z` | `+y` | `-y` | no | 3D scenes: the file's up axis, which the view is levelled on. 'auto' reads it off the scan's floor, or without one follows the format: +z for PLY, PCD, LAS/LAZ and STL, +y for OBJ and glTF; '-y' is a camera frame. |

### `ImportResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `new_images` | integer | yes |  |
| `new_videos` | integer | yes |  |
| `annotated_images` | integer | yes |  |
| `converting_scenes` | integer | no | 3D scenes queued for conversion; each opens once its job is done. |
| `rejected` | RejectedFile[] | no | Uploaded files that were not imported, or not whole, with the reason. |
| `advice` | string | no | What to do if the file of a taken name was lost; null when no name was taken. |

### `Incident`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes | Stable for the same error in the same place: the start of its fingerprint. |
| `source` | `server` | `browser` | `job` | `agent` | yes |  |
| `status` | `open` | `resolved` | `ignored` | yes |  |
| `title` | string | yes | The error's type, e.g. sqlalchemy.exc.OperationalError. |
| `message` | string | yes | The latest message, redacted. |
| `culprit` | string | yes | Where it happens: a route, 'job preannotate', 'tool detect', a page. |
| `release` | string | yes | The VisioFirm version it was last seen on. |
| `first_seen` | string | yes |  |
| `last_seen` | string | yes |  |
| `count` | integer | yes | Every occurrence, including those past the kept events. |
| `people` | integer | yes | Distinct accounts among the kept events. |
| `daily` | integer[] | yes | Events per day over the last 14 days, oldest first. |

### `IncidentDetail`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes | Stable for the same error in the same place: the start of its fingerprint. |
| `source` | `server` | `browser` | `job` | `agent` | yes |  |
| `status` | `open` | `resolved` | `ignored` | yes |  |
| `title` | string | yes | The error's type, e.g. sqlalchemy.exc.OperationalError. |
| `message` | string | yes | The latest message, redacted. |
| `culprit` | string | yes | Where it happens: a route, 'job preannotate', 'tool detect', a page. |
| `release` | string | yes | The VisioFirm version it was last seen on. |
| `first_seen` | string | yes |  |
| `last_seen` | string | yes |  |
| `count` | integer | yes | Every occurrence, including those past the kept events. |
| `people` | integer | yes | Distinct accounts among the kept events. |
| `daily` | integer[] | yes | Events per day over the last 14 days, oldest first. |
| `latest` | IncidentEvent | yes |  |

### `IncidentEvent`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `ts` | string | yes |  |
| `request_id` | string | yes |  |
| `username` | string | yes |  |
| `project` | string | yes |  |
| `route` | string | yes |  |
| `method` | string | yes |  |
| `status` | integer | yes |  |
| `duration_ms` | integer | yes |  |
| `message` | string | yes |  |
| `traceback` | string | yes | Redacted before it was stored. |
| `breadcrumbs` | Crumb[] | yes |  |
| `context` | object | yes | Channel, server, job, tool or page: whatever placed the event. |
| `user_agent` | string | yes |  |
| `release` | string | yes |  |
| `trace_id` | string | yes | The OpenTelemetry trace, when tracing is on. |
| `trace_url` | string | yes | A link to the trace, when VISIOFIRM_TRACE_URL is set. |

### `IncidentKpis`

| Field | Type | Required | Description |
|---|---|---|---|
| `open` | integer | yes |  |
| `new_today` | integer | yes | Open incidents first seen in the last 24 hours. |
| `events_24h` | integer | yes |  |
| `events_prev_24h` | integer | yes | Events in the 24 hours before that. |
| `people_24h` | integer | yes |  |
| `active_users` | integer | yes | Accounts signed in during the last seven days. |
| `browser_events_24h` | integer | yes |  |
| `browser_groups` | integer | yes | Open browser incidents. |
| `job_events_24h` | integer | yes |  |
| `job_groups` | integer | yes | Open job incidents. |
| `requests_24h` | integer | yes | Requests this server process answered in the last 24 hours. |
| `server_errors_24h` | integer | yes | Of those, answered with a 5xx. |

### `IncidentSettings`

| Field | Type | Required | Description |
|---|---|---|---|
| `retention_days` | integer | no | Incidents not seen for this long go. |
| `max_events` | integer | no | Events kept per incident, newest first. |

### `IncidentSettingsUpdate`

What to change; a setting left out stays as it is.

| Field | Type | Required | Description |
|---|---|---|---|
| `retention_days` | integer | no |  |
| `max_events` | integer | no |  |

### `IncidentStatusIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `status` | `open` | `resolved` | `ignored` | yes |  |

### `IncidentSummary`

| Field | Type | Required | Description |
|---|---|---|---|
| `kpis` | IncidentKpis | yes |  |
| `by_status` | object | yes |  |
| `releases` | string[] | yes | Releases incidents were seen on, newest first. |
| `projects` | string[] | yes | Projects that have incident events. |
| `exporters` | Exporters | yes |  |

### `InvitationCreated`

What an invitation produced: a member added at once, or a link to pass on.

| Field | Type | Required | Description |
|---|---|---|---|
| `member` | MemberOut | no |  |
| `invitation` | InvitationOut | no |  |
| `link` | string | no | Shown once; the app sends no email. |

### `InvitationIn`

Invite someone into a workspace.

With ``email`` of an existing account, that account is added at once, as
``PUT /members`` does. Any other address gets an invitation for that
address; without ``email`` the invitation is a link anyone holding it may use.

| Field | Type | Required | Description |
|---|---|---|---|
| `email` | string | no | Leave out for a link. |
| `role` | `owner` | `editor` | `viewer` | no |  |
| `expires_in_days` | integer | no |  |

### `InvitationOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `org` | string | yes | The workspace's slug. |
| `email` | string | yes | None for a link. |
| `role` | string | yes |  |
| `created_at` | string | yes |  |
| `expires_at` | string | yes |  |

### `ItemErrorCounts`

One image's (or video's) errors at the evaluation thresholds.

| Field | Type | Required | Description |
|---|---|---|---|
| `item_id` | integer | no |  |
| `filename` | string | yes |  |
| `tp` | integer | no |  |
| `fp` | integer | no |  |
| `fn` | integer | no |  |
| `ground_truth` | integer | no |  |
| `predictions` | integer | no |  |

### `ItemMetaIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `filename` | string | yes |  |
| `meta` | object | yes |  |

### `ItemMetaOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `item_id` | integer | yes |  |
| `kind` | `image` | `video` | yes |  |
| `filename` | string | yes |  |
| `meta` | object | no |  |

### `ItemMetaPatch`

| Field | Type | Required | Description |
|---|---|---|---|
| `meta` | object | yes | Keys to set; a null value removes the key. |
| `replace` | boolean | no | Replace the whole metadata object instead of merging. |

### `ItemResponseOut`

One item's answers: field values, timeline events and segments.

| Field | Type | Required | Description |
|---|---|---|---|
| `item_id` | integer | yes |  |
| `kind` | `image` | `video` | yes |  |
| `set_id` | integer | yes | 0 for the final answer; an annotation set id for a personal pass. |
| `values` | object | no |  |
| `fields` | object | no | Synonym of values: the item's field values. |
| `events` | TimelineItemOut[] | no |  |
| `segments` | TimelineItemOut[] | no |  |
| `schema_version` | integer | yes |  |
| `current_schema_version` | integer | yes |  |
| `etag` | string | no |  |
| `origin` | string | no |  |
| `confidence` | number | no |  |
| `run_id` | string | no |  |
| `updated_at` | string | no |  |
| `meta` | object | no | Read-only item metadata. |
| `validation` | ValidationIssue[] | no |  |

### `ItemResponseSave`

| Field | Type | Required | Description |
|---|---|---|---|
| `values` | object | no |  |
| `events` | TimelineItemIn[] | no |  |
| `segments` | TimelineItemIn[] | no |  |
| `schema_version` | integer | no | The schema version the client wrote against; recorded when given. |
| `origin` | string | no |  |
| `confidence` | number | no |  |
| `run_id` | string | no |  |

### `ItemsMetaIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `items` | ItemMetaIn[] | yes |  |
| `merge` | boolean | no |  |

### `JobCounts`

| Field | Type | Required | Description |
|---|---|---|---|
| `done` | integer | yes |  |
| `total` | integer | yes |  |
| `items` | string | no | What is counted: 'images', 'frames'. |

### `JobStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `kind` | string | yes |  |
| `target` | string | no | What the job works on, e.g. 'preannotate:<project>'; one live job per target. |
| `state` | `pending` | `running` | `completed` | `failed` | `cancelled` | yes |  |
| `progress` | number | yes |  |
| `detail` | string | no | What it is doing, or why it failed, in words to show. |
| `result` | object | no | What the finished job reported: counters and identifiers, e.g. {'processed': 12, 'by_class': {'car': 30}} or a bulk action's counts and export link. |
| `request_id` | string | no | The request that started the job. |
| `started_at` | number | no | When a worker started it, in Unix seconds. |
| `eta_s` | number | no | Seconds left at the pace so far, while it runs. |
| `counts` | JobCounts | no |  |
| `error_code` | string | no | Why it failed: an error code such as 'cuda_oom' or 'internal_error'. |
| `incident` | string | no | The incident an unexpected failure was filed under, for the administrator. |

### `JsonValue`

_No fields._

### `Kpis`

| Field | Type | Required | Description |
|---|---|---|---|
| `users` | integer | yes |  |
| `active_users` | integer | yes | Signed in during the last seven days. |
| `disabled_users` | integer | yes |  |
| `organisations` | integer | yes | Shared workspaces; personal workspaces are left out. |
| `projects` | integer | yes |  |
| `archived_projects` | integer | yes |  |
| `images` | integer | yes |  |
| `annotations` | integer | yes |  |
| `pending_predictions` | integer | yes |  |
| `storage_bytes` | integer | yes |  |
| `free_bytes` | integer | yes |  |
| `open_incidents` | integer | yes | Unexpected errors waiting for an administrator (Incidents). |

### `LabelingGuide`

| Field | Type | Required | Description |
|---|---|---|---|
| `guide` | string | yes |  |

### `LiftRequest`

A 2D rectangle to stand a 3D box in, or an object's outline to fit one to.

| Field | Type | Required | Description |
|---|---|---|---|
| `x` | number | yes | Left edge, in image pixels. |
| `y` | number | yes | Top edge, in image pixels. |
| `width` | number | yes |  |
| `height` | number | yes |  |
| `polygon` | object[][] | no | The object's outline in image pixels, as a one-click segmentation gives it. When present the box is fitted to the depth inside it, turned to face the way the object does; the rectangle is then only its bounds. |
| `model` | string | no | Depth model; the cached one by default. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |

### `Live`

| Field | Type | Required | Description |
|---|---|---|---|
| `jobs` | LiveJob[] | yes |  |
| `sessions` | integer | yes | Browser sessions signed in and not expired. |
| `segmenter_loaded` | boolean | yes |  |
| `weights` | StorageItem[] | yes | Model weights downloaded on this host. |
| `agent_sessions` | integer | yes | Assistant and MCP sessions working right now. |
| `agents` | ConnectedAgent[] | yes | MCP clients holding a live token, last used first. |

### `LiveJob`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `kind` | string | yes |  |
| `state` | string | yes |  |
| `progress` | number | yes |  |
| `owner` | string | yes |  |

### `LlmModelUsage`

| Field | Type | Required | Description |
|---|---|---|---|
| `model` | string | yes |  |
| `prompt_tokens` | integer | yes |  |
| `completion_tokens` | integer | yes |  |
| `calls` | integer | yes |  |

### `LlmTotals`

| Field | Type | Required | Description |
|---|---|---|---|
| `prompt_tokens` | integer | yes |  |
| `completion_tokens` | integer | yes |  |
| `calls` | integer | yes |  |

### `LlmUsage`

| Field | Type | Required | Description |
|---|---|---|---|
| `days` | integer | yes |  |
| `by_model` | LlmModelUsage[] | yes |  |
| `total` | LlmTotals | yes |  |

### `MaskIn`

One class's pixels on one image, as COCO's uncompressed RLE.

| Field | Type | Required | Description |
|---|---|---|---|
| `size` | object[] | yes | [height, width] of the image. |
| `counts` | integer[] | yes | Alternating unlabelled and labelled run lengths, starting unlabelled, over the pixels in column-major order. |

### `McpClientOut`

An agent visiofirm-mcp knows how to set up, and what to paste into it.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `name` | string | yes |  |
| `kind` | string | yes |  |
| `detected` | boolean | yes | Whether it is installed on the server's machine. |
| `note` | string | no |  |
| `remote_ok` | boolean | no | Whether it can use a server over HTTP. |
| `snippet` | string | no |  |

### `McpConnect`

| Field | Type | Required | Description |
|---|---|---|---|
| `clients` | string[] | yes |  |
| `project` | string | no |  |

### `McpConnected`

| Field | Type | Required | Description |
|---|---|---|---|
| `client` | string | yes |  |
| `ok` | boolean | yes |  |
| `message` | string | yes |  |
| `note` | string | no |  |
| `token_id` | integer | no |  |

### `McpDisconnected`

| Field | Type | Required | Description |
|---|---|---|---|
| `client` | string | yes |  |
| `message` | string | yes |  |
| `revoked_tokens` | integer | yes |  |

### `McpInstalled`

| Field | Type | Required | Description |
|---|---|---|---|
| `installed` | boolean | yes |  |
| `version` | string | yes |  |
| `output` | string | yes |  |

### `McpSnippets`

| Field | Type | Required | Description |
|---|---|---|---|
| `project` | string | no |  |
| `remote_url` | string | no |  |
| `token_name` | string | no |  |

### `McpSnippetsOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `token` | string | yes | A new access token, already filled in to the snippets. Shown once. |
| `token_id` | integer | yes |  |
| `clients` | McpClientOut[] | yes |  |
| `install` | string | yes |  |

### `McpStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `enabled` | boolean | yes |  |
| `installed` | boolean | yes |  |
| `version` | string | yes |  |
| `source` | string | yes |  |
| `local` | boolean | yes | Whether you are calling from the server's own machine. |
| `can_install_server` | boolean | yes |  |
| `can_configure_clients` | boolean | yes |  |
| `server_url` | string | yes |  |
| `clients` | McpClientOut[] | yes |  |
| `connected` | TokenOut[] | yes |  |

### `McpSwitch`

| Field | Type | Required | Description |
|---|---|---|---|
| `enabled` | boolean | yes |  |

### `McpSwitched`

| Field | Type | Required | Description |
|---|---|---|---|
| `enabled` | boolean | yes |  |

### `MemberOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `username` | string | yes |  |
| `email` | string | yes |  |
| `role` | string | yes |  |

### `MemberUpsert`

| Field | Type | Required | Description |
|---|---|---|---|
| `username` | string | yes | Username or email. |
| `role` | `owner` | `editor` | `viewer` | no | Left out, a member keeps their role and someone new joins as an editor. |

### `MessageIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `text` | string | yes |  |
| `provider_id` | integer | no |  |
| `upload_id` | string | no | Files attached to the message, sent first through /uploads. |

### `MetaApplied`

| Field | Type | Required | Description |
|---|---|---|---|
| `updated` | integer | yes |  |
| `missing` | string[] | no | Names not found in the project. |

### `MetaColumnSource`

A read-only item metadata key (device, site, shift...).

| Field | Type | Required | Description |
|---|---|---|---|
| `type` | string | no |  |
| `meta` | string | yes |  |

### `ModelCatalog`

| Field | Type | Required | Description |
|---|---|---|---|
| `segmenters` | BackendInfo[] | yes |  |
| `detectors` | object | yes | Published weights per task: detect, segment, obb, classify, semantic. |
| `open_vocabulary` | string[] | no | Zero-shot detectors addressed by name rather than a weight file. |
| `ocr` | OcrEngineInfo[] | no | Local OCR engines, default first: RapidOCR, docTR, Tesseract. |
| `device` | string | yes | Resolved device and precision for this host. |
| `workers` | integer | no | How many workers there are for this, where jobs go to workers: listed is what all of them have. 0: none is running. Null: the server runs the jobs itself, or was asked about itself. |

### `NextTask`

The next image of your queue, claimed for you; null when the queue is empty or you reached the limit.

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | ImageTask | yes |  |
| `queue` | QueueOut | yes |  |

### `OcrEngineInfo`

One local OCR engine: its licence, runtime and whether it can run here.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `label` | string | yes |  |
| `licence` | string | yes |  |
| `runtime` | string | yes |  |
| `description` | string | yes |  |
| `available` | boolean | yes |  |
| `missing` | string[] | no |  |
| `default` | boolean | no |  |

### `OcrLanguageMetrics`

| Field | Type | Required | Description |
|---|---|---|---|
| `language` | string | yes |  |
| `ground_truth` | integer | no |  |
| `matched` | integer | no |  |
| `cer` | number | no |  |
| `wer` | number | no |  |
| `accuracy` | number | no | Share of ground-truth regions with an exactly matching transcription. |
| `char_accuracy` | number | no | 1 - CER. |
| `word_accuracy` | number | no | 1 - WER. |

### `OcrMetrics`

OCR evaluation: region detection plus transcription error rates.

| Field | Type | Required | Description |
|---|---|---|---|
| `detection_precision` | number | no |  |
| `detection_recall` | number | no |  |
| `detection_f1` | number | no |  |
| `matched` | integer | no |  |
| `cer` | number | no | Mean character error rate over ground-truth regions; a miss counts as 1. |
| `wer` | number | no | Mean word error rate over ground-truth regions; a miss counts as 1. |
| `languages` | OcrLanguageMetrics[] | no |  |

### `OcrRegionIn`

The part of an image to read: a box, a rotated box or a polygon in pixels.

| Field | Type | Required | Description |
|---|---|---|---|
| `bbox` | number[] | no | [x, y, width, height] in pixels. |
| `rotation` | number | no |  |
| `polygon` | number[] | no | Flat [x0, y0, x1, y1, ...] in pixels. |

### `OcrRegionOut`

One region the OCR engine read.

| Field | Type | Required | Description |
|---|---|---|---|
| `bbox` | number[] | yes | [x, y, width, height] in pixels. |
| `polygon` | number[] | yes | Flat [x0, y0, x1, y1, ...] corners in pixels. |
| `rotation` | number | no |  |
| `text` | string | yes |  |
| `confidence` | number | no |  |
| `text_meta` | TextMeta | yes |  |

### `OcrRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `region` | OcrRegionIn | no | Read only this region; omit to find and read every region on the image. |
| `engine` | string | no | 'auto', 'rapidocr', 'doctr' or 'tesseract'. |
| `languages` | string[] | no | BCP-47 codes; the task's default when omitted. |
| `granularity` | `word` | `line` | `block` | no |  |
| `task` | string | no |  |

### `OcrResult`

What one synchronous OCR read found.

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `engine` | string | yes |  |
| `text` | string | yes | All regions joined in reading order. |
| `regions` | OcrRegionOut[] | yes |  |

### `OrgUsage`

| Field | Type | Required | Description |
|---|---|---|---|
| `org` | string | yes |  |
| `name` | string | yes |  |
| `people` | integer | yes |  |
| `accepted` | integer | yes |  |
| `rejected` | integer | no |  |
| `seconds` | number | no |  |
| `accuracy` | number | no |  |

### `OrganisationCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |

### `OrganisationOut`

A workspace the signed-in account belongs to.

| Field | Type | Required | Description |
|---|---|---|---|
| `slug` | string | yes |  |
| `name` | string | yes |  |
| `personal` | boolean | yes |  |
| `role` | string | yes |  |
| `members` | integer | no | How many accounts belong to it. |
| `logo_url` | string | no | The logo an owner uploaded; none for the emblem. |

### `Overview`

| Field | Type | Required | Description |
|---|---|---|---|
| `kpis` | Kpis | yes |  |
| `usage` | Usage | yes |  |
| `storage_by_org` | StorageItem[] | yes |  |
| `projects_by_type` | Count[] | yes |  |
| `live` | Live | yes |  |
| `attention` | string[] | yes | Things an administrator may want to act on. |
| `recent` | AuditOut[] | yes |  |

### `PairAgreement`

| Field | Type | Required | Description |
|---|---|---|---|
| `a` | string | yes |  |
| `b` | string | yes |  |
| `f1` | number | yes |  |

### `PasskeyCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `credential` | string | yes | The JSON of the browser's PublicKeyCredential (credential.toJSON()). |
| `name` | string | no |  |

### `PasskeyOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `created_at` | string | yes |  |
| `last_used_at` | string | yes |  |

### `PasskeyRename`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |

### `PasskeySignIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `credential` | string | yes |  |
| `next` | string | no |  |

### `PasswordChange`

| Field | Type | Required | Description |
|---|---|---|---|
| `current_password` | string | yes |  |
| `new_password` | string | yes |  |

### `PasswordConfirm`

Re-entering the password guards changes to how the account signs in.

| Field | Type | Required | Description |
|---|---|---|---|
| `password` | string | yes |  |

### `PersonAnalytics`

| Field | Type | Required | Description |
|---|---|---|---|
| `user_id` | integer | yes |  |
| `username` | string | yes |  |
| `name` | string | yes |  |
| `initials` | string | no |  |
| `images` | integer | yes | Images the person annotated or worked on in the period. |
| `objects` | integer | yes | Human annotations (including submitted passes) they made. |
| `time_seconds` | number | yes | Active seconds reported in the period. |
| `time_per_image` | number | yes | Active seconds per annotated image; null without work. |
| `reviews_accepted` | integer | yes | Images they approved as reviewer in the period. |
| `reviews_rejected` | integer | yes | Rejections/issues they filed in the period. |
| `review_accept_rate` | number | yes | Accepted / (accepted + rejected); null with none. |
| `predictions_accepted` | integer | yes | Suggestions they accepted. |
| `predictions_rejected` | integer | yes | Suggestions they rejected. |
| `accept_rate` | number | yes | Accepted / (accepted + rejected); null with none. |
| `agreement` | number | yes | Mean image agreement where they annotated; null without. |
| `accuracy` | number | yes | How closely their submitted passes match other people's on the same images, 0 to 1 (F1 for shapes, OKS for keypoints, character accuracy for text); null until someone else submitted a pass on one. |

### `PreannotateRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `mode` | `zero-shot` | `custom-model` | `clip` | `ocr` | no |  |
| `engine` | string | no | OCR mode only: 'auto' (RapidOCR when installed), 'rapidocr', 'doctr' or 'tesseract'. |
| `languages` | string[] | no | OCR mode only: BCP-47 language codes; the task's default when omitted. |
| `granularity` | `word` | `line` | `block` | no | OCR mode only: word, line or block. |
| `model` | string | no | 'tiny'/'base' for Grounding DINO, an RT-DETRv2 name ('rtdetr-v2-r18' …), on a Semantic Segmentation project a scene model ('eomt-small-coco', 'eomt-large-ade', 'upernet-convnext-tiny', 'segformer-b0-ade'), or with the ultralytics extra a YOLO weight name or path. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `box_threshold` | number | no |  |
| `segmenter` | string | no | Segmentation backend; see GET /api/v1/models. 'auto' is SAM 2.1 tiny. |
| `images` | string[] | no | Only these files (annotated or not; their earlier suggestions are replaced). Omit for every image with neither annotations nor suggestions. |
| `classes` | string[] | no | Only these project classes. |
| `prompt_map` | object | no | Detector phrase per class, e.g. {'worker': 'person wearing a hard hat'}. |
| `task` | string | no | The task to fill (its key); the project's first when omitted. |

### `PreannotationDefaults`

Where the pre-annotation dialog and the editor's suggestion filter start, per project.

| Field | Type | Required | Description |
|---|---|---|---|
| `box_threshold` | number | no | Confidence floor the pre-annotation dialog starts at. |
| `review_threshold` | number | no | Suggestions below this start hidden in the editor. |
| `reveal` | `always` | `on_demand` | no | always: suggestions show on open. on_demand: they stay hidden until the annotator draws a first region or asks to reveal them. |

### `PredictionColumnSource`

A statistic of a task's model predictions, of every run or of one ``run_id``.

| Field | Type | Required | Description |
|---|---|---|---|
| `type` | string | no |  |
| `task` | string | yes |  |
| `stat` | `max_confidence` | `mean_confidence` | `min_confidence` | `count` | no |  |
| `run_id` | string | no |  |

### `PredictionRunOut`

One write of predictions: the model, its parameters, who ran it and what it produced.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `task` | string | no | Key of the task the run filled, when it filled one. |
| `kind` | `preannotate` | `detect` | `track` | `agent` | `import` | `manual` | yes |  |
| `model` | string | yes |  |
| `version` | string | no | Version of the model runtime that ran it, when the package is installed. |
| `parameters` | object | no |  |
| `origin` | string | no |  |
| `created_by` | integer | no |  |
| `created_by_name` | string | no |  |
| `created_at` | string | yes |  |
| `image_count` | integer | no | Items the run wrote suggestions on. |
| `prediction_count` | integer | no | Suggestions the run wrote. |
| `by_class` | object | no | Suggestions per class. |

### `PredictionsPut`

| Field | Type | Required | Description |
|---|---|---|---|
| `predictions` | AnnotationIn[] | no |  |
| `replace` | boolean | no | Drop this image's earlier suggestions first. |
| `origin` | string | no | Provenance to record; defaults to the caller. |
| `run_id` | string | no | Attach these suggestions to an existing run; omitted, a new run is recorded for this write. |

### `Preferences`

How the annotation canvas looks and behaves for one person, on every project.

The project's annotation layout decides each class's colour, line width,
fill and render mode. These preferences are applied on top of it: opacity
fades a whole shape, thickness multiplies the project's line width, and
the outline style tells suggestions apart. At the defaults you see the
project's layout unchanged.

| Field | Type | Required | Description |
|---|---|---|---|
| `annotation_opacity` | number | no | Opacity of annotations. |
| `annotation_thickness` | number | no | Multiplies the project's line width for annotations. |
| `prediction_opacity` | number | no | Opacity of suggestions. |
| `prediction_thickness` | number | no | Multiplies the project's line width for suggestions. |
| `prediction_outline` | `dashed` | `dotted` | `solid` | no | How a suggestion's outline is drawn. |
| `show_labels` | boolean | no | Write the class beside every shape, not only on hover. |
| `show_confidence` | boolean | no | Add a suggestion's confidence to its class name. |
| `label_font_size` | integer | no | Label text size, in pixels. |
| `handle_size` | integer | no | Radius of vertex and resize handles, in pixels. |
| `crosshair` | boolean | no | Guide lines across the image at the pointer. |
| `dim_unselected` | boolean | no | Fade every shape but the selected one. |
| `initial_zoom` | `fit` | `actual` | no | Open each image fitted to the view, or at 100%. |
| `autosave` | boolean | no | Save your edits as a draft a second after the last one, and when you leave the image or the video. What is approved waits for a save of your own. |
| `confirm_delete` | boolean | no | Ask before the Delete key removes a shape. |
| `theme` | `light` | `dark` | `system` | no | The look of every page; `system` follows the computer's own. |
| `browser_layout` | `grid` | `list` | no | How the image browser opens. |
| `thumbnail_size` | `small` | `medium` | `large` | no | Thumbnail size in the image browser's grid. |
| `workspace` | string | no | The workspace (its slug) the dashboard shows and new projects go to; none for all of them. |
| `offer_tour` | boolean | no | A new account is offered a guided tour, once; the app sets this to false when it has been. |
| `tours_seen` | string[] | no | The guided tours you have started, by name. |
| `shortcuts` | object | no | Your own keys for the editors' actions, by action id: the ones you changed, replacing that set. GET /me/shortcuts lists every action, its keys and its default. |

### `ProjectAnalytics`

A project's work in a period: per person and per day.

| Field | Type | Required | Description |
|---|---|---|---|
| `project` | string | yes |  |
| `from_date` | string | yes | YYYY-MM-DD, inclusive. |
| `to_date` | string | yes | YYYY-MM-DD, inclusive. |
| `tz` | string | no | The time zone the days are in. |
| `totals` | AnalyticsTotals | yes |  |
| `people` | PersonAnalytics[] | yes |  |
| `by_day` | DayAnalytics[] | yes |  |

### `ProjectColumnOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `key` | string | yes |  |
| `name` | string | yes |  |
| `source` | object | yes |  |
| `format` | `text` | `number` | `percent` | `ratio` | `date` | `datetime` | `choice` | `boolean` | `badge` | yes |  |
| `position` | integer | yes |  |
| `sortable` | boolean | yes |  |
| `filterable` | boolean | yes |  |
| `show_in_grid` | boolean | yes |  |
| `show_in_editor` | boolean | yes |  |

### `ProjectCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no | Auto-generated when omitted. |
| `description` | string | no |  |
| `setup_type` | SetupType | no | A preset -- a project with one task of its type -- or 'Multi-task' with ``tasks``. Derived from ``template`` when omitted. |
| `classes` | string[] | no | A preset's classes; at least one, except on an OCR project where they are optional entity types. |
| `attributes` | object | no | A preset's attributes by class, which are there before ``upload_id`` is imported. |
| `tasks` | TaskCreate[] | no | A Multi-task project's tasks, at least one; each with its own classes. |
| `template` | string | no | Create the project from a template key (GET /templates): its tasks, fields and columns. |
| `upload_id` | string | no | Chunked-upload batch to import. |
| `target_fps` | number | no |  |
| `up_axis` | `auto` | `+z` | `+y` | `-y` | no | 3D scenes: the file's up axis, which the view is levelled on. 'auto' reads it off the scan's floor, or without one follows the format: +z for PLY, PCD, LAS/LAZ and STL, +y for OBJ and glTF; '-y' is a camera frame. |
| `org` | string | no | Slug of the workspace it belongs to. Defaults to your personal workspace. |
| `ocr_language` | string | no | An OCR project's default language, as a BCP-47 code (e.g. 'en', 'fr'); 'en' when omitted. |

### `ProjectDetail`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `setup_type` | SetupType | yes |  |
| `created_at` | string | yes |  |
| `image_count` | integer | yes |  |
| `annotated_count` | integer | yes |  |
| `org` | string | yes |  |
| `role` | string | yes |  |
| `visibility` | `organisation` | `private` | no |  |
| `archived` | boolean | no |  |
| `description` | string | yes |  |
| `classes` | string[] | yes | The first task's classes: all of a preset's. |
| `tasks` | TaskOut[] | no |  |
| `annotation_style` | AnnotationStyleConfig | no |  |
| `rejected` | RejectedFile[] | no | On creation: uploaded files that were not imported, and why. |

### `ProjectOwner`

| Field | Type | Required | Description |
|---|---|---|---|
| `org` | string | yes |  |
| `org_name` | string | yes |  |

### `ProjectSchemaDocument`

A project's schema document: ``tasks``, ``fields`` (item fields) and ``columns``.

| Field | Type | Required | Description |
|---|---|---|---|
| `version` | integer | no |  |
| `media` | `image` | `video` | `scene` | no | Read-only: the project's media. |
| `setup_type` | string | no | Read-only: the preset the project started as. |
| `tasks` | TaskDoc[] | no |  |
| `fields` | AttributeDef[] | no |  |
| `columns` | ColumnDoc[] | no |  |
| `field_weights` | object | no | Agreement weight per item field key; 1.0 when omitted. |

### `ProjectSettings`

Everything the project settings page shows.

| Field | Type | Required | Description |
|---|---|---|---|
| `project` | string | yes | The folder: the name in every URL. It never changes. |
| `name` | string | yes | The display name. |
| `description` | string | yes |  |
| `labeling_guide` | string | yes |  |
| `setup_type` | SetupType | yes |  |
| `media` | `image` | `video` | `scene` | yes | What it annotates: images, videos or 3D scenes. |
| `classes` | string[] | yes | The first task's classes; GET /projects/{name}/tasks has each task's. |
| `class_lock` | ClassLockOut | no | Set when you may not change the classes there are now. |
| `class_add_lock` | ClassLockOut | no | Set when you may not add classes now: whoever may annotate may. |
| `annotation_style` | AnnotationStyleConfig | no |  |
| `preannotation` | PreannotationDefaults | yes |  |
| `annotators` | AnnotatorSettings | yes |  |
| `workflow` | WorkflowSettings | yes |  |
| `org` | string | yes |  |
| `org_name` | string | yes |  |
| `personal` | boolean | yes | Owned by a personal workspace, so visible to one person whatever its visibility. |
| `role` | string | yes |  |
| `visibility` | `organisation` | `private` | yes |  |
| `archived` | boolean | yes |  |

### `ProjectSettingsUpdate`

Any subset of the editable settings, and of the fields in each; what is left out stays as it is.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no |  |
| `description` | string | no |  |
| `labeling_guide` | string | no |  |
| `annotation_style` | AnnotationStyleConfig | no |  |
| `preannotation` | PreannotationDefaults | no |  |
| `annotators` | AnnotatorSettings | no |  |
| `workflow` | WorkflowSettings | no |  |

### `ProjectStatisticsOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `total_images` | integer | yes |  |
| `annotated_images` | integer | yes |  |
| `non_annotated_images` | integer | yes |  |
| `reviewed_images` | integer | yes |  |
| `class_distribution` | object | yes |  |
| `annotations_per_image` | integer[] | yes |  |

### `ProjectSummary`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `setup_type` | SetupType | yes |  |
| `created_at` | string | yes |  |
| `image_count` | integer | yes |  |
| `annotated_count` | integer | yes |  |
| `org` | string | yes |  |
| `role` | string | yes |  |
| `visibility` | `organisation` | `private` | no |  |
| `archived` | boolean | no |  |

### `ProjectTransfer`

Exactly one of the two: a workspace you own, or a person (their personal workspace).

| Field | Type | Required | Description |
|---|---|---|---|
| `org` | string | no | Slug of a workspace you are an owner of. |
| `user` | string | no | Username or email of the new owner. |

### `ProviderIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `base_url` | string | yes |  |
| `model` | string | yes |  |
| `api_key` | string | no |  |
| `vision` | boolean | no |  |

### `ProviderPatch`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no |  |
| `base_url` | string | no |  |
| `model` | string | no |  |
| `api_key` | string | no |  |
| `vision` | boolean | no |  |

### `QueueOut`

Your queue in a project.

| Field | Type | Required | Description |
|---|---|---|---|
| `kind` | `annotate` | `review` | yes |  |
| `remaining` | integer | yes | Images the queue would hand you, the one you have open included. To annotate: those assigned to you, begun by you or sent back to you while any is assigned; else also those assigned to nobody. |
| `assigned` | integer | yes | Of those, assigned to you by name. |
| `submitted` | integer | yes | Images you submitted in this project. |
| `task_limit` | integer | yes |  |
| `limit_reached` | boolean | yes |  |

### `ReadingOrderRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotation_ids` | integer[] | yes | Annotation ids in reading order: the first is read first. |
| `task` | string | no |  |

### `ReadingOrderResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `order` | integer[] | yes | Annotation ids in their new reading order. |
| `updated` | integer | yes |  |

### `RecoveryCodes`

Shown once; each code signs in once in place of an app code.

| Field | Type | Required | Description |
|---|---|---|---|
| `codes` | string[] | yes |  |

### `RefOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `kind` | `branch` | `tag` | yes |  |
| `commit` | string | yes |  |
| `protected` | boolean | no |  |
| `created_by` | integer | no |  |
| `created_at` | string | no |  |

### `RejectedFile`

A file the server refused, and why, in words an annotator can act on.

| Field | Type | Required | Description |
|---|---|---|---|
| `filename` | string | yes |  |
| `reason` | string | yes |  |
| `taken` | boolean | no | The project already has a file with this name and keeps it. Nothing compares the two: they can differ. |

### `RelabelRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | string[] | no | Only on these files. |
| `annotation_ids` | integer[] | no | Only these ids. |
| `classes` | string[] | no | Only these classes. |
| `origin` | string | no | Only this origin; '*' is a wildcard. |
| `run_id` | string | no | Only suggestions of this run. |
| `kind` | `predictions` | `annotations` | `all` | no | predictions (suggestions nobody accepted yet), annotations (accepted) or all. |
| `dry_run` | boolean | no | Report what would change and change nothing. |
| `to` | string | yes | The class to give them; must exist in the project. |

### `ResponseValidation`

| Field | Type | Required | Description |
|---|---|---|---|
| `valid` | boolean | yes |  |
| `schema_version` | integer | yes |  |
| `issues` | ValidationIssue[] | no |  |

### `ReviewDecision`

| Field | Type | Required | Description |
|---|---|---|---|
| `decision` | `accept` | `reject` | yes |  |
| `comment` | string | no | Required to reject: filed as an issue on the image. |
| `category` | `wrong_class` | `missing_object` | `extra_object` | `inaccurate_shape` | `other` | no | The rejection's issue category. |
| `assignee` | string | no | Rejecting: give the rework to this username instead of the project's rule. |

### `SampleProject`

The project to practise on.

| Field | Type | Required | Description |
|---|---|---|---|
| `project` | string | yes | Its folder: the name every other request takes. |
| `created` | boolean | yes | False when you already had one there, which is then left as it is. |

### `SampleProjectCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `org` | string | no | Slug of the workspace it goes to; the one you are working in, or your personal one, when omitted. |

### `SaveResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `saved` | integer | yes | Annotations written. |
| `etag` | string | no |  |

### `Saved`

Acknowledgement for a write with nothing else to report.

| Field | Type | Required | Description |
|---|---|---|---|
| `saved` | boolean | no |  |

### `SavedAnnotation`

One change of an image: of its final annotation, or of a person's own set.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `action` | `started` | `draft` | `submitted` | `approved` | `returned` | `accepted` | `edited` | `imported` | `merged` | `restored` | yes | started: a set was begun. draft: saved to go on later. submitted: done, waiting or counted. approved: the image is annotated. returned: a reviewer sent it back. accepted: suggestions became annotations. edited: objects were changed or deleted one by one, or many at once. imported: they came with a file. merged: a branch was merged. restored: an assistant's changes were undone. |
| `set_id` | integer | yes | The annotation set saved; null for the final annotation. |
| `owner` | string | yes | Whose set it is; null for the final annotation. |
| `user` | string | yes | Who saved it; null when the account is gone. |
| `initials` | string | yes |  |
| `agent` | boolean | yes | An assistant or a service saved it for them. |
| `mine` | boolean | yes |  |
| `hidden` | boolean | yes | Blind mode keeps that set from the caller. |
| `objects` | integer | yes |  |
| `saved_at` | string | yes |  |

### `SceneConvert`

Convert a scene again, taking another axis as up.

| Field | Type | Required | Description |
|---|---|---|---|
| `up_axis` | `auto` | `+z` | `+y` | `-y` | no |  |

### `SceneOut`

One 3D scene: whether it can be shown yet, and what it holds.

| Field | Type | Required | Description |
|---|---|---|---|
| `scene` | string | yes | The scene's filename. |
| `ready` | boolean | yes | Converted, so data_url serves it. |
| `error` | string | no | Why it could not be converted. |
| `job` | JobStatus | no | The conversion under way, if any. |
| `points` | integer | no |  |
| `preview_points` | integer | no | Points in the level the viewer draws first. |
| `faces` | integer | no | Triangles, for a mesh; 0 for a point cloud. |
| `colour` | boolean | no |  |
| `intensity` | boolean | no |  |
| `bounds_min` | number[] | no | [x, y, z] in the file's frame. |
| `bounds_max` | number[] | no |  |
| `up_axis` | string | no | The file axis the view takes as up, or 'levelled' when read off a tilted scan. |
| `origin` | number[] | no | What the streamed points are offsets from, in the file's frame. |
| `rotation` | number[] | no | 3x3, row-major, levelling the view: levelled = rotation @ (file - origin), with up along the levelled frame's -y. Points and boxes stay in the file's frame. |
| `data_url` | string | no |  |
| `bytes` | integer | no | Size of what data_url serves. |

### `ScenePoint`

A point in a scene, in its file's frame, as the viewer's click gives it.

| Field | Type | Required | Description |
|---|---|---|---|
| `point` | object[] | yes |  |

### `SceneUpIn`

Level a converted scene's view on another up.

| Field | Type | Required | Description |
|---|---|---|---|
| `up` | `auto` | `+z` | `+y` | `-y` | `flip` | yes | A file axis, 'auto' to read it off the scan again, or 'flip' to turn the view over. |

### `SchemaApplyResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `applied` | boolean | yes |  |
| `dry_run` | boolean | yes |  |
| `requires_confirmation` | boolean | yes |  |
| `schema_version` | integer | yes |  |
| `document` | ProjectSchemaDocument | yes |  |
| `impact` | SchemaImpact[] | no |  |
| `recompute_job_id` | string | no |  |

### `SchemaImpact`

One destructive part of a schema change, and how much data it touches.

| Field | Type | Required | Description |
|---|---|---|---|
| `kind` | `field_removed` | `field_retyped` | `option_removed` | `task_removed` | `task_retyped` | `class_removed` | `attribute_removed` | `attribute_retyped` | `attribute_option_removed` | yes |  |
| `name` | string | yes |  |
| `task` | string | no |  |
| `field` | string | no |  |
| `option` | string | no |  |
| `affected` | integer | yes | Responses/labels/annotations that carry the removed or retyped schema. |
| `message` | string | yes |  |

### `SchemaUpdate`

| Field | Type | Required | Description |
|---|---|---|---|
| `document` | ProjectSchemaDocument | yes |  |
| `dry_run` | boolean | no | Return the impact preview without changing anything. |
| `confirm` | boolean | no | Apply a destructive change; without it the API answers 409. |
| `strategy` | `archive` | `map` | no | archive: keep old values/tasks; map: drop or reconcile data that no longer fits. |
| `note` | string | no | Version note. |

### `SchemaVersionOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `version` | integer | yes |  |
| `created_at` | string | no |  |
| `created_by` | integer | no |  |
| `note` | string | no |  |
| `current` | boolean | no |  |
| `tasks` | integer | no |  |
| `fields` | integer | no |  |
| `columns` | integer | no |  |

### `SegmentClient`

Which open editor is asking; the click model stays loaded while any is.

| Field | Type | Required | Description |
|---|---|---|---|
| `client` | string | no | A random id the editor makes once per tab. Omit from a script or an agent: the model then stays loaded for a short while after each call. |

### `SegmentOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `polygon` | object[][] | yes |  |
| `x` | number | yes |  |
| `y` | number | yes |  |
| `width` | number | yes |  |
| `height` | number | yes |  |
| `score` | number | yes |  |
| `backend` | string | yes | The segmentation model that answered. |
| `box3d` | Box3DIn | no |  |
| `mask` | MaskIn | no |  |

### `SegmentRequest`

One click (or several, or a box) on an image, to segment the object there.

| Field | Type | Required | Description |
|---|---|---|---|
| `client` | string | no | A random id the editor makes once per tab. Omit from a script or an agent: the model then stays loaded for a short while after each call. |
| `points` | object[][] | no | Clicks in image pixels. |
| `labels` | integer[] | no | One per point: 1 keeps what is under it, 0 excludes it. |
| `box` | object[] | no | An optional box prompt, x1 y1 x2 y2 in image pixels. |
| `whole_object` | boolean | no | Prefer the whole object over SAM's best-scored part -- a person rather than their jacket. 3D projects always do. |
| `box3d` | boolean | no | Also fit a 3D box to the mask, from the image's depth map. |
| `model` | string | no | Depth model for box3d; the cached one by default. |
| `mask` | boolean | no | Also return the mask itself, as COCO's RLE. |

### `SessionIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `project` | string | no |  |
| `title` | string | no |  |
| `channel` | `chat` | `mcp` | `schedule` | no |  |
| `provider_id` | integer | no |  |
| `ref` | string | no |  |

### `SessionOut`

A browser signed in to this account.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `method` | string | yes | password, passkey or sso. |
| `ip` | string | yes |  |
| `user_agent` | string | yes |  |
| `created_at` | string | yes |  |
| `last_seen_at` | string | yes |  |
| `expires_at` | string | yes |  |
| `current` | boolean | yes | This browser. |

### `SetAnnotator`

Who annotated an image on their own, as the browser's Annotators column shows them.

| Field | Type | Required | Description |
|---|---|---|---|
| `user_id` | integer | yes |  |
| `initials` | string | yes |  |
| `status` | `draft` | `submitted` | yes |  |

### `SetupType`

What a project asks its annotators to produce.

_No fields._

### `ShortcutAction`

One action of the editors, and the keys that run it for you.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `label` | string | yes |  |
| `group` | string | yes |  |
| `editors` | `image` | `video`[] | yes |  |
| `types` | string[] | yes | The annotation types whose tasks have it; empty for all. |
| `not_types` | string[] | yes | The annotation types that do not. |
| `keys` | string[] | yes | What runs it for you, e.g. ['ctrl+shift+z']; empty for no key. |
| `default_keys` | string[] | yes |  |
| `edits` | boolean | yes | It changes annotations, so it is off on a read-only image. |
| `needs` | string | yes | What has to be there first, when it cannot run. |
| `help` | string | yes | Actions with the same text share a row of the shortcuts card. |
| `gesture` | string | yes | A mouse gesture or a family of keys, which cannot be changed. |

### `ShortcutWarning`

One of your keys that a class of a project also has: there, the class wins.

| Field | Type | Required | Description |
|---|---|---|---|
| `action` | string | yes |  |
| `key` | string | yes |  |
| `project` | string | yes |  |
| `class_name` | string | yes |  |
| `message` | string | yes |  |

### `Shortcuts`

| Field | Type | Required | Description |
|---|---|---|---|
| `groups` | string[] | yes | The order the groups are shown in. |
| `actions` | ShortcutAction[] | yes |  |
| `custom` | object | yes | Only the actions you gave other keys. |
| `warnings` | ShortcutWarning[] | no |  |

### `ShortcutsPatch`

| Field | Type | Required | Description |
|---|---|---|---|
| `shortcuts` | object | yes | The actions to change, by id: their keys, [] for none, or null for the default. |

### `ShortcutsReplace`

| Field | Type | Required | Description |
|---|---|---|---|
| `shortcuts` | object | yes | Every key of your own, by action id; an action left out has its default. {} resets them all. |

### `ShowIf`

Show a field only when another field has one of the values given (one level).

| Field | Type | Required | Description |
|---|---|---|---|
| `field` | string | yes |  |
| `equals` | JsonValue | no | Show when the field equals this value. |
| `in` | JsonValue[] | no | Show when the field is one of these values. |

### `SignupIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `mode` | `open` | `invite` | `closed` | yes |  |
| `require_two_factor` | boolean | no | Whether two-step sign-in is required; left out, that stays as it is. |

### `SignupSettings`

| Field | Type | Required | Description |
|---|---|---|---|
| `mode` | `open` | `invite` | `closed` | yes | open: anyone may sign up; invite: only with an invitation; closed: nobody. |
| `require_two_factor` | boolean | yes | Everyone must set up two-step sign-in before using the app, from a browser, an API key or a token; service accounts are exempt. |

### `SimilarImage`

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `image_id` | integer | yes |  |
| `score` | number | yes |  |
| `project` | string | no |  |

### `SimilarityQuery`

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | no | Find images like this file. |
| `text` | string | no | Find images matching this description. |
| `k` | integer | no |  |

### `SizeBuckets`

Annotations by area, with COCO's thresholds: small < 32², medium < 96² pixels, large above.

| Field | Type | Required | Description |
|---|---|---|---|
| `small` | integer | no |  |
| `medium` | integer | no |  |
| `large` | integer | no |  |

### `Skeleton`

A named set of joints, the edges between them and optional flip pairs.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no |  |
| `points` | SkeletonPoint[] | yes |  |
| `edges` | object[][] | no |  |
| `colors` | string[] | no | Optional colour per point (#rrggbb), in template order. |
| `flip` | object[][] | no | Left/right point pairs; mirroring swaps these two. |

### `SkeletonPoint`

One joint of a skeleton, in template order.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `color` | string | no | Optional point colour as #rrggbb. |

### `SkipRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `reason` | string | no | Why: posted as a comment on the image. |
| `kind` | `annotate` | `review` | no | The queue to skip it in. |

### `Storage`

| Field | Type | Required | Description |
|---|---|---|---|
| `total_bytes` | integer | yes | Everything under the cache folder. |
| `free_bytes` | integer | yes |  |
| `projects_bytes` | integer | yes |  |
| `weights_bytes` | integer | yes |  |
| `database_bytes` | integer | yes | The SQLite file; None on PostgreSQL. |
| `by_org` | StorageItem[] | yes |  |
| `by_project` | StorageItem[] | yes |  |

### `StorageItem`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `org` | string | no |  |
| `bytes` | integer | yes |  |

### `SuggestedName`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |

### `TagIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `ref` | string | no | Branch, tag or commit to tag (default: main's head). |
| `protected` | boolean | no |  |

### `TaskAgreement`

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | yes |  |
| `metric` | string | no |  |
| `weight` | number | no |  |
| `agreement` | number | no |  |

### `TaskCreate`

A task to add to a project: what it is called, which annotation type, and its classes.

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes | Lower-case letters, digits, - and _. |
| `type` | string | yes | An annotation type's key, from GET /annotation-types. |
| `name` | string | no | Shown in the editor; the type's label when omitted. |
| `classes` | string[] | no |  |
| `config` | object | no | The type's per-task options; see its config_schema. |

### `TaskDoc`

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes |  |
| `name` | string | no |  |
| `type` | string | yes |  |
| `config` | object | no |  |
| `classes` | ClassDoc[] | no |  |
| `archived` | boolean | no |  |
| `position` | integer | no |  |
| `agreement_weight` | number | no |  |

### `TaskEvaluation`

One task's evaluation against the Final set.

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | yes |  |
| `type` | string | yes |  |
| `metric` | string | yes | iou, oks, ocr, classification, temporal_iou or time. |
| `ground_truth` | integer | no |  |
| `predictions` | integer | no |  |
| `matched` | integer | no |  |
| `precision` | number | no |  |
| `recall` | number | no |  |
| `f1` | number | no |  |
| `map50` | number | no |  |
| `map50_95` | number | no |  |
| `accuracy` | number | no | Classification: share of items whose labels match the Final set exactly. |
| `iou_threshold` | number | no |  |
| `confidence_threshold` | number | no |  |
| `classes` | ClassMetrics[] | no |  |
| `confusion` | ConfusionMatrix | yes |  |
| `items` | ItemErrorCounts[] | no |  |
| `unannotated` | integer | no | Images with suggestions of the run left out: no one has annotated or approved them. |
| `without_predictions` | integer | no | How many of the measured images, or videos, have no suggestion of the run at all. Whether it went over them is not known: their objects count as missed. null in an evaluation from before this was counted. |
| `ocr` | OcrMetrics | no |  |

### `TaskHolder`

Someone on an image: assigned to it, or with it open.

| Field | Type | Required | Description |
|---|---|---|---|
| `user_id` | integer | yes |  |
| `name` | string | yes |  |
| `initials` | string | yes |  |
| `kind` | `annotate` | `review` | no | An assignment's task: annotate or review. |
| `since` | string | no | A claim's last heartbeat. |

### `TaskOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `key` | string | yes |  |
| `name` | string | yes |  |
| `type` | string | yes |  |
| `type_version` | integer | yes |  |
| `config` | object | yes |  |
| `position` | integer | yes |  |
| `archived` | boolean | yes |  |
| `classes` | string[] | yes |  |
| `class_schemas` | object | no | Each class's attributes and skeleton, keyed by class name. |

### `TaskUpdate`

What to change on a task; anything omitted is kept.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no |  |
| `config` | object | no |  |
| `position` | integer | no | Its place among the tasks, from 0. |
| `archived` | boolean | no | Hide it and its work from the editor and exports. |

### `TemplateCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `description` | string | no |  |
| `key` | string | no |  |
| `project` | string | no | Copy this project's schema into the template. |
| `document` | ProjectSchemaDocument | no |  |

### `TemplateOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes |  |
| `name` | string | yes |  |
| `description` | string | no |  |
| `media` | `image` | `video` | `scene` | yes |  |
| `builtin` | boolean | no |  |
| `document` | ProjectSchemaDocument | yes |  |
| `created_at` | string | no |  |

### `TextMatch`

One text region matched by a search.

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `image_id` | integer | yes |  |
| `annotation_id` | integer | yes |  |
| `text` | string | yes |  |
| `label` | string | yes |  |
| `reading_order` | integer | no |  |
| `confidence` | number | no |  |
| `origin` | string | no |  |
| `task_id` | integer | no |  |
| `is_prediction` | boolean | no |  |

### `TextMeta`

What a text region says about its text, beyond the transcription itself.

| Field | Type | Required | Description |
|---|---|---|---|
| `language` | string | no | The text's language, as a BCP-47 code. |
| `script` | `printed` | `handwritten` | no | Printed or handwritten text. |
| `legibility` | `legible` | `partly` | `illegible` | no | legible, partly legible, or illegible (which exports as ###). |
| `granularity` | `word` | `line` | `block` | no | A word, a line or a block of text. |
| `confidence` | number | no | The OCR model's confidence in the transcription; kept once a person accepts the region. |

### `TextSearch`

Full-text search across a project's transcriptions.

| Field | Type | Required | Description |
|---|---|---|---|
| `q` | string | yes |  |
| `total` | integer | yes |  |
| `matches` | TextMatch[] | yes |  |

### `TimeRecorded`

| Field | Type | Required | Description |
|---|---|---|---|
| `image` | string | yes |  |
| `recorded` | number | yes | Seconds stored for this visit. |
| `total` | number | yes | Seconds you have reported on this image so far. |

### `TimeReport`

Active seconds spent on one image visit; idle gaps are removed by the editor.

| Field | Type | Required | Description |
|---|---|---|---|
| `seconds` | number | yes |  |

### `TimelineItemIn`

One timeline event or segment sent in a video item's response.

| Field | Type | Required | Description |
|---|---|---|---|
| `task` | string | no | Key of the event/segment task; the project's first matching one when omitted. |
| `label` | string | yes | A class of the task. |
| `frame` | integer | yes |  |
| `end_frame` | integer | no |  |
| `values` | object | no |  |
| `confidence` | number | no |  |
| `origin` | string | no |  |
| `run_id` | string | no | The model run that found it; one that is stored already keeps its own without it. |

### `TimelineItemOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `task` | string | yes |  |
| `kind` | `event` | `segment` | yes |  |
| `label` | string | yes |  |
| `frame` | integer | yes |  |
| `end_frame` | integer | no |  |
| `seconds` | number | yes | Start time in seconds (frame / fps). |
| `end_seconds` | number | no |  |
| `values` | object | no |  |
| `schema_version` | integer | yes |  |
| `origin` | string | no |  |
| `confidence` | number | no |  |
| `run_id` | string | no |  |

### `TokenCreated`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `kind` | string | yes |  |
| `name` | string | yes |  |
| `scopes` | string[] | yes |  |
| `projects` | string[] | yes |  |
| `client_id` | string | yes |  |
| `expires_at` | string | yes |  |
| `created_at` | string | yes |  |
| `last_used_at` | string | yes |  |
| `revoked` | boolean | yes |  |
| `token` | string | yes | The secret. Shown only in this response. |

### `TokenIn`

A fine-grained personal access token, as GitHub and Hugging Face issue them.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | yes |  |
| `expires_in_days` | integer | no | Days until it stops working; null for never (not recommended). |
| `scopes` | `read` | `write` | `review` | `admin`[] | no | read: see projects. write: change annotations and media. review: accept and reject. admin: manage projects and members. |
| `projects` | string[] | no | Only these projects; null for all of them. |

### `TokenOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `kind` | string | yes |  |
| `name` | string | yes |  |
| `scopes` | string[] | yes |  |
| `projects` | string[] | yes |  |
| `client_id` | string | yes |  |
| `expires_at` | string | yes |  |
| `created_at` | string | yes |  |
| `last_used_at` | string | yes |  |
| `revoked` | boolean | yes |  |

### `ToolCall`

| Field | Type | Required | Description |
|---|---|---|---|
| `arguments` | object | no |  |

### `TrackAttributeOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `track_id` | integer | yes |  |
| `key` | string | yes |  |
| `value` | JsonValue | no |  |
| `scope` | `track` | `frame` | yes |  |
| `from_frame` | integer | no |  |
| `until` | `next` | `end` | `frame` | no |  |
| `frames` | integer[] | no |  |
| `updated` | integer | no |  |

### `TrackAttributeSet`

Set one attribute on a track: the whole track, this frame, until the next change, or to the end.

| Field | Type | Required | Description |
|---|---|---|---|
| `key` | string | yes |  |
| `value` | JsonValue | no |  |
| `from_frame` | integer | no |  |
| `until` | `next` | `end` | `frame` | no |  |

### `TrackChanged`

What a change of a whole track left.

| Field | Type | Required | Description |
|---|---|---|---|
| `track` | TrackOut | no | The new track of a split, the one merged into; none after a deletion. |
| `etags` | object | yes | Each frame that changed, with the ``etag`` it has now. |

### `TrackCreate`

A new persistent track on a video.

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes | The class. One that no class can have, as it is longer than 255 characters or only dots, is refused (422) unless the project or the image has it already. |
| `attributes` | object | no | Per-track attribute values (scope: track). |

### `TrackMerge`

| Field | Type | Required | Description |
|---|---|---|---|
| `etags` | object | no | The ``etag`` of each frame that the track is on, by frame number, as you read them. Where somebody saved one since, or put the track on another, nothing is changed: 409 ``frames_changed``, with the ``frames``. Without it the change is of what is there. |
| `into` | integer | yes | The track that gets the objects, of the same video and class. |

### `TrackOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `video_id` | integer | yes |  |
| `label` | string | yes |  |
| `attributes` | object | no |  |
| `created_by` | integer | no |  |
| `created_at` | string | no |  |

### `TrackPutBack`

A track as it is to be, beside the frames it is on.

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes | The class. One that no class can have, as it is longer than 255 characters or only dots, is refused (422) unless the project or the image has it already. |
| `attributes` | object | no |  |
| `id` | integer | yes |  |
| `was` | TrackValues | no | The track as you read it: 409 where it is otherwise by now. Without it, the track is gone: a new one is made, for the objects sent with this ``id``. |

### `TrackRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `method` | `cv2` | `interpolate` | `sam2` | `flow` | `pose` | no |  |
| `kind` | `shape` | `keypoints` | no | keypoints: track skeleton joints instead of boxes. |
| `tracker_type` | `csrt` | `kcf` | `mil` | `boosting` | `medianflow` | `tld` | `mosse` | no | For method 'cv2'. Without it the best the server has: csrt, if it is there. |
| `start_frame` | integer | yes |  |
| `end_frame` | integer | yes |  |
| `annotations` | AnnotationIn[] | yes |  |
| `use_keyframes` | boolean | no |  |
| `output_type` | `bbox` | `mask` | no |  |
| `sam_model` | string | no | A SAM 2 / 2.1 checkpoint VisioFirm knows. |
| `pose_model` | string | no | A YOLO-pose weight for method 'pose' (needs [ultralytics]). |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `bbox_padding_px` | integer | no |  |

### `TrackSplit`

| Field | Type | Required | Description |
|---|---|---|---|
| `etags` | object | no | The ``etag`` of each frame that the track is on, by frame number, as you read them. Where somebody saved one since, or put the track on another, nothing is changed: 409 ``frames_changed``, with the ``frames``. Without it the change is of what is there. |
| `at_frame` | integer | yes | The first frame of the new track. |

### `TrackUpdate`

What to change on a track; anything omitted is kept.

| Field | Type | Required | Description |
|---|---|---|---|
| `etags` | object | no | The ``etag`` of each frame that the track is on, by frame number, as you read them. Where somebody saved one since, or put the track on another, nothing is changed: 409 ``frames_changed``, with the ``frames``. Without it the change is of what is there. |
| `label` | string | no | The class. One that no class can have, as it is longer than 255 characters or only dots, is refused (422) unless the project or the image has it already. |
| `attributes` | object | no |  |

### `TrackValues`

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes | The class. One that no class can have, as it is longer than 255 characters or only dots, is refused (422) unless the project or the image has it already. |
| `attributes` | object | no |  |

### `TrackingOptions`

What this host can track with, so a client offers only what will run.

| Field | Type | Required | Description |
|---|---|---|---|
| `methods` | `cv2` | `interpolate` | `sam2` | `flow` | `pose`[] | yes |  |
| `opencv_trackers` | string[] | yes | OpenCV trackers in the installed cv2 build, best first. |
| `opencv_missing` | string[] | no | OpenCV trackers this server lacks, as another package replaced VisioFirm's OpenCV. |
| `opencv_hint` | string | no | The command that brings the missing ones back. |
| `sam_models` | string[] | yes | SAM 2.1 checkpoints for method 'sam2'. |
| `cuda_available` | boolean | yes |  |
| `gpu` | `cuda` | `mps` | no | The GPU this host has: NVIDIA's (cuda), Apple's (mps) or none. |

### `TwoFactorCode`

| Field | Type | Required | Description |
|---|---|---|---|
| `code` | string | yes |  |

### `TwoFactorEnrolment`

Scan ``qr_svg`` (or type ``secret``) into an authenticator app, then confirm with its code.

| Field | Type | Required | Description |
|---|---|---|---|
| `secret` | string | yes |  |
| `uri` | string | yes |  |
| `qr_svg` | string | yes |  |

### `TwoFactorStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `enabled` | boolean | yes |  |
| `recovery_codes_left` | integer | yes |  |

### `UncertainImageOut`

One image in the uncertainty ordering.

| Field | Type | Required | Description |
|---|---|---|---|
| `image_id` | integer | yes |  |
| `filename` | string | yes |  |
| `predictions` | integer | no |  |
| `max_confidence` | number | no |  |
| `margin` | number | no |  |
| `above_threshold` | boolean | no |  |

### `UncertaintyOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `order` | `least_confident` | `margin` | `no_predictions_above` | yes |  |
| `threshold` | number | yes |  |
| `run_id` | string | no |  |
| `items` | UncertainImageOut[] | no |  |

### `UndoRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `dry_run` | boolean | no |  |
| `force` | boolean | no | Also restore images a person edited after the agent. |

### `UndoResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `dry_run` | boolean | yes |  |
| `restored` | integer[] | yes |  |
| `skipped_human_edited` | integer[] | yes |  |
| `objects_without_track` | integer | no | Objects of a video brought back without their track, which is of another class by now. Not counted in a dry run. |
| `tracks_without_values` | integer[] | no | Tracks that were gone and are there again, but without the values they had. Not listed in a dry run. |

### `UploadCreated`

| Field | Type | Required | Description |
|---|---|---|---|
| `upload_id` | string | yes |  |

### `UploadResult`

| Field | Type | Required | Description |
|---|---|---|---|
| `added` | integer | yes |  |
| `received` | integer | yes |  |
| `rejected` | string[] | no |  |
| `reasons` | RejectedFile[] | no | The files in ``rejected``, each with why it was refused. |
| `advice` | string | no | What to do if the file of a taken name was lost; null when no name was taken. |

### `UploadStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `upload_id` | string | yes |  |
| `files` | object | yes | Assembled filename to byte size. |
| `pending_chunks` | object | no | file_id to chunks received. |
| `pending_names` | object | no | file_id to filename, for the files whose sender gave it. |

### `Usage`

| Field | Type | Required | Description |
|---|---|---|---|
| `days` | integer | yes |  |
| `tz` | string | no | The time zone the days are in. |
| `series` | UsageDay[] | yes |  |
| `by_org` | OrgUsage[] | yes |  |
| `note` | string | yes | What the numbers count. A frame counts on the day it was last reviewed; a prediction a person kept by saving the frame counts as that person's frame. |

### `UsageDay`

| Field | Type | Required | Description |
|---|---|---|---|
| `day` | string | yes | YYYY-MM-DD, in the report's time zone. |
| `people` | integer | yes | Images or frames a person finished (marked reviewed) that day. |
| `accepted` | integer | yes | Suggestions accepted that day. |
| `rejected` | integer | no | Suggestions rejected that day. |
| `seconds` | number | no | Active annotation seconds reported that day. |
| `accuracy` | number | no | Accepted / (accepted + rejected) that day; null without decisions. |

### `UserAction`

| Field | Type | Required | Description |
|---|---|---|---|
| `action` | `disable` | `enable` | `reset_two_factor` | `make_admin` | `remove_admin` | `sign_out_everywhere` | yes |  |

### `ValidationError`

| Field | Type | Required | Description |
|---|---|---|---|
| `loc` | string | integer[] | yes |  |
| `msg` | string | yes |  |
| `type` | string | yes |  |
| `input` | object | no |  |
| `ctx` | object | no |  |

### `ValidationIssue`

One blocking or warning result of validating an item response.

| Field | Type | Required | Description |
|---|---|---|---|
| `severity` | `blocking` | `warning` | yes |  |
| `code` | string | yes |  |
| `message` | string | yes |  |
| `field` | string | no |  |
| `task` | string | no |  |
| `label` | string | no |  |

### `VersionStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `branch` | string | yes |  |
| `head` | string | yes |  |
| `uncommitted_images` | integer | yes |  |
| `commits` | integer | yes |  |
| `branches` | integer | yes |  |
| `tags` | integer | yes |  |

### `VideoOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `url` | string | yes |  |
| `duration` | number | yes |  |
| `fps` | number | yes |  |
| `frame_count` | integer | yes |  |
| `width` | integer | yes |  |
| `height` | integer | yes |  |
| `empty_frame_etag` | string | no | The tag of a frame that has no annotation yet: send it as If-Match with the first ones. |
| `frames_at_once` | integer | no | How many frames one ``PUT .../videos/{video_id}/annotations`` holds at most. |

### `VideoSave`

Some frames of a video, and tracks they are on, to be stored together.

| Field | Type | Required | Description |
|---|---|---|---|
| `mark_reviewed` | boolean | no |  |
| `draft` | boolean | no | Keep work in progress without accepting anything: items sent with a confidence stay suggestions, and the image is not marked reviewed. Without it, a save is an approval and every item becomes the annotator's. |
| `frames` | object | yes | By frame number, 1 to 10000. |
| `tracks` | TrackPutBack[] | no | Each once; a new one with an object on these frames. |

### `VideoSaved`

| Field | Type | Required | Description |
|---|---|---|---|
| `etags` | object | yes | The ``etag`` each frame has now. |
| `tracks` | object | yes | The tracks sent, by the ``id`` they were sent with. |

### `VisibilityChange`

| Field | Type | Required | Description |
|---|---|---|---|
| `visibility` | `organisation` | `private` | yes | organisation: every member of its workspace. private: only the project's creator and the workspace's owners. |

### `WebhookCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `url` | string | yes | The http(s) URL VisioFirm POSTs signed event payloads to. |
| `events` | string[] | no | Event names or globs (e.g. 'annotations.*'); '*' subscribes to every documented event. GET /webhooks/events lists them. |
| `name` | string | no | A label for the subscription. |
| `enabled` | boolean | no |  |
| `project` | string | no | Project folder name for a project-scoped subscription; omit for a workspace one. |
| `org` | string | no | Workspace slug; defaults to the project's workspace or the caller's personal one. |

### `WebhookCreated`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `url` | string | yes |  |
| `events` | string[] | yes |  |
| `enabled` | boolean | yes |  |
| `scope` | `project` | `org` | yes | project or org. |
| `project` | string | yes | The project folder name, for a project-scoped subscription. |
| `org` | string | yes | The workspace's slug. |
| `created_at` | string | yes |  |
| `last_status` | string | yes | The last delivery result, e.g. '200 OK'. |
| `last_delivery_at` | string | yes |  |
| `secret` | string | yes | The HMAC-SHA256 signing secret. Shown once; store it safely for verifying X-VisioFirm-Signature. |

### `WebhookDelivery`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `webhook_id` | integer | yes |  |
| `event` | string | yes |  |
| `event_id` | string | yes |  |
| `status` | `pending` | `success` | `failed` | yes |  |
| `attempts` | integer | yes |  |
| `response_status` | integer | yes |  |
| `response_excerpt` | string | no | The first 1000 characters of the receiver's answer, for who may change the webhook. |
| `error` | string | no | The transport error, when the request did not complete. |
| `duration_ms` | integer | yes |  |
| `created_at` | string | yes |  |
| `completed_at` | string | yes |  |
| `next_attempt_at` | string | yes |  |

### `WebhookEvents`

| Field | Type | Required | Description |
|---|---|---|---|
| `events` | string[] | yes | Every documented event a subscription can name. |

### `WebhookOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | integer | yes |  |
| `name` | string | yes |  |
| `url` | string | yes |  |
| `events` | string[] | yes |  |
| `enabled` | boolean | yes |  |
| `scope` | `project` | `org` | yes | project or org. |
| `project` | string | yes | The project folder name, for a project-scoped subscription. |
| `org` | string | yes | The workspace's slug. |
| `created_at` | string | yes |  |
| `last_status` | string | yes | The last delivery result, e.g. '200 OK'. |
| `last_delivery_at` | string | yes |  |

### `WebhookUpdate`

| Field | Type | Required | Description |
|---|---|---|---|
| `url` | string | no |  |
| `events` | string[] | no |  |
| `name` | string | no |  |
| `enabled` | boolean | no |  |

### `WholeTrackChange`

A change of a whole track, on every frame that it is on.

| Field | Type | Required | Description |
|---|---|---|---|
| `etags` | object | no | The ``etag`` of each frame that the track is on, by frame number, as you read them. Where somebody saved one since, or put the track on another, nothing is changed: 409 ``frames_changed``, with the ``frames``. Without it the change is of what is there. |

### `WorkflowSettings`

How a shared project's work is handed out, reviewed and sent back, per project.

| Field | Type | Required | Description |
|---|---|---|---|
| `overlap` | integer | no | People who annotate each image, each on their own pass; more than one needs a project type that compares passes. |
| `review` | `off` | `all` | `sample` | no | off: a submitted image is done. all: every one waits for a reviewer. sample: review_sample percent of them do. Several passes always wait for a reviewer to merge them. |
| `review_sample` | integer | no | Percent of images reviewed, with 'sample'. |
| `self_review` | boolean | no | A reviewer may review their own work. |
| `skip` | `requeue` | `others` | `ignore` | no | requeue: a skipped image comes back at the end of the person's queue. others: it goes to someone else. ignore: it leaves every queue. |
| `skip_comment` | boolean | no | Skipping needs a reason. |
| `reject` | `same` | `others` | `none` | no | Where a rejected image goes: back to whoever submitted it (same), to someone else (others), or to no queue, for the reviewer to fix (none). |
| `task_limit` | integer | no | Images one person may submit in the project. |

