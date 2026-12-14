# MCP and your own agents

[MCP](https://modelcontextprotocol.io/) (Model Context Protocol) lets an AI
agent discover and call tools on a server. Through it, an agent you already
use (Claude Code, Codex, Grok Build, Qwen Code, opencode, Hermes, Claude
Desktop and others), on the subscription you already have, can work on your
VisioFirm projects:

- look at an image with its boxes drawn and numbered, so it can say
  "#3 is a cyclist, not a person";
- run VisioFirm's detector with any prompt, or its segmenter at a point;
- write **predictions**, which a person reviews before they count;
- flag what it is unsure of, merge or rename classes, keep the labelling
  guide;
- commit and tag [dataset versions](versions.md).

<video src="../videos/mcp.webm" poster="../videos/mcp.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="../videos/mcp.vtt" srclang="en" label="English" default></video>

The screencast turns MCP on, lets VisioFirm register itself with Claude Code,
shows the snippet for an agent on another machine, and then has Claude Code,
in a terminal, label an image. Its boxes arrive as predictions credited to
that agent.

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
claude mcp add -s user visiofirm -e VISIOFIRM_URL=http://localhost:8000 -e VISIOFIRM_API_KEY=vfp_YOUR_TOKEN -- uvx --from git+https://github.com/OschAI/visiofirm-mcp.git visiofirm-mcp
```

**Codex** (CLI and app)

```bash
codex mcp add visiofirm --env VISIOFIRM_URL=http://localhost:8000 --env VISIOFIRM_API_KEY=vfp_YOUR_TOKEN -- uvx --from git+https://github.com/OschAI/visiofirm-mcp.git visiofirm-mcp
```

**Grok Build**

```bash
grok mcp add -s user -e VISIOFIRM_URL=http://localhost:8000 -e VISIOFIRM_API_KEY=vfp_YOUR_TOKEN visiofirm -- uvx --from git+https://github.com/OschAI/visiofirm-mcp.git visiofirm-mcp
```

**Qwen Code**, in `~/.qwen/settings.json` (Gemini CLI, Cursor, Windsurf,
LM Studio and Claude Desktop take the same `mcpServers` entry in their own
files):

```json
{
  "mcpServers": {
    "visiofirm": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/OschAI/visiofirm-mcp.git", "visiofirm-mcp"],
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
      "command": ["uvx", "--from", "git+https://github.com/OschAI/visiofirm-mcp.git", "visiofirm-mcp"],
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
    - git+https://github.com/OschAI/visiofirm-mcp.git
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
pip install git+https://github.com/OschAI/visiofirm-mcp.git

export VISIOFIRM_URL=http://localhost:8000 VISIOFIRM_API_KEY=vfp_...
visiofirm-mcp clients              # which agents are installed here
visiofirm-mcp install claude-code
visiofirm-mcp install --all        # every agent detected on this machine
visiofirm-mcp doctor               # check the URL, the token and the tools
```

`doctor` prints what it found:

```
✓ VisioFirm 1.3.3 at http://localhost:8000
✓ signed in as demo
✓ 39 tools: list_projects, get_project, list_images, view_image, ...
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

<video src="../videos/codex.webm" poster="../videos/codex.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="../videos/codex.vtt" srclang="en" label="English" default></video>

`visiofirm-mcp install codex` registers the server, then `codex` works on the
project: here it pre-annotates, rejects a class and deletes chosen boxes.
`visiofirm-mcp` marks each destructive tool as such (MCP's
`destructiveHint`), and Codex asks before running one, showing the
arguments. The non-interactive `codex exec` has no one to ask, so use the
interactive `codex` for anything that deletes.

## Settings

| Flag | Environment | |
|---|---|---|
| `--url` | `VISIOFIRM_URL` | VisioFirm's address (default `http://localhost:8000`) |
| `--api-key` | `VISIOFIRM_API_KEY` | An access token (`vfp_…`) or an account API key |
| `--project` | `VISIOFIRM_PROJECT` | Default project, so tools need not name it |
| `--source` | `VISIOFIRM_MCP_SOURCE` | Where uvx and pip get the server: a PyPI name, a git URL or a path (default: `git+https://github.com/OschAI/visiofirm-mcp.git`) |
| `--launcher` | | For `install`: `local` (the copy installed here, the default) or `uvx` |
| | `VISIOFIRM_MCP_LOG` | Log level on stderr (default `WARNING`) |

Set `VISIOFIRM_MCP_SOURCE` on the VisioFirm server too: it decides what the
*Install the MCP server* button installs and what the snippets launch.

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

- **Predictions, not ground truth.** Agents write predictions. Turning them
  into annotations is a separate, destructive tool, and the usual place to do
  it is the editor.
- **Dry runs first.** Every destructive tool returns what it *would* do,
  and changes nothing, unless the agent passes `confirm: true`. The
  [assistant](assistant.md) turns that into an Approve / Reject prompt.
- **Undo by session.** `undo_my_session` puts back every image the session
  changed, except those a person has edited since.
- **One switch for the install.** An administrator can turn agents off under
  **Settings → Administration** (*Agents*). Off, every tool call is refused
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
called with `confirm: true`; the assistant asks you first.

**Projects and images**

| Tool | | |
|---|---|---|
| `list_projects` | | Projects you can open, with type, classes and progress |
| `get_project` | | Type, classes, labelling guide, progress, class distribution, versions |
| `class_balance` | | Per class: annotations, images, share, sizes, whether it is short; imbalance ratio and suggested next steps ([below](#class-balance)) |
| `create_project` | | A project of any type, importing an upload (`upload_id`) when given |
| `import_upload` | | Add an upload's images or videos, archives and annotation files to a project |
| `list_images` | | List or sample images, filtered by status, class, confidence, box count, flags or origin |
| `view_image` | | The image with its annotations and predictions drawn, each labelled `#id label confidence`; `crop` zooms |
| `get_annotations` | | One image's annotations and predictions, as data; on a semantic segmentation project each mask's `pixels` and the image's `labelled_fraction` |
| `delete_images` | D | Delete images with every annotation on them |
| `export_dataset` | | Build an export (YOLO, COCO, PASCAL_VOC, CSV, MASK, KITTI_3D, NUSCENES; a tag with `ref`; splits) and return a download link |

**Detecting and labelling**

| Tool | | |
|---|---|---|
| `detect` | | Run the open-vocabulary detector on one image with any prompt; saves nothing unless asked |
| `segment` | | Segment the object at some points or inside a rough box; a tight box, a polygon in segmentation projects, a turned box with its `rotation` in oriented box projects, or the pixel count in semantic segmentation projects, where `save_as_prediction` paints the pixels with that class |
| `run_preannotation` | | Start [pre-annotation](pre-annotation.md) over many images as a background job |
| `wait_job` | | Wait for a background job, up to 600 seconds per call |
| `write_predictions` | | Store proposed annotations on an image; never overwrites human annotations |
| `update_annotation` | | Relabel or move one annotation or prediction |
| `delete_annotation` | D | Delete one annotation or prediction |
| `delete_annotations` | D | Delete a set: some ids, some classes on some images, one origin |
| `relabel_annotations` | D | Give a set another (existing) class |
| `accept_predictions` | D | Turn predictions into annotations |
| `discard_predictions` | D | Delete predictions: some images, ids, classes, an origin, or below a confidence |
| `classify_images` | | Classification projects: propose one class per image (`{"img.jpg": "cat"}`); `detect` there runs CLIP |
| `estimate_depth` | | 3D projects: an image's depth map (range in metres, camera) |
| `lift_box3d` | | 3D projects: a metric 3D box standing in a 2D box, fitted to the object inside it; saved as a prediction if asked |
| `view_scene` | | 3D Scene projects: the scene from above, coloured by height, with its boxes and the pixel-to-metre transform |
| `scene_box` | | 3D Scene projects: one click at `[x, y, z]` or `[x, z]`; the box round the object there, saved as a prediction if asked |
| `fit_scene_box` | | 3D Scene projects: a box shrunk or grown to the points inside it |

`write_predictions` takes `box3d` (`cx, cy, cz, length, width, height, yaw`, metres) in a 3D project,
`segmentation` polygons in a segmentation project, and just `label` in a classification project.

**Videos and tracking**

| Tool | | |
|---|---|---|
| `list_videos` | | A video project's videos, with keyframe and tracked frame counts |
| `get_video_tracks` | | Per class: keyframe frame numbers, and the spans holding tracked boxes with their origin |
| `get_frame_annotations` | | One frame's keyframe boxes and tracked predictions, with ids |
| `view_frame` | | One frame with its boxes and masks drawn |
| `detect_frame` | | The detector on one frame; nothing is saved |
| `segment_frame` | | The object at points or in a box on one frame, as a polygon mask; nothing is saved |
| `list_tracking_methods` | | `interpolate`, `cv2` with the OpenCV trackers available, `sam2` with its models |
| `track_video` | | Track from the saved keyframes over a frame range, as a background job; results are predictions |
| `set_frame_annotations` | D | Replace one frame's boxes or masks (it becomes a keyframe) and drop its predictions |

To follow an object: `detect_frame` (or `segment_frame` in a video segmentation project) on its first
frame, `set_frame_annotations` to keep it as a keyframe, then `track_video` with `sam2` or a `cv2` tracker.
In a video segmentation project the tracker writes masks.

**Review**

| Tool | | |
|---|---|---|
| `flag_for_review` | | Ask a person to look at an image or one annotation, with a reason |
| `list_flags` | | Open review flags in a project |
| `resolve_flag` | | Close a flag once its question is answered |

**Classes and the labelling guide**

| Tool | | |
|---|---|---|
| `add_classes` | | Add classes |
| `rename_class` | D | Rename a class and everything carrying it |
| `merge_classes` | D | Fold some classes into one across all annotations |
| `delete_class` | D | Delete a class, and with `delete_annotations` its annotations |
| `reorder_classes` | | Put the classes in a new order (it numbers a YOLO export) |
| `set_class_style` | | How one class, or every class by default, is drawn: colours, line width, fill opacity, outline or fill |
| `set_labeling_guide` | | Replace the project's labelling guide |

**Similarity**

| Tool | | |
|---|---|---|
| `build_similarity_index` | | Compute CLIP embeddings for the project's images (background job) |
| `find_similar` | | Images like an example image, or matching a text description |

**Settings and the project's life**

| Tool | | |
|---|---|---|
| `get_preferences`, `set_preferences` | | Your [display preferences](settings.md#display-preferences) |
| `get_project_settings`, `update_project_settings` | | A project's [settings](settings.md#project-settings) |
| `archive_project` | D | Archive or unarchive (owners) |
| `set_project_visibility` | D | `organisation` or `private` (owners) |
| `transfer_project` | D | To an organisation you own, or a person's workspace (owners) |
| `delete_project` | D | Delete a project with its images, annotations and versions (owners) |

**Versions and undo**

| Tool | | |
|---|---|---|
| `commit` | | Snapshot the annotations as a [dataset version](versions.md) |
| `list_commits` | | History, branches and tags |
| `diff_versions` | | What changed between two versions (default: last commit against now) |
| `create_tag` | | Name a version so it can be exported reproducibly |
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
| `admin_overview` | | Accounts, projects, storage, work per day, live jobs, what needs attention |
| `admin_users` | | Every account, its state, two-step sign-in and last sign-in |
| `admin_orgs`, `admin_projects`, `admin_storage` | | Organisations, projects (names and sizes, not data), disk use |
| `admin_audit` | | The audit trail, by channel, period or text |
| `admin_set_signup` | | Open, invite-only or closed sign-up; whether two-step sign-in is required |
| `admin_user_action` | D | Disable or enable an account, reset its two-step sign-in, change administrators, sign it out |

### Class balance

`class_balance` (also `GET /api/v1/projects/{name}/class-balance`,
`Project.class_balance()` and `visiofirm balance`) answers *"is my dataset
balanced?"* with numbers:

- per class: accepted annotations, the images carrying it, predictions still
  to review, its share, and its sizes by COCO's thresholds (small under
  32×32 px, medium under 96×96, large above); in a video project also the
  frames carrying it and its tracks (unbroken runs of frames);
- **under-represented** classes: none at all, under half the mean per class,
  or outnumbered 3:1 by the largest;
- the imbalance ratio (largest class over smallest), objects per labelled
  image, and how many images have no annotations;
- suggestions: label more of a short class (with an image holding one, to
  search for similar ones with `find_similar`), relabel or merge a tiny class,
  pre-annotate the unlabelled images, review pending predictions.

Projects have no stored train/validation split (splits are chosen at
export), so the balance is for the whole project.

Passwords, passkeys, two-step sign-in, sessions and tokens have no tool and
need a signed-in browser.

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
