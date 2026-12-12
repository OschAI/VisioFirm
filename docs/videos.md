# Video tutorials

Six short screencasts covering a dataset from nothing to labelled. They are
webm, a minute or so each, and have no soundtrack. The narration is in
captions, a separate WebVTT file beside each video (`<name>.vtt`), so it can be
turned off rather than being burned into the picture. Watched in order they are a
single tutorial; the last one ends on the keyboard and mouse reference.

They are produced by a script rather than recorded by hand
([tools/tutorial/](https://github.com/OschAI/VisioFirm/tree/main/tools/tutorial)),
so they can be regenerated whenever the interface changes instead of slowly
going stale. The boxes drawn in them are not placed by eye either: the images
come from a COCO sample, and the recorder drives the mouse from COCO's own
ground-truth boxes and outlines, so every annotation lands on a real object.

## 1. Creating a project

Name, description, classes — typed or picked from the 80 COCO classes — then
the annotation type and your images. The annotation type cannot be changed
afterwards, which is the one decision worth slowing down for; see
[Concepts](concepts.md#projects).

<video src="videos/create.webm" poster="videos/create.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/create.vtt" srclang="en" label="English" default></video>

## 2. Annotating by hand

Opening a project, reading the editor, drawing boxes, fixing a wrong class,
undoing, saving, and moving through the set. Covered in writing in
[Annotating](guides/annotating.md).

<video src="videos/annotate.webm" poster="videos/annotate.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/annotate.vtt" srclang="en" label="English" default></video>

## 3. Annotating with AI

The part that saves the time: run a detector across the whole project, use the
confidence slider to decide how much of it you even look at, accept the rest
in one go with Blind Trust, and correct what is left. Covered in writing in
[Pre-annotation](guides/pre-annotation.md).

<video src="videos/assist.webm" poster="videos/assist.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/assist.vtt" srclang="en" label="English" default></video>

## 4. One-click segmentation

A polygon from a single click, segmented on the server. Covered in writing in
[Annotating](guides/annotating.md#one-click-annotation).

<video src="videos/segment.webm" poster="videos/segment.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/segment.vtt" srclang="en" label="English" default></video>

## 5. Annotating in 3D

Depth from one photograph, a one-click 3D box in metres, turning it, and the
point cloud you can orbit. Covered in writing in
[3D bounding boxes](guides/three-d.md).

<video src="videos/threeD.webm" poster="videos/threeD.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/threeD.vtt" srclang="en" label="English" default></video>

## 6. Video and tracking

Clips come in as frames with a timeline. Annotate one, then let a tracker
carry the boxes through the rest. Ends with the shortcut reference.

<video src="videos/video.webm" poster="videos/video.jpg" controls
       width="100%" playsinline preload="none"><track kind="captions"
       src="videos/video.vtt" srclang="en" label="English" default></video>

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

`cocosample/` is a COCO sample — images plus `annotations/instances_*.json`.
The seeder reads the ground truth out of those annotation files, so the
recorder knows where every object in every frame is; see the note above. The
chapters share one instance and run in order, because the first one creates
the project the rest annotate.
