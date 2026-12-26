# MCP and your own agents

[MCP](https://modelcontextprotocol.io/) (Model Context Protocol) lets an AI
agent discover and call tools on a server. Through it, an agent you already
use (Claude Code, Codex, Grok Build, Qwen Code, opencode, Hermes, Claude
Desktop and others), on the subscription you already have, can work on your
VisioFirm projects:

- look at an image with its boxes drawn and numbered, so it can say
  "#3 is a cyclist, not a person";
- run VisioFirm's detector with any prompt, or its segmenter at a point;
- write **suggestions**, which a person reviews before they count;
- flag what it is unsure of, merge or rename classes, keep the labelling
  guide;
- commit and tag [dataset versions](versions.md).

Watch it in a short film: [Your own agent, over MCP](https://oshai.dev/docs/getting-started/video-tutorials/#your-own-agent-over-mcp).

## The assistant or MCP

| | [The assistant](assistant.md) | MCP |
|---|---|---|
| Where you type | The **Assistant** panel in VisioFirm's pages | Your agent: a terminal, a desktop app, an editor |
| Which model | An OpenAI-compatible endpoint you add: Ollama, LM Studio, vLLM, an API key | Whatever your agent uses, subscriptions included |
| What to install | Nothing | [uv](https://docs.astral.sh/uv/) on the agent's machine; the agent fetches `visiofirm-mcp` itself |
| Set up in | Settings → Assistant & MCP → **Chat in VisioFirm** | Settings → Assistant & MCP → **MCP: use your own agent** |

Both call the same tools, with the same safeguards. A subscription such as
Claude Pro or ChatGPT Plus has no API endpoint, so it connects through MCP; an
API key or a local model can use either.

## How it fits together

`visiofirm-mcp` is a small separate package (Apache-2.0), not part of the
VisioFirm server. It speaks MCP to the agent and HTTP to VisioFirm: it lists
the tools VisioFirm serves at `GET /api/v1/agent/tools` and forwards each
call to `POST /api/v1/agent/tools/{name}`. A new VisioFirm release therefore
brings new tools to every agent without a new `visiofirm-mcp`.

It runs in one of two ways:

- **stdio** (the usual): the agent starts it as a subprocess, with the
  VisioFirm URL and an access token in its environment.
- **HTTP**: you run it once as a server, and agents connect to its `/mcp`
  address, each sending its own token. See [A shared server](#a-shared-http-server).

Agents start it with `uvx`, which fetches it on first use and caches it, so
the agent's machine needs only uv
(`curl -LsSf https://astral.sh/uv/install.sh | sh`, or `pip install uv`).

## Turn it on and connect an agent

Open **Settings → Assistant & MCP** and turn on **MCP: use your own agent**.
What VisioFirm offers next depends on where your browser is.

### A browser on the machine VisioFirm runs on

VisioFirm can do the setup itself, because the agents are on the same
machine:

1. **Install the MCP server.** If `visiofirm-mcp` is not installed in
   VisioFirm's own environment, an administrator can install it with one
   click (`pip install` of the package).
2. **Connect your agents.** VisioFirm lists every agent it knows, *found*
   or *not found* on this machine. **Connect** registers VisioFirm with that
   agent, editing the agent's own configuration (by its `mcp add` command
   where it has one, otherwise by editing its configuration file, after a
   backup). **Connect all N found here** does every detected agent at once.
   An optional default project saves naming it in every request.

Each connected agent gets **its own access token**, named after it
(`MCP: Claude Code`). **Disconnect** removes the entry from the agent and
revokes that token; the others are not affected. The **Connected agents**
list shows each one and when it was last used.

Restart the agent, or use its reload command, after connecting: most agents
read their MCP configuration only at start-up.

"The same machine" means a loopback connection with no proxy headers. A
browser that reaches VisioFirm through a reverse proxy, even on the same
machine, gets the snippets instead.

### Any other browser

VisioFirm cannot edit files on your laptop, so it shows **configuration
snippets**: *Show configuration snippets* creates a new token and fills it
into one snippet per agent. The token is shown only then; it is listed, and
can be revoked, under
[Settings → Security → Access tokens](account-security.md#access-tokens).

The snippets for the common agents, with your server's address and a token
in place of the placeholders:

**Claude Code**

```bash
claude mcp add -s user visiofirm -e VISIOFIRM_URL=http://localhost:8000 -e VISIOFIRM_API_KEY=vfp_YOUR_TOKEN -- uvx --from visiofirm-mcp~=2.0.0 visiofirm-mcp
```

**Codex** (CLI and app)

```bash
codex mcp add visiofirm --env VISIOFIRM_URL=http://localhost:8000 --env VISIOFIRM_API_KEY=vfp_YOUR_TOKEN -- uvx --from visiofirm-mcp~=2.0.0 visiofirm-mcp
```

**Grok Build**

```bash
grok mcp add -s user -e VISIOFIRM_URL=http://localhost:8000 -e VISIOFIRM_API_KEY=vfp_YOUR_TOKEN visiofirm -- uvx --from visiofirm-mcp~=2.0.0 visiofirm-mcp
```

**Qwen Code**, in `~/.qwen/settings.json` (Gemini CLI, Cursor, Windsurf,
LM Studio and Claude Desktop take the same `mcpServers` entry in their own
files):

```json
{
  "mcpServers": {
    "visiofirm": {
      "command": "uvx",
      "args": ["--from", "visiofirm-mcp~=2.0.0", "visiofirm-mcp"],
      "env": {
        "VISIOFIRM_URL": "http://localhost:8000",
        "VISIOFIRM_API_KEY": "vfp_YOUR_TOKEN"
      }
    }
  }
}
```

**opencode**, in `~/.config/opencode/opencode.json`:

```json
{
  "mcp": {
    "visiofirm": {
      "type": "local",
      "command": ["uvx", "--from", "visiofirm-mcp~=2.0.0", "visiofirm-mcp"],
      "environment": {
        "VISIOFIRM_URL": "http://localhost:8000",
        "VISIOFIRM_API_KEY": "vfp_YOUR_TOKEN"
      },
      "enabled": true
    }
  }
}
```

**Hermes Agent**, in `~/.hermes/config.yaml`; run `/reload-mcp` in an open
Hermes chat afterwards:

```yaml
mcp_servers:
  visiofirm:
    command: uvx
    args:
    - --from
    - visiofirm-mcp~=2.0.0
    - visiofirm-mcp
    env:
      VISIOFIRM_URL: http://localhost:8000
      VISIOFIRM_API_KEY: vfp_YOUR_TOKEN
```

Any other MCP client takes the generic stdio entry, as in the Qwen Code
example. With `visiofirm-mcp` installed on that machine,
`"command": "visiofirm-mcp"` with no `args` works too.

## From the command line

`visiofirm-mcp` does the same registration from a terminal. Make an access
token under **Settings → Security → Access tokens**, then:

```bash
pip install "visiofirm-mcp~=2.0.0"

export VISIOFIRM_URL=http://localhost:8000 VISIOFIRM_API_KEY=vfp_...
visiofirm-mcp clients              # which agents are installed here
visiofirm-mcp install claude-code
visiofirm-mcp install --all        # every agent detected on this machine
visiofirm-mcp doctor               # check the URL, the token and the tools
```

`doctor` prints what it found:

```
✓ VisioFirm 2.0.0 at http://localhost:8000
✓ signed in as demo
✓ ... tools: list_projects, get_project, list_images, view_image, ...
```

`install` registers the copy installed on this machine; `--launcher uvx`
registers the uvx command instead. `install <id> --dry-run` prints what would
be written. `uninstall <id>` removes the entry. Configuration files are
backed up before they are changed.

| Agent | `install` id | How it is registered |
|---|---|---|
| Claude Code | `claude-code` | `claude mcp add -s user` |
| Codex CLI and app | `codex` | `codex mcp add` (`~/.codex/config.toml`) |
| Grok Build | `grok` | `grok mcp add -s user` (`~/.grok/config.toml`) |
| Qwen Code | `qwen-code` | `~/.qwen/settings.json` |
| Gemini CLI | `gemini-cli` | `~/.gemini/settings.json` |
| opencode | `opencode` | `~/.config/opencode/opencode.json` (or `.jsonc`) |
| Hermes Agent | `hermes` | `~/.hermes/config.yaml` (run `/reload-mcp` after) |
| Goose | `goose` | `~/.config/goose/config.yaml` |
| Claude Desktop | `claude-desktop` | `claude_desktop_config.json`, or a `.mcpb` bundle |
| Cursor | `cursor` | `~/.cursor/mcp.json` |
| Windsurf | `windsurf` | `~/.codeium/windsurf/mcp_config.json` |
| LM Studio | `lm-studio` | `~/.lmstudio/mcp.json` |
| VS Code | `vscode` | `code --add-mcp` |

For Claude Desktop, `visiofirm-mcp bundle --default-url http://localhost:8000`
writes `visiofirm.mcpb`; opening it asks for the URL and the token and keeps
the token in the system keychain.

### Codex, in the terminal

Watch it in a short film: [Codex, in the terminal](https://oshai.dev/docs/getting-started/video-tutorials/#codex-in-the-terminal).

`visiofirm-mcp install codex` registers the server, then `codex` works on the
project: it can pre-annotate, reject a class or delete chosen boxes.
`visiofirm-mcp` marks each tool that VisioFirm's own assistant would ask
about first (MCP's `destructiveHint`), and Codex asks before running one,
showing the arguments. The non-interactive `codex exec` has no one to ask, so use the
interactive `codex` for anything that deletes.

## Settings

| Flag | Environment | |
|---|---|---|
| `--url` | `VISIOFIRM_URL` | VisioFirm's address (default `http://localhost:8000`) |
| `--api-key` | `VISIOFIRM_API_KEY` | An access token (`vfp_…`) or an account API key |
| `--project` | `VISIOFIRM_PROJECT` | Default project, so tools need not name it |
| `--source` | `VISIOFIRM_MCP_SOURCE` | Where uvx and pip get the server: a PyPI name, a git URL or a path (default: `visiofirm-mcp`, the PyPI release) |
| `--launcher` | | For `install`: `local` (the copy installed here, the default) or `uvx` |
| | `VISIOFIRM_MCP_LOG` | Log level on stderr (default `WARNING`) |

Set `VISIOFIRM_MCP_SOURCE` on the VisioFirm server too: it decides what the
*Install the MCP server* button installs and what the snippets launch. The default there is
`visiofirm-mcp~=2.0.0`, the releases that go with VisioFirm 2.0.

## A shared HTTP server

To serve a team, or an agent that only speaks HTTP, run `visiofirm-mcp` once
as a server:

```bash
visiofirm-mcp serve --http --host 0.0.0.0 --port 8765 --url http://visiofirm.internal:8000
# visiofirm-mcp: http://0.0.0.0:8765/mcp -> http://visiofirm.internal:8000
```

Clients connect to `http://<host>:8765/mcp` (streamable HTTP). Each sends its
**own** token as `Authorization: Bearer …`, passed through to VisioFirm, so
everyone sees only their own projects; a request without one gets `401`. To
point an agent at it:

```bash
visiofirm-mcp install qwen-code --remote-url https://mcp.example.com/mcp
```

Put it behind HTTPS for anything beyond a trusted network. ChatGPT connects
only to remote servers over public HTTPS with OAuth sign-in; the OAuth part
needs a plugin that enables it.

## Tokens

Each agent should have its own **access token** rather than your account's
API key:

- **Connect** creates one per agent, named after it, with your full rights
  and no expiry.
- Made by hand under **Settings → Security → Access tokens**, a token can be
  limited to reading, to some projects, and to a number of days; see
  [Account security](account-security.md#access-tokens).
- Revoking one stops it at once and affects nothing else. A read-only token
  can look but every writing tool answers *This token is read-only*.

A token acts as your account, with your role in each workspace: a viewer can
look, an editor can write. The first tool call an agent makes opens an
**agent session** on VisioFirm, named after the client, and every edit it
makes is recorded with `origin: agent:<session>`. That is what the editor's
*Assistant* source and `undo_my_session` go by.

## Safeguards

- **Suggestions, not ground truth.** Agents write suggestions. Turning them
  into annotations is a separate, destructive tool, and the usual place to do
  it is the editor.
- **Dry runs first.** Every destructive tool returns what it *would* do,
  and changes nothing, unless the agent passes `confirm: true`. The
  [assistant](assistant.md) turns that into an Approve / Reject prompt.
- **Undo by session.** `undo_my_session` puts back the annotations and suggestions the
  session changed on each image, except where a person has edited since. Settings, classes,
  values, flags, comments, tracks and what a batch run stored stay.
- **One switch for the install.** An administrator can turn agents off under
  **Admin console → Agents & MCP** (*Agents and MCP enabled*). Off, every tool call is refused
  with `403 Agents are turned off on this VisioFirm install`, from MCP and
  from the chat panel alike, and the panel is hidden.
- **Images go where the model is.** With MCP, the images an agent looks at go
  to whichever model that agent uses.

The **MCP** switch in your own settings pauses every agent you connected.
Off, their calls are refused with `403 MCP is turned off in your VisioFirm
settings`; on again, they work at once, with no reconnecting, because their
tokens are kept. To stop one agent for good, disconnect it or revoke its
token.

## Tools

The same catalogue serves the assistant, MCP clients and
`GET /api/v1/agent/tools`. Destructive tools (**D**) return a dry run unless
called with `confirm: true`; the assistant asks you first, whatever the model passes. It
also asks before [other changes that overwrite](assistant.md#approve-reject-undo), such as those to
settings or classes; over MCP that is for your client to do. In `GET /api/v1/agent/tools`,
`asks_first` is true for every tool the assistant always asks about, and `destructive` for those with a dry run.

Suggestion writes are recorded as runs: `list_runs` lists them, `evaluate_run`
measures one against the Final annotations (with `baseline_run_id` for two
runs side by side), `list_evaluations` and `get_evaluation` read saved results,
and `uncertain_images` (or `next_task` with `order`) ranks images by
uncertainty. See [Model runs and evaluation](evaluation.md).

**Projects and images**

| Tool | | |
|---|---|---|
| `list_projects` | | Projects you can open, with type, classes and progress |
| `get_project` | | Type, classes, labelling guide, progress, class distribution, versions |
| `class_balance` | | Per class: annotations, images, share, sizes, whether it is short; imbalance ratio and suggested next steps ([below](#class-balance)) |
| `create_project` | | A project of any type, importing an upload (`upload_id`) when given; `ocr_language` sets an OCR project's language |
| `create_sample_project` | | A small project of drawings to practise on, some labelled and some with suggestions to check; the one the person already has when there is one |
| `import_upload` | | Add an upload's images or videos, archives and annotation files to a project |
| `inspect_upload` | | What an upload holds before it is imported: files by kind, files still arriving, and the classes its annotation files name, also in archives, with attributes for `create_project` |
| `discard_upload` | D | Delete an upload that was not imported |
| `list_images` | | List or sample images, filtered by status, class, confidence, box count, flags or origin |
| `view_image` | | The image with its annotations and suggestions drawn, each labelled `#id label confidence`; `crop` zooms. Lists the first 200 of them, or `limit`; `total` says how many there are |
| `get_annotations` | | One image's annotations and suggestions, as data; on a semantic segmentation project each mask's `pixels` and the image's `labelled_fraction`. The first 200 of each, or `limit`; `total` says how many there are |
| `delete_images` | D | Delete images with every annotation on them |
| `export_dataset` | | Build an export in a format of its type, a format per task (`tasks`), or `VISIOFIRM_JSONL` / `VISIOFIRM_PARQUET` with every task, field, timeline item, column and metadata; a tag with `ref`, splits, `unannotated` for the images that nobody annotated; returns a download link, good for a day, how many images it holds and leaves out (`contents`), and in `missing` the files that are gone and not in it. Its earlier name `export` still works |

**Detecting and labelling**

| Tool | | |
|---|---|---|
| `detect` | | Run the open-vocabulary detector on one image with any prompt, or your own weights (`mode`, `model`), for one `task`; saves nothing unless asked. Needs the right to annotate |
| `segment` | | Segment the object at some points or inside a rough box; a tight box, a polygon in segmentation projects, a turned box with its `rotation` in oriented box projects, or the pixel count in semantic segmentation projects, where `save_as_prediction` paints the pixels with that class. `mask` adds the mask as RLE, `box3d` a metric 3D box; `whole_object: false` takes the best-scored part |
| `run_preannotation` | | Start [pre-annotation](pre-annotation.md) over many images as a background job, on a `device` and with a `segmenter` you choose |
| `wait_job` | | Wait for a background job, up to 600 seconds per call |
| `write_predictions` | | Store proposed annotations on an image; never overwrites human annotations. Takes `keypoints: [[x, y, v], ...]`, `points` for polylines/points, and `attributes` for the class's attributes; `origin` says what proposed them, `run_id` adds them to a run |
| `save_annotations` | D | Replace the final annotations (or label maps) of one or more images, as a person's save does, or their suggestions; all images or none. For when you ask for final annotations: suggestions otherwise wait for your review. `draft` keeps what you give with a confidence as suggestions and does not mark the images reviewed; `if_match` refuses a stale write; `stage`, the one you read an image at, keeps a call sent again from accepting what the first one submitted; `ref` writes to a branch |
| `update_annotation` | | Move one annotation or suggestion, change its class, or change its `keypoints`, `points` or `attributes` |
| `delete_annotation` | D | Delete one annotation or suggestion |
| `delete_annotations` | D | Delete a set: some ids, some classes on some images, some frames of a video, one origin or run. On more than one image it needs the `review` scope |
| `relabel_annotations` | D | Give a set another (existing) class |
| `accept_predictions` | D | Turn suggestions into annotations: all of them, or some images, ids, classes, an origin, a `run_id` or a video |
| `discard_predictions` | D | Delete predictions: some images, ids, classes, an origin, a `run_id`, or below a confidence. On more than one image it needs the `review` scope |
| `classify_images` | | Classification projects: propose one class per image (`{"img.jpg": "cat"}`); `detect` there runs CLIP |
| `estimate_depth` | | 3D projects: an image's depth map (range in metres, camera), as a picture too with `preview`; `hfov` gives the lens's field of view; `all_images` estimates the whole project as a background job. Reading a depth map that exists needs `read`, estimating one `write` |
| `lift_box3d` | | 3D projects: a metric 3D box standing in a 2D box, fitted to the object inside it, or to its outline (`polygon`); saved as a suggestion if asked |
| `view_scene` | | 3D Scene projects: the scene from above, coloured by height, with its boxes and the pixel-to-metre transform |
| `convert_scene` | | 3D Scene projects: convert a scene's file again, when its conversion failed |
| `set_scene_up` | | 3D Scene projects: level a scene's view on another up axis, or flip it; boxes keep their coordinates |
| `scene_box` | | 3D Scene projects: one click at `[x, y, z]` or `[x, z]`; the box round the object there, saved as a suggestion if asked |
| `fit_scene_box` | | 3D Scene projects: a box shrunk or grown to the points inside it |

**Runs, evaluation and uncertainty**

| Tool | | |
|---|---|---|
| `list_runs` | | A project's model runs, newest first: model, version, parameters, who, when and counts |
| `get_run` | | One model run by id, with its parameters and counts |
| `evaluate_run` | | Evaluate a run against the Final set per task: per-class precision, recall, F1, AP, mAP@.5 and mAP@.5:.95, confusion matrix, per-image FP/FN, OCR detection F1, CER, WER and per-language accuracy; `baseline_run_id` compares two runs |
| `list_evaluations` | | Stored evaluations, newest first |
| `get_evaluation` | | One stored evaluation by id, with its run and optional baseline |
| `uncertain_images` | | Images to label next by uncertainty: `least_confident`, `margin`, or `no_predictions_above` a confidence `threshold` |

`write_predictions` takes `box3d` (`cx, cy, cz, length, width, height, yaw`, metres) in a 3D project,
`segmentation` polygons in a segmentation project, and just `label` in a classification project.
On an OCR task, a suggestion also takes `text`, `reading_order` and `text_meta`.

**OCR**

| Tool | | |
|---|---|---|
| `read_text` | | OCR an image with a local engine: every text region in reading order; nothing is stored |
| `ocr_region` | | OCR one region of an image, a box or a polygon in pixels; nothing is stored |
| `search_text` | | Find every annotation and suggestion in a project whose transcription contains some text |
| `set_reading_order` | | Set an image's text regions' reading order, 1..n, from their ids in order |

**Videos and tracking**

| Tool | | |
|---|---|---|
| `list_videos` | | A video project's videos, with keyframe and tracked frame counts |
| `get_video_tracks` | | Per class: keyframe frame numbers, and the spans holding tracked boxes with their origin |
| `get_frame_annotations` | | One frame's keyframe boxes and tracked suggestions, with ids, and its etag |
| `view_frame` | | One frame with its boxes and masks drawn |
| `detect_frame` | | The detector on one frame; nothing is saved. Needs the right to annotate |
| `segment_frame` | | The object at points or in a box on one frame, as a polygon mask; nothing is saved |
| `list_tracking_methods` | | `interpolate`, `flow`, `cv2` with the OpenCV trackers available, `sam2` with its models, `pose` with Ultralytics |
| `track_video` | | Track from the saved keyframes over a frame range, as a background job (boxes or, with `kind: keypoints`, skeleton joints); `output_type` and `bbox_padding_px` as in the editor; results are suggestions |
| `set_frame_annotations` | D | Replace one frame's boxes, masks or keypoints (it becomes a keyframe) and drop its suggestions; in a `draft`, what you give with a confidence stays a suggestion; `if_match` (that etag) refuses to replace what somebody changed since |
| `list_tracks` | | A video's persistent tracks: id, label, per-track attributes, frame spans |
| `create_track` | | Start a track on a video for one class, with optional per-track attributes |
| `update_track` | | Change a track's label, which all its objects get, and/or per-track attributes |
| `split_track` | | Split a track at a frame: the rest becomes a new track |
| `merge_tracks` | | Put all of a track on another one of its class; refused, with the frames, where both are on one |
| `delete_track` | D | Delete a track with all its objects and suggestions |
| `set_track_attribute` | | Set one attribute on a track: the whole track, one frame, until the next change or to the end |

To follow an object: `detect_frame` (or `segment_frame` in a video segmentation project) on its first
frame, `set_frame_annotations` to keep it as a keyframe, then `track_video` with `sam2` or a `cv2` tracker.
In a video segmentation project the tracker writes masks.

**Review**

| Tool | | |
|---|---|---|
| `flag_for_review` | | Ask a person to look at an image or one annotation, with a reason |
| `list_flags` | | Open review flags in a project |
| `resolve_flag` | | Close a flag once its question is answered |
| `list_annotation_sets` | | Who annotated an image on their own, each pass's state and objects (blind mode hides the others until you submit) |
| `compare_annotations` | | Match the submitted passes of an image object by object, with the agreement; `include_ai` adds the suggestions, `run_id` one run's |
| `save_annotation_set` | D | Your own pass of an image: start it, replace its annotations, and `submit` it |
| `delete_annotation_set` | D | Delete your pass, or as a reviewer anyone's |
| `list_comments` | | Comments on an image, or across the project: `unresolved`, `mentions_me`, `issues` |
| `add_comment` | | Comment on an image or reply in a thread; `@username` asks a member; `issue` files it as an issue under a category, `x` and `y` pin it |

**Team workflow** ([Teams and review](teams-and-review.md))

| Tool | | |
|---|---|---|
| `assign_images` | | Give images to people to annotate or review, or back to the pool; `split` shares them evenly |
| `next_task` | | Claim the next image of your queue (assigned first, then rework and what you have begun; the pool once nothing is assigned to you); `peek` only counts; `order` picks it by uncertainty (`least_confident`, `margin`, `no_predictions_above`) |
| `claim_image` | | Say you are working on an image, or `release` it; a claim never blocks a save |
| `skip_image` | | Leave an image of your queue, with a reason |
| `review_image` | | Accept a submitted image, or reject it with a comment that becomes an issue |

**Tasks, classes and the labelling guide**

| Tool | | |
|---|---|---|
| `list_annotation_types` | | What a task can be: each annotation type's media, scope, geometry, options and export formats |
| `list_tasks` | | A project's [tasks](tasks.md), in order, each with its type and classes; other tools take a task's key as `task` |
| `add_task` | | Add a task (boxes, rotated boxes, polygons, image classification) to an image project |
| `update_task` | | Rename a task, change its options or its place, or bring an archived one back |
| `delete_task` | D | Delete an empty task; with `archive`, archive one that holds annotations |
| `add_classes` | | Add classes |
| `rename_class` | D | Rename a class and everything carrying it |
| `merge_classes` | D | Fold some classes into one across all annotations |
| `delete_class` | D | Delete a class, and with `delete_annotations` its annotations |
| `reorder_classes` | | Put the classes in a new order (it numbers a YOLO export) |
| `request_class_change` | | Where the class list is locked, ask whoever decides for a change; nothing changes until they approve |
| `set_class_style` | | How one class, or every class by default, is drawn: colours, line width, fill opacity, outline or fill; and one class's key in the editor (`hotkey`) |
| `get_attributes` | | Each class's attribute schema and keypoint skeleton, or one class's |
| `set_attributes` | | Set a class's [attributes](attributes.md) schema and/or keypoint [skeleton](keypoints.md) template (a JSON template, the preset `coco17`, or null); with `if_match`, the version from `get_attributes`, it is refused if the schema changed since |
| `set_labeling_guide` | | Replace the project's labelling guide |

**Fields, metadata, columns and templates** ([Fields, metadata and custom columns](fields-columns.md), [Templates](templates.md))

| Tool | | |
|---|---|---|
| `get_schema` | | The project's `project.json`: tasks with classes and object attributes, item fields, custom columns and field weights; optionally a past version |
| `set_schema` | | Replace `project.json`; `dry_run: true` drafts a schema for review without saving. Destructive changes return an impact preview until `confirm: true` with `strategy` `archive` or `map`; with `if_match`, the version from `get_schema`, it is refused if the schema changed since |
| `add_field` | | Add or replace one item field (number, count, text, choice, multi, boolean, rating, date, datetime) |
| `delete_field` | D | Remove an item field; the dry run says how many answers it holds |
| `add_column` | | Add a custom grid column (at most 10): field, metadata, count, agreement, aggregate or suggestion stat |
| `update_column` | | Change a custom column's name, source, format, place or where it shows |
| `delete_column` | D | Delete a custom column and its values |
| `get_response` | | One item's answers: item field values and, on video, timeline events and segments |
| `write_response` | | Write an item's answers (validated; ETag-checked); `validate_only: true` only validates |
| `set_meta` | | Set read-only item metadata on one item or many by filename |
| `query_items` | | Query items with custom column filters and sorting, e.g. `where={"col.pedestrians__gte": 2}` |
| `list_templates` | | The built-in templates and saved custom ones; `key` for one template |
| `save_template` | | Save a template from a project's schema or a `project.json` document |
| `delete_template` | D | Delete a saved custom template |
| `create_project_from_template` | | Create a project from a template key with its tasks, item fields and columns |

**Data manager and analytics** ([Analytics and time tracking](analytics.md))

| Tool | | |
|---|---|---|
| `query_images` | | Query images with a structured filter tree (classes, attributes, tags, annotators, reviewers, status, stage, confidence, agreement, comments, size, origin, updated range, similarity, item fields, metadata, columns, AND/OR/NOT groups) and sorts (updated, confidence, agreement, uncertainty, objects, comments, similarity, columns); with a similarity rule the best match comes first |
| `bulk_images` | D | Start a background job on selected images or all matching a filter: assign, status, accept_predictions, discard_predictions, split, tag, flag, export or delete; destructive actions return a dry run unless `confirm: true` |
| `log_time` | | Report active seconds spent on one image visit (idle gaps above a minute are left out) |
| `project_analytics` | | Per person: images, objects, active time per image, accept/reject rates, agreement and accuracy; per day, in the time zone `tz` names: throughput, active time and suggestion decisions; `format: csv` for the tables |

**Webhooks** ([Webhooks](webhooks.md))

| Tool | | |
|---|---|---|
| `list_webhooks` | | The webhook subscriptions of a `project` or an `org`, and the documented event names |
| `list_webhook_deliveries` | | The delivery log of a `project`'s or an `org`'s webhooks: event, status, attempts, response, error, latency |
| `create_webhook` | D | Subscribe an address to a project's or a workspace's events |
| `update_webhook` | D | Change a webhook's address, events or name, or turn it off and on |
| `delete_webhook` | D | Delete a webhook and its delivery log |
| `send_webhook` | D | Send a test event now, or with `delivery_id` a past delivery again |

**Similarity**

| Tool | | |
|---|---|---|
| `build_similarity_index` | | Compute CLIP embeddings for the project's images (background job) |
| `find_similar` | | Images like an example image, or matching a text description. Needs the right to annotate |

**Settings and the project's life**

| Tool | | |
|---|---|---|
| `get_preferences`, `set_preferences` | | Your [display preferences](settings.md#display-preferences); `reset` puts them back to their defaults |
| `get_project_settings`, `update_project_settings` | | A project's [settings](settings.md#project-settings) |
| `archive_project` | D | Archive or unarchive (owners) |
| `set_project_visibility` | D | `organisation` or `private` (owners) |
| `transfer_project` | D | To a workspace you own, or a person's workspace (owners) |
| `delete_project` | D | Delete a project with its images, annotations and versions (owners) |

**Workspaces and the server** ([Teams and review](teams-and-review.md))

| Tool | | |
|---|---|---|
| `list_orgs` | | The workspaces you belong to; with `org`, its members and, for its owners, pending invitations |
| `create_org` | | Create a workspace; you own it |
| `set_member` | D | Add an existing account, or change a member's role (owners) |
| `remove_member` | D | Remove a member (owners) |
| `invite_member` | D | Invite one email address: an account is added at once, anyone else is put on the list of invitations (owners). Refused for a member: `set_member` changes a role. The answer never holds the link: to get one to pass on, a person invites the address under **Settings > Workspaces** |
| `cancel_invitation` | D | Cancel a pending invitation (owners) |
| `get_server_info` | | The server's version, device and models, depth models included, and the account the agent acts as |

**Versions and undo**

| Tool | | |
|---|---|---|
| `commit` | | Snapshot the annotations as a [dataset version](versions.md) |
| `list_commits` | | History, branches and tags, and how many images changed since the last version |
| `diff_versions` | | What changed between two versions (default: last commit against now) |
| `create_tag` | | Name a version so it can be exported reproducibly; `protected` where the server has protected tags |
| `delete_tag` | D | Delete a tag (the commit stays) |
| `undo_my_session` | D | Restore every image this agent session changed in a project |

**Jobs**

| Tool | | |
|---|---|---|
| `list_jobs` | | Your background jobs still running or queued |
| `cancel_job` | | Cancel one of them |

**Install administration**

Listed only to an install administrator's token with the `admin` scope, and
only while *Agents may use admin tokens* is on in the
[admin console](settings.md#the-admin-console) (off by default). Called
anyway, each answers with the reason it is refused.

| Tool | | |
|---|---|---|
| `admin_overview` | | Accounts, projects, storage, work per day (of one workspace with `org`, in the time zone `tz`), live jobs, what needs attention |
| `admin_users` | | Every account, its state, two-step sign-in and last sign-in |
| `admin_orgs`, `admin_projects`, `admin_storage` | | Workspaces, projects (names and sizes, not data), disk use |
| `admin_audit` | | The audit trail, by channel, period or text |
| `admin_set_signup` | | Open, invite-only or closed sign-up; whether two-step sign-in is required |
| `admin_user_action` | D | Disable or enable an account, reset its two-step sign-in, change administrators, sign it out |
| `list_incidents`, `get_incident` | | Unexpected errors, grouped; one with its traceback, latest event and breadcrumbs. See [Errors and incidents](../deployment/errors-and-incidents.md) |
| `set_incident_status` | | Resolve, ignore or reopen an incident |

### What agents are not given

An agent acts with your own permissions, within its token's scopes and
projects, and some things are deliberately not tools. They stay in the app,
the REST API, the SDK and the command line:

- **credentials**: passwords, two-step sign-in, passkeys, sessions, access
  tokens, API keys, and the assistant's own model keys and MCP setup. A
  language model that could make or read one could take over the account;
- **webhook signing secrets**: `create_webhook` never shows one. To check
  signatures, a person runs `visiofirm webhooks secret <id>`, which replaces
  the secret and prints the new one;
- **invitation links**, which let whoever holds one into the workspace:
  `invite_member` names one address and answers without the link. Inviting that
  address under **Settings > Workspaces** shows a link to copy;
- **webhook addresses in full**: tools show the server alone, as the rest often
  carries a receiver's own token;
- **the install's settings**, beyond what an administrator allows below;
- **files**: an agent has no disk on the server, so it works on uploads made
  in the chat, by the SDK or by the command line (`upload_id`).

A token limited to some projects is told of nothing else, whatever its scopes:
`list_projects`, `list_orgs`, `list_jobs` and `wait_job` leave out every other
project, its workspace and its jobs. It cannot manage a workspace, read
its members or administer the server.

An argument that is true or false takes a JSON boolean. `confirm: "false"`, or
any other text or number, is refused, so nothing is deleted by a misread word.
A dry run makes the same checks as the confirmed call: what it promises, the
call does, unless something changed in between.

### Class balance

`class_balance` (also `GET /api/v1/projects/{name}/class-balance`,
`Project.class_balance()` and `visiofirm balance`) answers *"is my dataset
balanced?"* with numbers:

- per class: accepted annotations, the images carrying it, suggestions still
  to review, its share, and its sizes by COCO's thresholds (small under
  32×32 px, medium under 96×96, large above); in a video project also the
  frames carrying it and its tracks (unbroken runs of frames);
- **under-represented** classes: none at all, under half the mean per class,
  or outnumbered 3:1 by the largest;
- the imbalance ratio (largest class over smallest), objects per labelled
  image, and how many images have no annotations;
- suggestions: label more of a short class (with an image holding one, to
  search for similar ones with `find_similar`), relabel or merge a tiny class,
  pre-annotate the unlabelled images, review pending suggestions.

The balance is for the whole project. An image keeps the split
`bulk_images` gave it (`action: split`) and an export honours it; the ratios
of `export_dataset` divide only the images without one.

## Check it works

Ask your agent something small: *"List my VisioFirm projects."* It should
call `list_projects`. If it says it has no VisioFirm tools:

- run `visiofirm-mcp doctor` with the same URL and token;
- check that an administrator has not turned agents off;
- restart the agent, or use its reload command;
- in Grok Build, a server defined in a project's own `.grok/config.toml`
  starts only in a trusted folder; `visiofirm-mcp install grok` registers it
  for your user instead, which needs no trust.

## Related

- [The assistant](assistant.md): the same tools in a panel inside VisioFirm
- [Account security](account-security.md#access-tokens): access tokens
- [REST API](../api/index.md): `/api/v1/agent/tools`, which any HTTP client
  can call
