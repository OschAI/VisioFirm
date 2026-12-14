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
    node tools/tutorial/record.mjs /tmp/vf-raw create annotate assist segment semantic threeD scenes \
    video display project security

# 4. Compress and write posters into docs/videos/
tools/tutorial/encode.sh /tmp/vf-raw docs/videos
```

Headless Chrome draws WebGL in software, so the 3D chapters spend long
stretches waiting for a frame. `encode.sh <raw> <out> --trim-idle` cuts every
still stretch down to half a second (`trim_idle.py`), leaving each caption on
screen long enough to read, and shifts the captions to match. `scenes` was
encoded that way.

The chapters share one instance and **run in order**: `create` makes the
project that `annotate` and `assist` work in, and `display` needs the
predictions `assist` left. Re-recording one on its own works only if the
earlier ones have already run. `project` archives, transfers and deletes the
seeded "Pilot Run" project, so it records once per seeded instance.
`scenes` creates its own 3D Scene project from `scenes/showroom.ply`, a synthetic
scan `seed.py` writes beside the manifest, and needs the `scenes` extra; it
records once per instance, or after deleting the "Showroom" project.
`semantic` creates its own Semantic Segmentation project, "Street Labels", from
four of the street images, and pre-annotates it with UperNet; it records once per
instance, or after deleting that project.
`security` runs on `localhost` rather than `127.0.0.1` (passkeys refuse an IP
address), with Chrome's virtual authenticator, and turns two-step sign-in off
again at the end so the later chapters can still sign in.

## The agent chapters

`assistant`, `mcp`, `grid`, `codex`, `chatProjects`, `chatImages` and
`chatVideo` use real models, so what they say and how long they take are what
a user gets:

* `assistant` and `grid` talk to `VF_LLM_URL` / `VF_LLM_MODEL` (Ollama's
  OpenAI-compatible endpoint by default). `grid` reuses the endpoint the
  `assistant` chapter added, and pre-annotates the seeded "City Survey".
* `mcp` needs the server started with `VISIOFIRM_MCP_HOME` pointing at a
  throwaway directory holding an empty `.claude/` (so Claude Code is detected
  and the registration lands there, not in your home), and the same path in
  `VF_MCP_HOME` for the recorder. It runs `claude -p` with only the
  `mcp__visiofirm` tools allowed. Set `CLAUDE_CONFIG_DIR` to a throwaway copy
  of your Claude Code credentials to keep the run out of your own profile.
* `chatProjects`, `chatImages` and `chatVideo` talk to the same endpoint, on
  the projects `seed.py` adds for them (Animal Photos, Harbour, Traffic Masks)
  and the earlier ones. `chatProjects` adds the endpoint itself, drops
  `street-cars.zip` (written beside the manifest: street images and a COCO
  file for most of them) on the panel, and deletes the project it made, so it
  can be recorded again on the same instance. The other two use the endpoint
  it added: record them after it, or add one in Settings first. They were recorded with
  `VF_LLM_MODEL=deepseek-v4.1-flash:1017-cloud`, which takes images.
* `codex` replays a terminal session captured beforehand as an asciicast
  (`VF_CODEX_CAST`, with its captions in `<cast>.markers.json`) through
  `terminal.html`. Capture it with `CODEX_HOME` pointing at a throwaway
  profile, and before `grid`, which works on the same project.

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
