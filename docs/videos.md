# Video tutorials

Four short screencasts of VisioFirm doing the things you will do first.
They are webm, under a minute each, and have no soundtrack — the captions
carry the narration, so they work with the sound off.

They are produced by a script rather than recorded by hand
([tools/tutorial/](https://github.com/OschAI/VisioFirm/tree/main/tools/tutorial)),
so they can be regenerated whenever the interface changes instead of slowly
going stale.

## A tour

What a project is, and how you get from the dashboard into the editor.

<video src="videos/tour.webm" poster="videos/tour.jpg" controls
       width="100%" playsinline preload="none"></video>

## Drawing annotations

Picking a class, drawing boxes, and approving an image.
Covered in writing in [Annotating](guides/annotating.md).

<video src="videos/annotate.webm" poster="videos/annotate.jpg" controls
       width="100%" playsinline preload="none"></video>

## Creating a project

Name, classes, annotation type, and your images. The annotation type cannot
be changed afterwards, which is the one decision worth slowing down for —
see [Concepts](concepts.md#projects).

<video src="videos/create.webm" poster="videos/create.jpg" controls
       width="100%" playsinline preload="none"></video>

## Annotating in 3D

Depth estimated from a single photograph, lifted into a point cloud, with
metric boxes placed in it. Covered in writing in
[3D bounding boxes](guides/three-d.md).

<video src="videos/threeD.webm" poster="videos/threeD.jpg" controls
       width="100%" playsinline preload="none"></video>

## Re-recording them

```bash
python tools/tutorial/serve_demo.py /tmp/vf-demo 8950 &
python tools/tutorial/seed.py http://127.0.0.1:8950 "$API_KEY" tools/tutorial/samples
node tools/tutorial/record.mjs /tmp/vf-raw
tools/tutorial/encode.sh /tmp/vf-raw docs/videos
```

The recordings run against a throwaway instance with its own cache
directory, so they never touch real projects.
