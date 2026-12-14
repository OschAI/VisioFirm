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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/live`

Jobs running, models loaded, agents working

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Live` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/orgs`

Every organisation, with members and size

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminOrg[]` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/overview`

Everything on the console's first page

| Parameter | In | Required | Type |
|---|---|---|---|
| `days` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Overview` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/projects`

Every project's name, organisation and size (not its data)

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminProject[]` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/settings`

Install settings

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminSettings` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/admin/settings/admins`

Choose the install administrators

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `Admins`

| Status | Returns |
|---|---|
| 200 | `AdminList` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/admin/settings/agents`

Turn agents (chat and MCP) on or off for the whole install

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `AgentsSwitch`

| Status | Returns |
|---|---|
| 200 | `AgentsState` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/admin/settings/agents-administer`

Let agents use administrator tools (off by default)

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `AgentsSwitch`

| Status | Returns |
|---|---|
| 200 | `AdminSettings` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/admin/signup`

Who may sign up, and whether two-step sign-in is required

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SignupIn`

| Status | Returns |
|---|---|
| 200 | `AdminSettings` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/storage`

Disk use per organisation and project

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Storage` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/tokens`

Live tokens with the admin scope

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminToken[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/admin/tokens`

Create an admin token for yourself (shown once; from a browser session only)

**Body** (`application/json`): `AdminTokenIn`

| Status | Returns |
|---|---|
| 201 | `TokenCreated` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/admin/tokens/{token_id}`

Revoke an admin token

| Parameter | In | Required | Type |
|---|---|---|---|
| `token_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminToken` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/usage`

Work per day: by people and by accepted predictions

| Parameter | In | Required | Type |
|---|---|---|---|
| `days` | query | no | integer |
| `org` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Usage` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/admin/users`

Every account on the install

| Parameter | In | Required | Type |
|---|---|---|---|
| `q` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AdminUser[]` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

### Agent

#### `GET /api/v1/agent/mcp`

MCP server: installed?, which agents are here, and what can be done from this browser

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/agent/mcp`

Turn MCP access on or off for yourself

A browser session only: a token, MCP's own included, must not switch MCP access.

**Body** (`application/json`): `McpSwitch`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/mcp/clients`

Register visiofirm-mcp with agents installed on this machine

**Body** (`application/json`): `McpConnect`

| Status | Returns |
|---|---|
| 200 | `object[]` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/agent/mcp/clients/{client_id}`

Remove visiofirm-mcp from an agent and revoke its token

| Parameter | In | Required | Type |
|---|---|---|---|
| `client_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/mcp/server`

Install visiofirm-mcp on this machine (administrators, from this machine)

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/mcp/snippets`

Configuration to paste into each agent, with a new token filled in

**Body** (`application/json`): `McpSnippets`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/agent/providers`

LLM endpoints you can chat through

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object[]` |
| 422 | `HTTPValidationError` |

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
| 201 | `object` |
| 422 | `HTTPValidationError` |

#### `PATCH /api/v1/agent/providers/{provider_id}`

Change your LLM endpoint

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `ProviderPatch`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/agent/providers/{provider_id}`

Remove an endpoint

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/agent/providers/{provider_id}/models`

Models the endpoint serves

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `string[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/providers/{provider_id}/test`

Check the endpoint answers

| Parameter | In | Required | Type |
|---|---|---|---|
| `provider_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/agent/sessions`

Your agent sessions

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/sessions`

Start an agent session

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SessionIn`

| Status | Returns |
|---|---|
| 201 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/agent/sessions/{session_id}`

One session

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/agent/sessions/{session_id}`

Delete a session

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/sessions/{session_id}/approvals`

Answer an approval

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DecisionIn`

| Status | Returns |
|---|---|
| 202 | `object` |
| 422 | `HTTPValidationError` |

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
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/sessions/{session_id}/messages`

Say something

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `MessageIn`

| Status | Returns |
|---|---|
| 202 | `object` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/agent/sessions/{session_id}/stop`

Stop a running session

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/agent/status`

Whether the assistant is available, and why not

The chat panel opens only when agents are on and an endpoint is configured.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/agent/tools`

Tools available to agents

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object[]` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/agent/usage`

Your LLM token usage

| Parameter | In | Required | Type |
|---|---|---|---|
| `days` | query | no | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

### Annotations

#### `DELETE /api/v1/projects/{name}/annotations`

Delete annotations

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
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/annotations/delete`

Delete a set of annotations

Every annotation and/or prediction the filters match: several boxes on
one image, one class across some images, everything from one origin…
``dry_run`` reports what would go, per class, and changes nothing.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationScope`

| Status | Returns |
|---|---|
| 200 | `BulkChange` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/annotations/relabel`

Relabel a set of annotations

Give every matching annotation and/or prediction the class ``to``,
which must already exist in the project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `RelabelRequest`

| Status | Returns |
|---|---|
| 200 | `BulkChange` |
| 422 | `HTTPValidationError` |

#### `PATCH /api/v1/projects/{name}/annotations/{annotation_id}`

Edit one annotation

Relabel or move one annotation or prediction; its id is kept.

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/annotations`

Annotations and predictions for one image

The ``ETag`` header fingerprints the image's rows; send it back as
``If-Match`` on a write to refuse that write if someone changed them since.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `ref` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationPage` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/images/{filename}/annotations`

Replace an image's annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `ref` | query | no | string |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationSave`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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

**Body** (`multipart/form-data`): `Body_put_mask_api_v1_projects__name__images__filename__mask_put`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/images/{filename}/predictions`

Write predictions for one image, for a person to review

Human annotations are never touched. Items without a confidence are
stored at 1.0. By default the image's earlier predictions are replaced.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `if-match` | header | no | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `PredictionsPut`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/projects/{name}/predictions`

Discard predictions

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `image` | query | no | string[] |
| `annotation_id` | query | no | integer[] |
| `origin` | query | no | string |
| `class` | query | no | string[] |
| `max_confidence` | query | no | number |
| `dry_run` | query | no | boolean |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Deleted` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/predictions/accept`

Promote predictions to annotations

Everything above ``min_confidence``, optionally limited to some images,
some prediction ids or one origin. ``dry_run`` reports and changes nothing.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `AcceptPredictionsRequest`

| Status | Returns |
|---|---|
| 200 | `Accepted` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/annotations`

Every annotation of a video, by frame

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/videos/{video_id}/frames/{frame_number}/annotations`

Replace a video frame's annotations

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `frame_number` | path | yes | integer |
| `authorization` | header | no | string |

**Body** (`application/json`): `AnnotationSave`

| Status | Returns |
|---|---|
| 200 | `SaveResult` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/classes/merge`

Merge classes into one

Fold ``sources`` into ``target`` ("van" -> "car"); ``target`` is created if missing.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassMerge`

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/projects/{name}/classes/{class_name}`

Delete a class

Refused while annotations use the class, unless ``delete_annotations``.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `class_name` | path | yes | string |
| `delete_annotations` | query | no | boolean |
| `dry_run` | query | no | boolean |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/classes/{class_name}/rename`

Rename a class

Every annotation and prediction carrying the class is relabelled.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `class_name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassRename`

| Status | Returns |
|---|---|
| 200 | `ClassChange` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/guide`

The labelling guide

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `LabelingGuide` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/guide`

Replace the labelling guide

Class definitions and edge cases, read by annotators and agents first.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `LabelingGuide`

| Status | Returns |
|---|---|
| 200 | `LabelingGuide` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/{filename}/detect`

Detect objects in one image now

Run the detector on this image with any prompt and return what it finds.

Nothing is stored unless ``save_as_predictions``: try a prompt on a few
images, look at the results, then run the batch with the prompt that worked.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DetectRequest`

| Status | Returns |
|---|---|
| 200 | `DetectOut` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/similarity/index`

Compute CLIP embeddings for the project's images

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 202 | `JobStatus` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/depth/models`

Depth models available

The catalogue, best first.

The client needs more than the names: whether a model infers the camera
decides whether the field-of-view control is worth showing at all.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DepthModelOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/{filename}/box3d`

Stand a 3D box in a 2D rectangle

Turn a rectangle drawn on the photograph into a metric 3D box.

Synchronous and `def`, like the depth estimate it leans on: the work is
numpy over a cached array, and Starlette runs a sync handler in its
threadpool rather than stalling the event loop.

A read, for the same reason the depth endpoints are: it derives a
measurement from the image and stores no annotation. Saving the box is a
separate, authenticated write through the annotations endpoint.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `LiftRequest`

| Status | Returns |
|---|---|
| 200 | `Box3DIn` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/{filename}/depth`

Estimate depth for one image

Estimate, or return what is cached.

Synchronous and `def`, not `async def`: the model takes a second or two,
and Starlette runs a sync handler in its threadpool rather than stalling
the event loop for every other request.

A read despite the POST and despite writing a cache entry. Depth is
derived from the image the way a thumbnail is -- it adds no annotation and
changes no data -- so a viewer who may look at the photograph may look at
its depth. The POST is only because it carries a body.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DepthRequest`

| Status | Returns |
|---|---|
| 200 | `DepthOut` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/pointcloud`

Depth unprojected into points

A packed binary cloud: a 64-byte header, then positions, then colours.

The header holds the camera and the turn that stands the view on the floor
seen in the photograph (the camera's own down when there is none); the
points stay in the camera frame the boxes are stored in.

Binary rather than JSON because 250 000 points is 3 MB packed and roughly
25 MB as text, and the browser can hand the bytes straight to a
``Float32Array``.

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
| 422 | `HTTPValidationError` |

### Me

#### `GET /api/v1/me/2fa`

Two-step sign-in status

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TwoFactorStatus` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/2fa/confirm`

Finish setup with the app's first code

**Body** (`application/json`): `TwoFactorCode`

| Status | Returns |
|---|---|
| 200 | `RecoveryCodes` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/2fa/disable`

Turn two-step sign-in off

**Body** (`application/json`): `PasswordConfirm`

| Status | Returns |
|---|---|
| 200 | `TwoFactorStatus` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/2fa/enrol`

Start setting up an authenticator app

| Status | Returns |
|---|---|
| 200 | `TwoFactorEnrolment` |

#### `POST /api/v1/me/2fa/recovery-codes`

Replace your recovery codes

**Body** (`application/json`): `PasswordConfirm`

| Status | Returns |
|---|---|
| 200 | `RecoveryCodes` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/me/passkeys`

Your passkeys

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `PasskeyOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/passkeys`

Add a passkey

**Body** (`application/json`): `PasskeyCreate`

| Status | Returns |
|---|---|
| 201 | `PasskeyOut` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/passkeys/options`

Options for navigator.credentials.create

| Status | Returns |
|---|---|
| 200 | `object` |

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
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/me/passkeys/{passkey_id}`

Remove a passkey

| Parameter | In | Required | Type |
|---|---|---|---|
| `passkey_id` | path | yes | integer |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/password`

Change your password

Every other browser is signed out; this one stays signed in.

**Body** (`application/json`): `PasswordChange`

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/me/sessions`

Where you are signed in

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `SessionOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/sessions/revoke-others`

Sign out everywhere else

| Status | Returns |
|---|---|
| 200 | `object` |

#### `DELETE /api/v1/me/sessions/{session_id}`

Sign a browser out

| Parameter | In | Required | Type |
|---|---|---|---|
| `session_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/me/tokens`

Your access tokens

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TokenOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/tokens`

Create a fine-grained access token (shown once)

**Body** (`application/json`): `TokenIn`

| Status | Returns |
|---|---|
| 201 | `TokenCreated` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/me/tokens/{token_id}`

Revoke an access token

| Parameter | In | Required | Type |
|---|---|---|---|
| `token_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TokenOut` |
| 422 | `HTTPValidationError` |

### Media

#### `GET /api/v1/projects/{name}/images`

List images

A plain list, for scripts and the SDK. Filtering and slicing happen in SQL.

The browser uses ``/images/page``, which is always bounded.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `order` | query | no | `id` | `-id` | `name` | `-name` |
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
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImageOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images`

Upload images directly

Straightforward path for scripts and the SDK.

Browsers use the resumable ``/uploads`` endpoints instead, which survive a
dropped connection mid-file.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_upload_images_api_v1_projects__name__images_post`

| Status | Returns |
|---|---|
| 201 | `UploadResult` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/images/archive`

Download images as a zip

Zip the selected images. Sync so the zip runs off the event loop.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `DeleteImagesRequest`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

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
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImageCountsOut` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/page`

One page of images

Bounded and cursor-based, so the millionth image costs what the first does.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `order` | query | no | `id` | `-id` | `name` | `-name` |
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
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImagePage` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/position`

Where an image is in the list

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | query | yes | string |
| `order` | query | no | `id` | `-id` | `name` | `-name` |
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
| `status` | query | no | `done` | `pre_annotated` | `unannotated` |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ImagePosition` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/images/{filename}/thumbnail`

A small preview of the image

A WebP no larger than 256 px, made on first request and kept beside the project.

Grids show hundreds of these at once; sending the originals cost megabytes
per screen. The file never changes for a given image, so browsers may
keep it for a year.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/videos`

List videos

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `VideoOut[]` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/videos/{video_id}/frames`

List registered frames

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `video_id` | path | yes | integer |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `FrameOut[]` |
| 422 | `HTTPValidationError` |

### Meta

#### `GET /api/v1/devices`

What this host can run on

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `DeviceInfo` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/health`

Liveness probe

| Status | Returns |
|---|---|
| 200 | `Health` |

#### `GET /api/v1/jobs`

List active jobs

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus[]` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/jobs/{job_id}`

Cancel a job

| Parameter | In | Required | Type |
|---|---|---|---|
| `job_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `JobStatus` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/me`

The signed-in account

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Account` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/me/api-key`

Issue a new API key

Replaces any existing key; the old one stops working immediately. Shown once.

| Status | Returns |
|---|---|
| 200 | `ApiKey` |

#### `GET /api/v1/me/preferences`

Your display preferences

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Preferences` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/me/preferences`

Back to the default preferences

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `Preferences` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/models`

Installed inference backends

Optional backends appear with ``available: false`` and their missing
imports, rather than failing only once a job is submitted.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ModelCatalog` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/tracking`

Video tracking methods this host can run

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `TrackingOptions` |
| 422 | `HTTPValidationError` |

### Organisations

#### `GET /api/v1/orgs`

Workspaces you belong to

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `OrganisationOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/orgs`

Create a shared workspace

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `OrganisationCreate`

| Status | Returns |
|---|---|
| 201 | `OrganisationOut` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/orgs/{slug}/invitations`

Pending invitations

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `InvitationOut[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/orgs/{slug}/invitations`

Invite by email, or make an invite link

An address that already has an account is added at once; any other gets a link to pass on.

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `InvitationIn`

| Status | Returns |
|---|---|
| 201 | `InvitationCreated` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/orgs/{slug}/logo`

The organisation's logo

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | — |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/orgs/{slug}/logo`

Upload a logo (owners)

Any image Pillow reads, up to 2 MB; stored as a square PNG of 256 pixels at most.

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_put_logo_api_v1_orgs__slug__logo_put`

| Status | Returns |
|---|---|
| 200 | `OrganisationOut` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/orgs/{slug}/logo`

Go back to the generated emblem

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `OrganisationOut` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/orgs/{slug}/members`

List members

| Parameter | In | Required | Type |
|---|---|---|---|
| `slug` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `MemberOut[]` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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

An invitation link: a signed-in account joins at once; anyone else signs up (or in) first.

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

The organisations this account belongs to, and their members.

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

### Projects

#### `GET /api/v1/projects`

List projects

Every project in an organisation the signed-in account belongs to.

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSummary[]` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/suggest-name`

A project name that is still free

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `SuggestedName` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}`

Project detail

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectDetail` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/class-balance`

Class balance and what to do about it

Per class: annotations, images, sizes (COCO small/medium/large), share and whether it is short;
for video, frames and tracks; then the imbalance ratio and suggested next steps.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ClassBalance` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/classes`

List classes

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `string[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/classes`

Add classes

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassesAdd`

| Status | Returns |
|---|---|
| 200 | `ClassesResult` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/projects/{name}/classes`

Reorder classes

Every class, in the order that numbers them in a YOLO export. Rename, merge and delete are below.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ClassesOrder`

| Status | Returns |
|---|---|
| 200 | `string[]` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/exports`

Export annotations

Build the dataset archive and stream it back.

Declared `def`, not `async def`: building the archive is seconds of CPU
and disk, and Starlette runs a sync handler in its threadpool rather than
stalling the event loop for everyone else.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ExportRequest`

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/exports/{token}/{filename}`

Download an export an agent prepared

The archive the ``export_dataset`` tool built; readable by anyone who may read the project.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `token` | path | yes | string |
| `filename` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `object` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/settings`

Project settings

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSettings` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `GET /api/v1/projects/{name}/statistics`

Annotation progress and class balance

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectStatisticsOut` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/transfer`

Transfer a project

To an organisation you own, or to a person's personal workspace. Their members' roles apply from then on.

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/json`): `ProjectTransfer`

| Status | Returns |
|---|---|
| 200 | `ProjectOwner` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/projects/{name}/unarchive`

Make an archived project writable

| Parameter | In | Required | Type |
|---|---|---|---|
| `name` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `ProjectSettings` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

### Segment

#### `POST /api/v1/projects/{name}/images/{filename}/segment`

Segment the object under a click

The object at the clicked points, as an outline and its bounds, and
with ``mask`` as its pixels too.

The first click on an image encodes it (tens of milliseconds on a GPU,
about a second on a CPU); later clicks on the same image reuse that.
With ``box3d`` the mask is also lifted into a metric 3D box, using the
image's depth map.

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

#### `POST /api/v1/segment/heartbeat`

Keep the click model loaded while an editor is open

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/segment/release`

An editor closed; drop the click model if no other is open

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

**Body** (`application/json`): `SegmentClient`

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

### Uploads

#### `POST /api/v1/uploads`

Start an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 201 | `UploadCreated` |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/uploads/{upload_id}`

Inspect an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `UploadStatus` |
| 422 | `HTTPValidationError` |

#### `DELETE /api/v1/uploads/{upload_id}`

Discard an upload

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 204 | — |
| 422 | `HTTPValidationError` |

#### `GET /api/v1/uploads/{upload_id}/annotations`

Preview the annotation files in an upload

Report what the uploaded annotation files contain, before importing.

Lets the project wizard show which classes were recognised while the user
can still correct them.

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `classes` | query | no | string |
| `authorization` | header | no | string |

| Status | Returns |
|---|---|
| 200 | `AnnotationSummary` |
| 422 | `HTTPValidationError` |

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

**Body** (`multipart/form-data`): `Body_put_batch_api_v1_uploads__upload_id__batch_post`

| Status | Returns |
|---|---|
| 200 | `BatchStored` |
| 422 | `HTTPValidationError` |

#### `PUT /api/v1/uploads/{upload_id}/chunks`

Send one chunk

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`multipart/form-data`): `Body_put_chunk_api_v1_uploads__upload_id__chunks_put`

| Status | Returns |
|---|---|
| 200 | `ChunkAccepted` |
| 422 | `HTTPValidationError` |

#### `POST /api/v1/uploads/{upload_id}/files`

Assemble a file

Concatenate a file's chunks in order and verify it arrived intact.

| Parameter | In | Required | Type |
|---|---|---|---|
| `upload_id` | path | yes | string |
| `authorization` | header | no | string |

**Body** (`application/x-www-form-urlencoded`): `Body_assemble_api_v1_uploads__upload_id__files_post`

| Status | Returns |
|---|---|
| 200 | `FileAssembled` |
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |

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
| 422 | `HTTPValidationError` |


## Models

### `AcceptPredictionsRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `min_confidence` | number | no |  |
| `video_id` | integer | no |  |
| `images` | string[] | no | Only predictions on these files. |
| `annotation_ids` | integer[] | no | Only these predictions. |
| `origin` | string | no | Only predictions from this origin; '*' is a wildcard. |
| `classes` | string[] | no | Only predictions of these classes. |
| `dry_run` | boolean | no | Report what would be accepted and change nothing. |

### `Accepted`

| Field | Type | Required | Description |
|---|---|---|---|
| `accepted` | integer | yes | Predictions promoted to annotations. |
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
| `signup` | SignupIn | yes |  |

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

### `AgentsState`

| Field | Type | Required | Description |
|---|---|---|---|
| `agents_enabled` | boolean | yes |  |

### `AgentsSwitch`

| Field | Type | Required | Description |
|---|---|---|---|
| `enabled` | boolean | yes |  |

### `AnnotationIn`

One annotation as a client sends it.

| Field | Type | Required | Description |
|---|---|---|---|
| `label` | string | yes |  |
| `type` | string | no |  |
| `bbox` | number[] | no | [x, y, width, height] in pixels. |
| `x` | number | no |  |
| `y` | number | no |  |
| `width` | number | no |  |
| `height` | number | no |  |
| `rotation` | number | no |  |
| `segmentation` | number[] | number[][] | no | Flat [x,y,...] or nested [[x,y,...]]. |
| `points` | object[] | no |  |
| `box3d` | Box3DIn | no |  |
| `mask` | MaskIn | no | Semantic Segmentation: the class's pixels. |
| `confidence` | number | no |  |
| `origin` | string | no | Provenance of a proposal sent with a confidence, e.g. 'tracker:csrt'. |
| `keyframe_frame` | integer | no | Frame this was drawn on. Interpolation and keyframe tracking need it. |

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
| `label` | string | no |  |
| `bbox` | number[] | no | [x, y, width, height] in pixels. |
| `rotation` | number | no |  |
| `segmentation` | number[] | no |  |
| `box3d` | Box3DIn | no |  |
| `confidence` | number | no |  |

### `AnnotationSave`

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationIn[] | no |  |
| `mark_reviewed` | boolean | no |  |
| `draft` | boolean | no | Keep work in progress without accepting anything: items sent with a confidence stay model proposals, and the image is not marked reviewed. Without it, a save is an approval and every item becomes the annotator's. |

### `AnnotationScope`

Which annotations a bulk change applies to. Filters combine with AND;
with none, every annotation of ``kind`` in the project matches.

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | string[] | no | Only on these files. |
| `annotation_ids` | integer[] | no | Only these ids. |
| `classes` | string[] | no | Only these classes. |
| `origin` | string | no | Only this origin; '*' is a wildcard. |
| `kind` | `predictions` | `annotations` | `all` | no | predictions (model proposals), annotations (accepted) or all. |
| `dry_run` | boolean | no | Report what would change and change nothing. |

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

### `ApiKey`

| Field | Type | Required | Description |
|---|---|---|---|
| `api_key` | string | yes |  |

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

### `BatchStored`

Outcome of sending several small files in one request.

| Field | Type | Required | Description |
|---|---|---|---|
| `stored` | FileAssembled[] | no |  |
| `rejected` | RejectedFile[] | no |  |

### `Body_assemble_api_v1_uploads__upload_id__files_post`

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
| `first_name` | string | yes |  |
| `last_name` | string | yes |  |
| `username` | string | yes |  |
| `email` | string | yes |  |
| `password` | string | yes |  |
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

### `Body_put_batch_api_v1_uploads__upload_id__batch_post`

| Field | Type | Required | Description |
|---|---|---|---|
| `files` | string[] | yes | Whole files, each under the upload limit. |

### `Body_put_chunk_api_v1_uploads__upload_id__chunks_put`

| Field | Type | Required | Description |
|---|---|---|---|
| `file_id` | string | yes | Client-chosen id, stable across a file's chunks. |
| `chunk_index` | integer | yes |  |
| `chunk` | string | yes |  |

### `Body_put_logo_api_v1_orgs__slug__logo_put`

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | string | yes |  |

### `Body_put_mask_api_v1_projects__name__images__filename__mask_put`

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | string | yes | An indexed or greyscale PNG: index i + 1 is classes[i]. |

### `Body_upload_images_api_v1_projects__name__images_post`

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
| `predictions` | integer | yes | Proposals of this class still waiting for review. |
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

### `ClassMerge`

| Field | Type | Required | Description |
|---|---|---|---|
| `sources` | string[] | yes |  |
| `target` | string | yes |  |
| `dry_run` | boolean | no |  |

### `ClassRename`

| Field | Type | Required | Description |
|---|---|---|---|
| `new_name` | string | yes |  |
| `dry_run` | boolean | no |  |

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
| `save_as_predictions` | boolean | no | Also store the results as predictions (replacing this image's earlier ones). |

### `DeviceInfo`

| Field | Type | Required | Description |
|---|---|---|---|
| `device` | string | yes | Resolved device and precision for this host. |
| `cuda_available` | boolean | yes |  |
| `inference_installed` | boolean | yes |  |

### `ExportRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `format` | string | yes |  |
| `images` | string[] | no |  |
| `videos` | string[] | no | Video filenames (or server paths) to export; all when omitted. |
| `split_choices` | string[] | no |  |
| `split_ratios` | object | no |  |
| `extract_frames` | boolean | no |  |
| `semantic` | boolean | no |  |
| `ref` | string | no | Export a tag, branch or commit instead of the live annotations. |

### `FileAssembled`

| Field | Type | Required | Description |
|---|---|---|---|
| `filename` | string | yes |  |
| `size` | integer | yes |  |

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

### `FrameAnnotations`

One frame's annotations, split by who made them.

| Field | Type | Required | Description |
|---|---|---|---|
| `annotations` | AnnotationOut[] | no |  |
| `predictions` | AnnotationOut[] | no |  |

### `FrameOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `frame_number` | integer | yes |  |
| `timestamp` | number | yes |  |
| `subsampled` | boolean | yes |  |

### `HTTPValidationError`

| Field | Type | Required | Description |
|---|---|---|---|
| `detail` | ValidationError[] | no |  |

### `Health`

| Field | Type | Required | Description |
|---|---|---|---|
| `status` | string | yes |  |
| `version` | string | yes |  |

### `ImageCountsOut`

| Field | Type | Required | Description |
|---|---|---|---|
| `total` | integer | yes |  |
| `done` | integer | yes | Annotated or reviewed. |
| `pre_annotated` | integer | yes | Predictions waiting for review, nothing else. |
| `unannotated` | integer | yes |  |
| `matching` | integer | yes | Images matching the filters of this request. |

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
| `annotator` | string | no |  |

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
| `rejected` | RejectedFile[] | no | Uploaded files that were not imported, with the reason. |

### `InvitationCreated`

What an invitation produced: a member added at once, or a link to pass on.

| Field | Type | Required | Description |
|---|---|---|---|
| `member` | MemberOut | no |  |
| `invitation` | InvitationOut | no |  |
| `link` | string | no | Shown once; the app sends no email. |

### `InvitationIn`

Invite someone into an organisation.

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
| `org` | string | yes | The organisation's slug. |
| `email` | string | yes | None for a link. |
| `role` | string | yes |  |
| `created_at` | string | yes |  |
| `expires_at` | string | yes |  |

### `JobStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string | yes |  |
| `kind` | string | yes |  |
| `state` | `pending` | `running` | `completed` | `failed` | `cancelled` | yes |  |
| `progress` | number | yes |  |
| `detail` | string | no |  |
| `result` | object | no | Counters the finished job reported, e.g. {'processed': 12, 'by_class': {'car': 30}}. |

### `JsonValue`

_No fields._

### `Kpis`

| Field | Type | Required | Description |
|---|---|---|---|
| `users` | integer | yes |  |
| `active_users` | integer | yes | Signed in during the last seven days. |
| `disabled_users` | integer | yes |  |
| `organisations` | integer | yes | Shared organisations; personal workspaces are left out. |
| `projects` | integer | yes |  |
| `archived_projects` | integer | yes |  |
| `images` | integer | yes |  |
| `annotations` | integer | yes |  |
| `pending_predictions` | integer | yes |  |
| `storage_bytes` | integer | yes |  |
| `free_bytes` | integer | yes |  |

### `LabelingGuide`

| Field | Type | Required | Description |
|---|---|---|---|
| `guide` | string | no |  |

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

### `MaskIn`

One class's pixels on one image, as COCO's uncompressed RLE.

| Field | Type | Required | Description |
|---|---|---|---|
| `size` | object[] | yes | [height, width] of the image. |
| `counts` | integer[] | yes | Alternating unlabelled and labelled run lengths, starting unlabelled, over the pixels in column-major order. |

### `McpConnect`

| Field | Type | Required | Description |
|---|---|---|---|
| `clients` | string[] | yes |  |
| `project` | string | no |  |

### `McpSnippets`

| Field | Type | Required | Description |
|---|---|---|---|
| `project` | string | no |  |
| `remote_url` | string | no |  |
| `token_name` | string | no |  |

### `McpSwitch`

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
| `role` | `owner` | `editor` | `viewer` | no |  |

### `MessageIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `text` | string | yes |  |
| `provider_id` | integer | no |  |
| `upload_id` | string | no | Files attached to the message, sent first through /uploads. |

### `ModelCatalog`

| Field | Type | Required | Description |
|---|---|---|---|
| `segmenters` | BackendInfo[] | yes |  |
| `detectors` | object | yes | Published weights per task: detect, segment, obb, classify, semantic. |
| `open_vocabulary` | string[] | no | Zero-shot detectors addressed by name rather than a weight file. |
| `device` | string | yes | Resolved device and precision for this host. |

### `OrgUsage`

| Field | Type | Required | Description |
|---|---|---|---|
| `org` | string | yes |  |
| `name` | string | yes |  |
| `people` | integer | yes |  |
| `accepted` | integer | yes |  |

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

### `PreannotateRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `mode` | `zero-shot` | `custom-model` | `clip` | no |  |
| `model` | string | no | 'tiny'/'base' for Grounding DINO, an RT-DETRv2 name ('rtdetr-v2-r18' …), on a Semantic Segmentation project a scene model ('upernet-convnext-tiny', 'segformer-b0-ade'), or with the ultralytics extra a YOLO weight name or path. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `box_threshold` | number | no |  |
| `segmenter` | string | no | Segmentation backend; see GET /api/v1/models. 'auto' is SAM 2.1 tiny. |
| `images` | string[] | no | Only these files (annotated or not; their earlier predictions are replaced). Omit for every image with neither annotations nor predictions. |
| `classes` | string[] | no | Only these project classes. |
| `prompt_map` | object | no | Detector phrase per class, e.g. {'worker': 'person wearing a hard hat'}. |

### `PreannotationDefaults`

Where the pre-annotation dialog and the editor's prediction filter start, per project.

| Field | Type | Required | Description |
|---|---|---|---|
| `box_threshold` | number | no | Confidence floor the pre-annotation dialog starts at. |
| `review_threshold` | number | no | Predictions below this start hidden in the editor. |

### `PredictionsPut`

| Field | Type | Required | Description |
|---|---|---|---|
| `predictions` | AnnotationIn[] | no |  |
| `replace` | boolean | no | Drop this image's earlier predictions first. |
| `origin` | string | no | Provenance to record; defaults to the caller. |

### `Preferences`

How the annotation canvas looks and behaves for one person, on every project.

The project's annotation layout decides each class's colour, line width,
fill and render mode. These preferences are applied on top of it: opacity
fades a whole shape, thickness multiplies the project's line width, and
the outline style tells predictions apart. At the defaults you see the
project's layout unchanged.

| Field | Type | Required | Description |
|---|---|---|---|
| `annotation_opacity` | number | no | Opacity of annotations. |
| `annotation_thickness` | number | no | Multiplies the project's line width for annotations. |
| `prediction_opacity` | number | no | Opacity of predictions. |
| `prediction_thickness` | number | no | Multiplies the project's line width for predictions. |
| `prediction_outline` | `dashed` | `dotted` | `solid` | no | How a prediction's outline is drawn. |
| `show_labels` | boolean | no | Write the class beside every shape, not only on hover. |
| `show_confidence` | boolean | no | Add a prediction's confidence to its label. |
| `label_font_size` | integer | no | Label text size, in pixels. |
| `handle_size` | integer | no | Radius of vertex and resize handles, in pixels. |
| `crosshair` | boolean | no | Guide lines across the image at the pointer. |
| `dim_unselected` | boolean | no | Fade every shape but the selected one. |
| `initial_zoom` | `fit` | `actual` | no | Open each image fitted to the view, or at 100%. |
| `autosave` | boolean | no | Save your edits as a draft when you move to another image. |
| `confirm_delete` | boolean | no | Ask before the Delete key removes a shape. |
| `browser_layout` | `grid` | `list` | no | How the image browser opens. |
| `thumbnail_size` | `small` | `medium` | `large` | no | Thumbnail size in the image browser's grid. |
| `workspace` | string | no | The workspace (organisation slug) the dashboard shows and new projects go to; none for all of them. |

### `ProjectCreate`

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no | Auto-generated when omitted. |
| `description` | string | no |  |
| `setup_type` | SetupType | yes |  |
| `classes` | string[] | yes |  |
| `upload_id` | string | no | Chunked-upload batch to import. |
| `target_fps` | number | no |  |
| `up_axis` | `auto` | `+z` | `+y` | `-y` | no | 3D scenes: the file's up axis, which the view is levelled on. 'auto' reads it off the scan's floor, or without one follows the format: +z for PLY, PCD, LAS/LAZ and STL, +y for OBJ and glTF; '-y' is a camera frame. |
| `org` | string | no | Slug of the owning organisation. Defaults to your personal workspace. |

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
| `classes` | string[] | yes |  |
| `annotation_style` | AnnotationStyleConfig | no |  |
| `rejected` | RejectedFile[] | no | On creation: uploaded files that were not imported, and why. |

### `ProjectOwner`

| Field | Type | Required | Description |
|---|---|---|---|
| `org` | string | yes |  |
| `org_name` | string | yes |  |

### `ProjectSettings`

Everything the project settings page shows.

| Field | Type | Required | Description |
|---|---|---|---|
| `project` | string | yes | The folder: the name in every URL. It never changes. |
| `name` | string | yes | The display name. |
| `description` | string | yes |  |
| `labeling_guide` | string | yes |  |
| `setup_type` | SetupType | yes |  |
| `classes` | string[] | yes |  |
| `annotation_style` | AnnotationStyleConfig | no |  |
| `preannotation` | PreannotationDefaults | yes |  |
| `org` | string | yes |  |
| `org_name` | string | yes |  |
| `personal` | boolean | yes | Owned by a personal workspace, so visible to one person whatever its visibility. |
| `role` | string | yes |  |
| `visibility` | `organisation` | `private` | yes |  |
| `archived` | boolean | yes |  |

### `ProjectSettingsUpdate`

Any subset of the editable settings; what is left out stays as it is.

| Field | Type | Required | Description |
|---|---|---|---|
| `name` | string | no |  |
| `description` | string | no |  |
| `labeling_guide` | string | no |  |
| `annotation_style` | AnnotationStyleConfig | no |  |
| `preannotation` | PreannotationDefaults | no |  |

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

Exactly one of the two: an organisation you own, or a person (their personal workspace).

| Field | Type | Required | Description |
|---|---|---|---|
| `org` | string | no | Slug of an organisation you are an owner of. |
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

### `RelabelRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `images` | string[] | no | Only on these files. |
| `annotation_ids` | integer[] | no | Only these ids. |
| `classes` | string[] | no | Only these classes. |
| `origin` | string | no | Only this origin; '*' is a wildcard. |
| `kind` | `predictions` | `annotations` | `all` | no | predictions (model proposals), annotations (accepted) or all. |
| `dry_run` | boolean | no | Report what would change and change nothing. |
| `to` | string | yes | The class to give them; must exist in the project. |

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
| `channel` | string | no |  |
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

### `SetupType`

What a project asks its annotators to produce.

_No fields._

### `SignupIn`

| Field | Type | Required | Description |
|---|---|---|---|
| `mode` | `open` | `invite` | `closed` | yes | open: anyone may sign up; invite: only with an invitation; closed: nobody. |
| `require_two_factor` | boolean | no | Everyone must set up two-step sign-in before using the app. |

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

### `TrackRequest`

| Field | Type | Required | Description |
|---|---|---|---|
| `method` | `cv2` | `interpolate` | `sam2` | no |  |
| `tracker_type` | `csrt` | `kcf` | `mil` | `boosting` | `medianflow` | `tld` | `mosse` | no |  |
| `start_frame` | integer | yes |  |
| `end_frame` | integer | yes |  |
| `annotations` | AnnotationIn[] | yes |  |
| `use_keyframes` | boolean | no |  |
| `output_type` | `bbox` | `mask` | no |  |
| `sam_model` | string | no | A SAM 2 / 2.1 checkpoint VisioFirm knows. |
| `device` | `auto` | `cpu` | `cuda` | `mps` | no |  |
| `bbox_padding_px` | integer | no |  |

### `TrackingOptions`

What this host can track with, so a client offers only what will run.

| Field | Type | Required | Description |
|---|---|---|---|
| `methods` | `cv2` | `interpolate` | `sam2`[] | yes |  |
| `opencv_trackers` | string[] | yes | OpenCV trackers in the installed cv2 build. |
| `sam_models` | string[] | yes | SAM 2.1 checkpoints for method 'sam2'. |
| `cuda_available` | boolean | yes |  |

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

### `UploadStatus`

| Field | Type | Required | Description |
|---|---|---|---|
| `upload_id` | string | yes |  |
| `files` | object | yes | Assembled filename to byte size. |
| `pending_chunks` | object | no | file_id to chunks received. |

### `Usage`

| Field | Type | Required | Description |
|---|---|---|---|
| `days` | integer | yes |  |
| `series` | UsageDay[] | yes |  |
| `by_org` | OrgUsage[] | yes |  |
| `note` | string | yes | What the numbers count. A frame counts on the day it was last reviewed; a prediction a person kept by saving the frame counts as that person's frame. |

### `UsageDay`

| Field | Type | Required | Description |
|---|---|---|---|
| `day` | string | yes | YYYY-MM-DD, UTC. |
| `people` | integer | yes | Images or frames a person finished (marked reviewed) that day. |
| `accepted` | integer | yes | Model and agent predictions accepted that day. |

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

### `VisibilityChange`

| Field | Type | Required | Description |
|---|---|---|---|
| `visibility` | `organisation` | `private` | yes | organisation: every member of the owning organisation. private: only the project's creator and the organisation's owners. |

