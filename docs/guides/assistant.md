# The assistant

The assistant is a chat panel inside VisioFirm, backed by a model you choose:
one running on your own machine (Ollama, LM Studio, vLLM) or one behind an
API key. You ask in plain words; it works through the same tools an
[MCP agent](mcp.md) uses, and what it labels arrives as **suggestions** for a
person to review.

Watch it in a short film: [The assistant](https://oshai.dev/docs/getting-started/video-tutorials/#the-assistant).

## Connect a model

The panel stays hidden until a model is connected. Open
**Settings → Assistant & MCP** and fill in **Chat in VisioFirm**:

| Field | |
|---|---|
| **Preset** | Fills in the rest for Ollama, LM Studio, OpenAI, Anthropic, OpenRouter or Qwen (DashScope). **Other** is any OpenAI-compatible `/v1` endpoint: vLLM, llama.cpp, Groq, Mistral and others. |
| **Name** | How the endpoint is listed. |
| **Model** | The model name the endpoint expects, e.g. `qwen2.5vl:7b` for Ollama. |
| **Base URL** | The endpoint, e.g. `http://localhost:11434/v1` for Ollama or `http://localhost:1234/v1` for LM Studio. |
| **API key** | Shown for presets that need one. Stored encrypted and never shown again. |
| **The model can see images** | Leave it on for a vision model, so the assistant can look at what it labels. Off, it works from boxes and numbers only. |

**Add and test** saves the endpoint and sends it a one-line message. The page
then says either what the model answered, or that it was added but the test
call failed, with the endpoint's error. Each endpoint in the list has
**Test**, to try again, and **Remove**. Once one is there, an **Assistant**
button is on every page.

- **A local model keeps your images on your machine.** With Ollama or LM
  Studio, nothing leaves your network. Ollama's cloud models work too,
  through your Ollama sign-in.
- **A chat subscription is not an API key.** A ChatGPT, Claude or Grok
  subscription has no endpoint to enter here; connect the agent that comes
  with it through [MCP](mcp.md) instead.
- **Each person adds their own.** Endpoints belong to your account, not to
  the install.
- **Local addresses are for administrators.** An endpoint on `localhost` or a
  private network address (where Ollama, LM Studio or vLLM usually run) can
  only be added by an install administrator; on a laptop install that is you,
  the first account. Others add public endpoints. Link-local addresses, such
  as a cloud's metadata service, are refused for everyone. Both are checked
  again at each request, on the address it connects to
  ([how, and behind a proxy](webhooks.md#api)). An endpoint that was public when
  it was saved is not called once its name leads to a private address, whoever
  added it: save its address again if the move is meant.

## Ask it to annotate

Open a project and press **Assistant**. On a project page the panel is
scoped to that project: tools default to it, and the model is given its
classes and [labelling guide](settings.md#project-settings) before your first
message. Elsewhere, name the project in your message.

Ask in plain words: *"annotate the cars on the images that have none and flag
anything you are unsure of"*. As it works, the panel shows:

- **each tool call** as it happens, with its arguments and, once it returns,
  its result; expand one to see the full text;
- **the images it looked at**, as thumbnails with the numbered boxes it saw
  (click one to open it full size);
- **tokens used** by the conversation.

**Stop** ends a run after the model reply or tool call it is on: what that call
changes is kept, and the calls after it do not run. A run also stops by itself
after 30 rounds of model replies and tool calls. On an installation with several
servers it may take ten seconds to be heard: see [Scaling](../deployment/scaling.md#honest-limits).
The model selector at the top of the panel switches between your endpoints
for the next message.

The model is told to get geometry from VisioFirm's detector and segmenter
rather than invent coordinates, to check its work by looking at the result,
and to flag an image for review rather than guess. What it writes are
**suggestions**, credited to the conversation: in the editor's
[suggestions filter](pre-annotation.md#the-suggestions-filter) they are the
*Assistant* source, beside *Model* for a pre-annotation run, and they are
reviewed and approved like any other.

When the assistant changes annotations, the image browser updates its counts
and statuses without a reload. If it changed the image open in the editor,
a notice offers **Reload this image**, so edits you have not saved are not
overwritten.

## A whole project, from the grid

Watch it in a short film: [A whole project at once](https://oshai.dev/docs/getting-started/video-tutorials/#a-whole-project-at-once).

The panel works on the image browser as well as in the editor. Ask for the
whole project at once (*"pre-annotate every unlabelled image for all its
classes, then tell me how many suggestions there are per class"*) and the
model starts the same job as the [*Pre-annotate*](pre-annotation.md) dialog,
in the background, and waits for it. The grid updates as it finishes: images
move to *With suggestions* without a reload.

Then tidy up in plain words. Each of these is one tool call, and one
approval:

| You ask | It calls |
|---|---|
| *"Reject all the person predictions"* | `discard_predictions` with `classes: ["person"]` |
| *"Accept the car suggestions above 0.6"* | `accept_predictions` with `classes` and `min_confidence` |
| *"On this image, delete the two lowest-confidence cars"* | `delete_annotations` with the two ids |
| *"Remove the bus boxes from these three images"* | `delete_annotations` with `images`, `classes` and `kind` |
| *"These trucks are buses"* | `relabel_annotations` with `classes: ["truck"]` and `to: "bus"` |

`kind` chooses suggestions, accepted annotations, or both. Unlike
`delete_class` and `rename_class`, these touch only what the filters match,
and the class stays in the project.

## Give it files

Drop images, videos, a zip or a whole folder on the panel, or use the
paperclip (files or a zip) and folder buttons beside **Send**. They upload at
once, through the same resumable upload as the import dialog, and the next
message carries them: *"make a detection project called Cars with the
classes car and truck from these"*. The model never receives the files; it
is told the upload's id, how many images, videos, archives and annotation
files it holds, and their names, and passes the id to `create_project` (or
to `import_upload`, to add them to an existing project). COCO and YOLO
annotation files in the upload are attached to their images. The **×** on
the attachment discards it before you send.

Watch it in a short film: [A project from the chat](https://oshai.dev/docs/getting-started/video-tutorials/#a-project-from-the-chat).

## Is my dataset balanced?

Ask, and the model calls `class_balance`: per class the annotations, the
images carrying it, its share, its sizes (small, medium and large, by COCO's
thresholds), and whether it is under-represented; the imbalance ratio; how
many images have no annotations; and for video, the frames and tracks per
class. It answers from those numbers and proposes what to do: label more of
a short class (and find images like one that holds it with similarity
search), relabel or merge a tiny class into a bigger one, pre-annotate the
unlabelled images. The same table, with a bar per class and the
suggestions, is in each project's **Overview** on the dashboard.

## Every project type

| Type | What the assistant uses |
|---|---|
| Bounding Box | `detect` and `run_preannotation`, checked with `view_image` |
| Oriented Bounding Box | `detect` for the objects, then `segment` in each box for the turned box that fits it |
| Segmentation | `segment` (click or box) for polygons, `detect` and `run_preannotation` |
| Classification | `detect` (CLIP) or `classify_images`, then `accept_predictions` |
| 3D Bounding Box | `detect` for the 2D box, then `lift_box3d` stands a metric 3D box in it; `estimate_depth` |
| Video Detection, Video Segmentation | `view_frame`, `detect_frame` or `segment_frame`, `set_frame_annotations` for a keyframe, then `track_video` (interpolate, OpenCV or SAM 2.1; masks in a segmentation project) |

Watch it in a short film: [Every kind of picture](https://oshai.dev/docs/getting-started/video-tutorials/#every-kind-of-picture).

Watch it in a short film: [3D and video, by asking](https://oshai.dev/docs/getting-started/video-tutorials/#3d-and-video-by-asking).

It also changes how classes are drawn (`set_class_style`: colour, line width,
fill opacity, outline or fill), exports (`export_dataset` returns a download
link), and manages tags, flags, workspaces, webhooks and background jobs.
The [whole list](mcp.md#tools) is the one MCP clients get, with
[what they are not given](mcp.md#what-agents-are-not-given).

## Approve, reject, undo

**What takes away or overwrites waits for you.** Asked about first are:

- anything that deletes or replaces, and `cancel_job`;
- what holds for the whole project: its settings, labelling guide, schema, classes,
  attributes, tasks and columns;
- what overwrites something Undo does not bring back: values, metadata, assignments, a review,
  resolving a flag, a track's class and values, two tracks made one, the reading order, a scene's conversion, and your own preferences;
- `import_upload`, as a file's annotations replace those of its images;
- `run_preannotation` on images named one by one, and `track_video`: they replace the
  suggestions there, those of other models too;
- `estimate_depth` with `refresh`, which writes over the depth maps there are.

The rest runs at once. **Undo** brings back what `write_predictions` (also where it replaces
earlier suggestions), `classify_images`, `detect`, `segment`, the 3D box tools,
`update_annotation` on one object and `split_track` did. Others only add, and Undo leaves what they added: flags,
comments, the next image and its claim, time, a new project, template, workspace, track, version or tag,
an evaluation, the similarity index, depth maps, a request for a locked class list, and
`run_preannotation` on the images that have nothing yet.

A call that only looks (`dry_run`, `validate_only`) is not asked about.

**What deletes or replaces says what would go.** Deleting annotations or images,
accepting or rejecting suggestions, giving a set another class, renaming, merging or
deleting classes, deleting a track or a tag, saving final annotations, inviting or removing
a member, changing a webhook, a change of the schema that drops a class, a field
or its values, and archiving, transferring or deleting a project: before any of these runs, the panel shows **Approve *tool*?** with
what the call would do in words (*Would delete 5 annotations on 3 images*,
*Would remove the class "truck"*, *Would delete the project "Cars": 40
images and their 212 annotations*), the count per class, which images, the
arguments, and **Approve** and **Reject**. Nothing changes
until you answer: a model that says `confirm: true` itself is asked about all
the same, and an answer counts once. **Reject** tells the model the call was refused, and it
carries on without it. Where there is nothing to count, the panel shows the arguments.

**Only you can answer**: signed in, or with your API key or a personal token that may write. A token of an MCP client
or an application, a service account and a read-only token are refused, and the question stays. In a service
account's own conversation nobody can answer: the call lapses with the next message, and does not run.

**Your workspace can choose otherwise.** A rule that sets a tool to *allow* skips the
question for that tool, also where Undo does not help; one that sets it to *approve*
always asks, and *deny* refuses the call.

**Undo**, in the panel's header, puts back the annotations and suggestions of every image
this conversation changed by itself, as they were before the conversation. The rest
stays: Undo does not touch settings, classes, values, flags, comments or new projects, nor
what a batch run or tracking stored. It first says how many images it
would restore and asks you to confirm. An image a person has edited since is
left as the person left it, and the confirmation says how many were kept.

**Conversations are kept.** Closing the panel or reloading the page reopens
the same conversation; the **+** in the header starts a new one.

## Which tools it has

The same as an MCP agent's: creating projects and importing files, listing,
looking at and deleting images, the class balance, detecting and segmenting,
writing suggestions of every type (boxes, rotated boxes, polygons, class
labels, 3D boxes), tracking objects through videos and correcting their
frames, review flags, classes, their colours and the labelling guide,
similarity search, display and project settings, exports, versions, jobs,
and undo.
The full list, with the destructive ones marked, is under
[MCP: tools](mcp.md#tools). Passwords, passkeys, two-step sign-in, sessions
and tokens have no tool.

The assistant acts as you: it can do what your role in each workspace allows
and nothing more.

## Turning it off

An administrator can turn agents off for the whole install under
**Admin console → Agents & MCP**: *Agents and MCP enabled*. Off, the panel
disappears for everyone, the settings page says why, and every MCP client is
refused as well.

## Through the API

The panel is a client of `/api/v1/agent`:

| Endpoint | |
|---|---|
| `GET /agent/status` | Whether the assistant is available, and why not (`agents_enabled`, `configured`) |
| `GET`, `POST /agent/providers` | Your endpoints; add one with `name`, `base_url`, `model`, `api_key`, `vision` |
| `PATCH`, `DELETE /agent/providers/{id}` | Change or remove one |
| `POST /agent/providers/{id}/test` | Send the test message |
| `GET /agent/providers/{id}/models` | The models the endpoint lists |
| `POST /agent/sessions` | Start a conversation (`project`, `provider_id`) |
| `POST /agent/sessions/{id}/messages` | Say something; `upload_id` attaches an upload made through `/uploads` |
| `GET /agent/sessions/{id}/messages?after=&wait=` | The conversation, long-polled |
| `POST /agent/sessions/{id}/approvals` | Answer an approval: `tool_call_id`, `approve` |
| `POST /agent/sessions/{id}/stop` | Stop a run |
| `POST /projects/{name}/agent-sessions/{id}/undo` | Undo a conversation (`dry_run` to preview) |
| `GET /agent/usage?days=` | Your token usage per model |

```bash
curl -s -X POST http://localhost:8000/api/v1/agent/providers \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"name":"Ollama","base_url":"http://localhost:11434/v1","model":"qwen2.5vl:7b","vision":true}'
# {"id":1,"name":"Ollama","base_url":"http://localhost:11434/v1","model":"qwen2.5vl:7b",
#  "vision":true,"source":"user","is_local":true,"has_key":false}
```

## Related

- [MCP and your own agents](mcp.md): the same tools from Claude Code, Codex
  and other agents
- [AI pre-annotation](pre-annotation.md) and [Models](models.md)
- [Settings](settings.md)
