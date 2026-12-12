# Tutorial recordings

The webm screencasts in `docs/videos/` are produced here, not edited by hand.
Re-record them when the interface changes.

```bash
# 1. A throwaway instance. The API key lands in <cache>/demo-session.json
#    once it is up -- written to a file rather than stdout because uvicorn
#    logs on the same stream and has truncated it mid-line before now.
python tools/tutorial/serve_demo.py /tmp/vf-demo 8951 &
KEY=$(python -c "import json;print(json.load(open('/tmp/vf-demo/demo-session.json'))['key'])")

# 2. Seed the projects the later chapters open, and write the target manifest.
python tools/tutorial/seed.py http://127.0.0.1:8951 "$KEY" cocosample /tmp/targets.json

# 3. Record. One .webm per chapter; omit the names to record all of them.
VF_BASE=http://127.0.0.1:8951 VF_TARGETS=/tmp/targets.json \
    node tools/tutorial/record.mjs /tmp/vf-raw create annotate assist segment threeD video

# 4. Compress and write posters into docs/videos/
tools/tutorial/encode.sh /tmp/vf-raw docs/videos
```

The chapters share one instance and **run in order**: `create` makes the
project that `annotate` and `assist` work in. Re-recording one on its own
works only if the earlier ones have already run.

## Where the coordinates come from

Images come from a COCO sample, and COCO ships ground-truth boxes for every
one of them. `seed.py` extracts those into a manifest, and `record.mjs` turns
them into screen coordinates through the page's own `toCanvasCoords`, so a
box lands on the object at whatever zoom the canvas happens to be at.

Earlier takes picked positions as fractions of the viewport and drew boxes
around empty road. A demo that annotates nothing is worse than no demo.

## cinema.mjs

What makes the result watchable rather than a raw capture: a visible cursor,
click ripples, chapter cards, a spotlight ring, the keyboard reference card,
and the push-in on whatever control is being used. It drives CSS on the page
itself, so all of that lands in the recording and no video editor is involved.

Captions are not drawn on the page. `say()` times them, and `record.mjs`
writes them beside each video as `<name>.vtt` (plus `<name>.chapters.vtt`
for a recording with several chapters), which `encode.sh` copies along. A
player shows them as a text track, so a viewer can turn them off.

Two things to know about it:

* **Never push in before clicking or dragging on the annotation canvas.** The
  canvas maps a pointer event with `clientX - rect.left`, and `rect` is the
  *transformed* rect while the canvas's own pixel space is not scaled, so
  under a 1.35x push-in every canvas click lands 1.35x away from where it
  looks like it landed. Buttons and form controls are fine. Zoom *after* the
  click, to show the result.
* **A navigation throws the injected overlay away.** Call `dressStage` again
  after one. The helpers are null-safe, so a missed re-dress costs the clip
  its cursor rather than aborting the recording.
