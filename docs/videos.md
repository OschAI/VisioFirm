# Video tutorials

Sixteen short screencasts, from an empty install to a labelled dataset, then
the settings, sign-in security, the assistant and outside agents. They are
webm, one to two minutes each, with no soundtrack. The narration is in
captions, a WebVTT file beside each video (`<name>.vtt`), so it can be turned
off rather than being burned into the picture.

They are produced by a script rather than recorded by hand
([tools/tutorial/](https://github.com/OschAI/VisioFirm/tree/main/tools/tutorial)),
so they can be regenerated whenever the interface changes. The boxes drawn in
them are not placed by eye either: the images come from a COCO sample, and the
recorder drives the mouse from COCO's own ground-truth boxes and outlines, so
every annotation lands on a real object. The assistant, Claude Code and Codex
chapters are real runs against a real model, not scripted replies.

## Labelling

### 1. Creating a project

Name, description, classes (typed or picked from the 80 COCO classes), the
annotation type, then the data: images, a folder, or an archive. The
annotation type cannot be changed afterwards; see
[Concepts](concepts.md#projects) and [Importing data](guides/importing.md).

<video src="videos/create.webm" poster="videos/create.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/create.vtt" srclang="en" label="English" default></video>

### 2. Annotating by hand

The image browser (status filter, search), the editor's tools and class
buttons, drawing boxes, fixing a wrong class, undo, saving, moving through the
set, and the keyboard reference. See [Annotating](guides/annotating.md) and
[The image browser](guides/image-browser.md).

<video src="videos/annotate.webm" poster="videos/annotate.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/annotate.vtt" srclang="en" label="English" default></video>

### 3. Annotating with AI

Run RT-DETRv2 across the whole project, use the confidence filter to decide
how much of it you look at, accept the rest in one go with
**Accept predictions**, and correct what is left. See
[Pre-annotation](guides/pre-annotation.md) and [Models](guides/models.md).

<video src="videos/assist.webm" poster="videos/assist.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/assist.vtt" srclang="en" label="English" default></video>

### 4. One-click segmentation

A polygon from a single click, segmented by SAM 2.1 on the server. See
[Annotating](guides/annotating.md#one-click-annotation).

<video src="videos/segment.webm" poster="videos/segment.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/segment.vtt" srclang="en" label="English" default></video>

#### Semantic segmentation

A class for every pixel: UperNet labels four street photographs, and the map
is corrected with one-click fills, the brush with **Unlabelled only**, and the
fill bucket. See [Semantic segmentation](guides/semantic-segmentation.md).

<video src="videos/semantic.webm" poster="videos/semantic.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/semantic.vtt" srclang="en" label="English" default></video>

### 5. Annotating in 3D

Depth from one photograph with MoGe-2, a one-click 3D box in metres, turning
it, and the point cloud you can orbit. See
[3D bounding boxes](guides/three-d.md).

<video src="videos/threeD.webm" poster="videos/threeD.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/threeD.vtt" srclang="en" label="English" default></video>

### 6. Video and tracking

Clips come in as frames with a timeline. Annotate one frame, select a range
on the timeline, and let a tracker carry the boxes through it. See
[Video](guides/video.md).

<video src="videos/video.webm" poster="videos/video.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/video.vtt" srclang="en" label="English" default></video>

## Settings and security

### 7. Display preferences

The editor's **Display** menu: fade or thicken annotations, choose how
predictions are outlined, show confidences, all applied as you change them;
then the settings page and *Reset to defaults*. See
[Settings](guides/settings.md#display-preferences).

<video src="videos/display.webm" poster="videos/display.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/display.vtt" srclang="en" label="English" default></video>

### 8. Project settings

The labelling guide, classes (add, reorder, rename), the annotation layout,
and the Danger zone on a throwaway project: visibility, archive and
unarchive, transfer, delete. See [Settings](guides/settings.md#project-settings).

<video src="videos/project.webm" poster="videos/project.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/project.vtt" srclang="en" label="English" default></video>

### 9. Account security

A passkey and a sign-in with it alone, two-step sign-in with an authenticator
app and recovery codes, the session list, and a read-only access token scoped
to one project. See [Account security](guides/account-security.md).

<video src="videos/security.webm" poster="videos/security.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/security.vtt" srclang="en" label="English" default></video>

## Agents

### 10. The assistant

Connect an OpenAI-compatible model (here Ollama), then ask it to label from
the editor: tool calls as they happen, predictions credited to the
assistant, an approval before anything destructive, and *Undo*. See
[The assistant](guides/assistant.md).

<video src="videos/assistant.webm" poster="videos/assistant.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/assistant.vtt" srclang="en" label="English" default></video>

### 11. Your own agent, over MCP

Turn MCP on, register VisioFirm with Claude Code in one click, and watch it
label an image on its own subscription. See [MCP](guides/mcp.md).

<video src="videos/mcp.webm" poster="videos/mcp.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/mcp.vtt" srclang="en" label="English" default></video>

### 12. A whole project, from the grid

The assistant pre-annotates every image, rejects one class across the
project, then deletes two chosen boxes on one image, each destructive step
approved first.

<video src="videos/grid.webm" poster="videos/grid.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/grid.vtt" srclang="en" label="English" default></video>

### 13. Codex, in the terminal

The same work from Codex over MCP: one command to register VisioFirm, then a
request in plain words, with each destructive call allowed on screen.

<video src="videos/codex.webm" poster="videos/codex.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/codex.vtt" srclang="en" label="English" default></video>

### 14. A project, from the chat

A zip dropped on the assistant becomes a Bounding Box project, its COCO file
attached. The model answers *"is it balanced?"* from the class balance and
says what to do; the same table is in the project's Overview. It adds a
class, removes one (after the approval card), changes the annotation layout,
which the editor shows, and deletes the project (another approval). The
model is DeepSeek V4.1 Flash through Ollama. See
[The assistant](guides/assistant.md#give-it-files).

<video src="videos/chatProjects.webm" poster="videos/chatProjects.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/chatProjects.vtt" srclang="en" label="English" default></video>

### 15. Every image project, by asking

The same model labels four kinds of project: boxes in a Bounding Box project,
rotated boxes in an Oriented Bounding Box one, an outline in a Segmentation
one, and a class for every image of a Classification one. Everything lands
as predictions. See [The assistant](guides/assistant.md#every-project-type).

<video src="videos/chatImages.webm" poster="videos/chatImages.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/chatImages.vtt" srclang="en" label="English" default></video>

### 16. 3D and video, by asking

A 3D box in metres from a detector's 2D box and the depth map, then a car
found on one frame of a clip, kept as a keyframe and followed with SAM 2.1,
first as boxes and then as masks in a Video Segmentation project.

<video src="videos/chatVideo.webm" poster="videos/chatVideo.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/chatVideo.vtt" srclang="en" label="English" default></video>

## Re-recording them

```bash
# A throwaway instance with its own cache directory; it never touches real projects.
python tools/tutorial/serve_demo.py /tmp/vf-demo 8951 &
# The key is written to /tmp/vf-demo/demo-session.json once the server is up.
KEY=$(python -c "import json;print(json.load(open('/tmp/vf-demo/demo-session.json'))['key'])")

python tools/tutorial/seed.py http://127.0.0.1:8951 "$KEY" cocosample /tmp/targets.json
VF_BASE=http://127.0.0.1:8951 VF_TARGETS=/tmp/targets.json \
    node tools/tutorial/record.mjs /tmp/vf-raw
tools/tutorial/encode.sh /tmp/vf-raw docs/videos
```

`cocosample/` is a COCO sample: images plus `annotations/instances_*.json`.
The seeder reads the ground truth out of those files, so the recorder knows
where every object in every frame is. The chapters share one instance and run
in order, because the first one creates the project the next ones annotate.
The agent chapters need more: see
[tools/tutorial/README.md](https://github.com/OschAI/VisioFirm/tree/main/tools/tutorial).
