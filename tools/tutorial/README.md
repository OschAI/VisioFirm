# The films of the documentation

The films that show VisioFirm at work are played by a script and recorded
while it plays, never edited by hand. Record them again when a page changes.

```bash
node tools/tutorial/record.mjs --dry            # play all chapters, record nothing
node tools/tutorial/record.mjs --dry review     # one of them
node tools/tutorial/record.mjs <folder>         # record all of them into <folder>
node tools/tutorial/record.mjs <folder> review  # one again; the others stay
```

The **dry run** plays the same chapters without a pause. It ends with exit code
1 when a button is gone, a page has an error, or something that a chapter shows
does not happen, so it says when a page has moved away from its film. All of
them take a few minutes.

A recording leaves in `<folder>`, for each chapter, `<id>.webm`, `<id>.jpg` (a
picture to show before it plays) and `<id>.vtt` (its captions); `index.json`,
which lists the films with their length; and `CREDITS.md`, which says whose
pictures they show. A page with a film has to show those credits or link to them.

## What it needs

- Python with VisioFirm and its `inference`, `depth` and `scenes` extras, and
  `visiofirm-mcp`. `PYTHON` names another one than `.venv/bin/python`.
- `npm install`, `npx playwright install chromium`, and `ffmpeg`.
- The first time, the network: photographs, a clip and models are fetched into
  `VF_WORK` (a folder in the temporary folder by default) and Hugging Face's
  cache, and are there the next time. `VF_WEIGHTS` names a folder of VisioFirm's
  own weights that exists already.

## How it works

| File | What it has |
|---|---|
| `record.mjs` | the command: goes through the chapters, lists what it made |
| `chapters/` | one file for each film, and `index.mjs` with their order |
| `stage.mjs` | what a chapter can do: find, click, type, wait, caption |
| `editing.mjs`, `playing.mjs`, `asking.mjs`, `terminal.mjs` | the same for the image editor, the video editor, the assistant and a command line |
| `film.mjs`, `encode.mjs`, `credits.mjs`, `hidden.mjs` | recording one chapter, cutting and compressing it, whose pictures it shows, what is not to be seen |
| `servers.mjs`, `serve.py`, `projects.py`, `seed.py` | a server of its own for each chapter, with the projects it asks for |
| `material.py`, `pictures.json` | the photographs and the clip, with their authors, licences and what is on them |
| `cinema.mjs`, `encode.sh`, `trim_idle.py` | the pointer, captions and spotlight, and the encoder; VisioFirm Enterprise records with them too |

Every chapter starts its own server in a throwaway folder, so any of them can be
recorded alone, and none sees what another one did.

## Writing a chapter

- Find things by role and name, as a person does: `s.button('Approve')`.
- Wait for what happens, never for a time: `s.sees()`, `until()`, and
  `s.takes()` for a model's work, of which the wait is cut out. `s.hold()` and
  the time to read a caption are for the viewer, and are nothing in a dry run.
- Captions are short, plain sentences, in the words of the page
  ([DESIGN.md](../../docs/DESIGN.md)). A film is 20 to 60 seconds long.
- Show only pictures that are in `pictures.json` with their licence, the drawn
  harbour and the scan that `seed.py` makes. Another one makes `CREDITS.md` fail.
- Say what is real. Detection, segmentation, depth and tracking run while the
  film is made. No language model does: what the assistant says is prepared in
  the chapter, the tools that it calls are VisioFirm's own, and a caption says so.
- Never push in (`zoomTo`) before a click on the canvas: the page is scaled
  then, and the click lands beside what it shows.

The boxes are drawn where the objects are: COCO has the outline of everything on
its photographs, and the editor itself says where that is on the screen.

## Where they go

The films, their captions, `index.json` and `CREDITS.md` go into `public/videos/`
of the documentation site, which has its own repository; none are kept here. Two
things made from the same pictures are, and each is made by one command:

```bash
python tools/tutorial/readme_clips.py <folder>            # docs/media/*.webp, the clips of the main README
python -m tools.tutorial.previews $VF_WORK/pictures       # visiofirm/static/img/*_logo.mp4, the previews of project types
```

The first cuts its clips out of the films by the second: look at its times when a
film has changed, and copy the folder's `CREDITS.md` to `docs/media/`. The credits
of the second are in `visiofirm/static/img/CREDITS.md`.
