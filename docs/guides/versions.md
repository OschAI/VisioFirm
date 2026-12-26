# Dataset versions

VisioFirm keeps the history of a project's annotations the way git keeps the
history of code. You **commit** the annotations as they are now, **tag** a
commit you will want again (`v1`, `reviewed-2026-12`), see what changed
between two versions with **diff**, and **export** a tag at any later time to
get exactly the same dataset.

Versions are worked with from the command line, the REST API and agents;
the web interface reads and edits the live annotations only.

## What a version holds

Annotations are versioned, with the tasks and classes they were made in. Images
do not change once uploaded, so a commit records, for every image, its
annotations at that moment.

- Each image's annotations are stored once, by the hash of their content, so
  an image that did not change costs nothing in a new commit, and a project
  of thousands of images commits in moments.
- Suggestions are not part of a commit. Only annotations are (including
  suggestions a person has accepted), because a version is meant to be
  something you would train on.
- `main` is the live annotations, the ones the editor changes. A commit
  snapshots `main` and moves it forward.
- A **tag** names one commit for good. Exporting from a tag gives the same
  files every time.

## From the command line

The examples are a real session against a project called *Harbour*, with
output as the commands print it. Only paths are shortened.

Sign in once per server. The token is kept in
`~/.config/visiofirm/credentials.json` (or the file `VISIOFIRM_CREDENTIALS`
names), readable only by you:

```
$ echo "$PASSWORD" | visiofirm login http://127.0.0.1:8000 --username demo --password-stdin
✓ Signed in to http://127.0.0.1:8000 as demo
Token stored in ~/.config/visiofirm/credentials.json

$ visiofirm whoami
demo on http://127.0.0.1:8000
```

Without `--password-stdin`, `login` asks for the username, the password and,
if it is on, the two-step sign-in code. `--token vfp_...` signs in with an
access token instead, which is the way for scripts and for accounts with
two-step sign-in where no one can type the code. `visiofirm logout` forgets
the token and, if `login` created it, revokes it on the server.

**Clone** downloads the dataset, images and labels, in the export format you
name, into a folder that remembers where it came from:

```
$ visiofirm clone Harbour harbour --format YOLO
✓ Cloned Harbour@main (YOLO, 13 files) into ~/datasets/harbour

$ cd harbour
$ visiofirm status
! 6 image(s) changed since the last commit

Harbour on http://127.0.0.1:8000
clone: ~/datasets/harbour at main (YOLO)
main: no commits yet
0 commit(s), 0 tag(s), 1 branch(es)
```

Inside a clone the project and the server are implied: the folder holds
`.visiofirm/config.json` with both. Elsewhere, pass `--project` and
`--server`.

**Commit** and **tag**:

```
$ visiofirm commit -m "First pass"
✓ [main ef261c652e] First pass

$ visiofirm tag v1
✓ Tagged ef261c652e as v1
```

Then someone reviews the project in the editor: a *car* was really a
*person*, and one box was too loose. **Diff** shows exactly that, against
`v1`:

```
$ visiofirm diff v1

v1 → main
images_changed: 2  added: 0  removed: 0  relabeled: 1  moved: 1
a.jpg
  relabeled car → person
b.jpg
  moved     car
```

A box whose class changed while it stayed in place (overlap of 0.9 or more)
counts as *relabeled*; one of the same class that shifted (overlap of 0.3 or
more) as *moved*; anything else as *added* and *removed*. `diff` compares any
two versions: tags, commits, `main` (the live annotations, the default for
the second one) or `@empty`, the dataset before anything was labelled.
`--json` prints the same as data, with the boxes, for a script or a CI check.

Commit the review and tag it:

```
$ visiofirm commit -m "Review: relabel and tighten"
✓ [main 6ec81e386b] Review: relabel and tighten

$ visiofirm tag v2
✓ Tagged 6ec81e386b as v2

$ visiofirm log
6ec81e386b (main, v2) Review: relabel and tighten
    human  2026-12-12T20:56:05  6 images, 7 annotations
ef261c652e (v1) First pass
    human  2026-12-12T20:55:56  6 images, 7 annotations
```

The second line of each entry says who made the commit, `human` or
`agent:<session>` for a commit an agent made with the `commit` tool, then
when, and the size of the dataset it records.

**Pull** refreshes a clone, or moves it to another version. A training run
that must be reproducible pulls a tag:

```
$ visiofirm pull --ref v1
✓ Pulled Harbour@v1 (YOLO, 13 files)
```

**Push** uploads new images to the project, for labelling. It sends images
only; see [Importing data](importing.md) for annotation files and videos.

```
$ visiofirm push ~/new/dock-cam-0412.jpg
✓ Pushed 1 of 1 image(s) to Harbour
```

Committing when nothing changed is refused
(`Nothing to commit: the annotations match the last commit`) unless you pass
`--allow-empty`.

| Command | |
|---|---|
| `visiofirm login <server>` | Sign in: `--username` with `--password-stdin`, or `--token`; interactive otherwise |
| `visiofirm logout [server]` | Forget the stored token, and revoke it if `login` created it |
| `visiofirm whoami` | Who you are signed in as, and where |
| `visiofirm clone <project> [dir]` | Download the dataset at `--ref` (default: the live annotations) in `--format` (default `YOLO`; also `COCO`, `PASCAL_VOC`, `CSV` and the others in [Exporting](exporting.md)) |
| `visiofirm pull` | Refresh a clone, or move it with `--ref`; `--format` changes the format |
| `visiofirm push <paths…>` | Upload images, files or folders |
| `visiofirm status` | Where the clone and `main` are, and how many images changed since the last commit |
| `visiofirm commit -m <message>` | Record the annotations as a version; `--allow-empty` commits even if nothing changed |
| `visiofirm tag` | List tags |
| `visiofirm tag <name> [ref]` | Tag `ref` (a tag or a commit; default: the last commit on `main`) |
| `visiofirm tag -d <name>` | Delete a tag |
| `visiofirm log` | History, newest first; `-n` limits it (default 20), `--ref` starts elsewhere |
| `visiofirm diff <base> [target]` | What changed; `-n` limits the images described (default 50), `--json` for data |

Every command takes `--server`; those that work on a project take
`--project`. `VISIOFIRM_TOKEN` in the environment overrides the stored token.

Tag names use letters, digits, `-`, `_`, `.` and `/`, up to 120 characters,
and may not start with `.` or `/`.

## From the API

The same operations are under `/api/v1/projects/{name}/versions`:

| Endpoint | |
|---|---|
| `GET .../versions` | `head`, `uncommitted_images`, and the number of commits, branches and tags |
| `POST .../versions/commits` | Commit: `{"message": "...", "allow_empty": false}` |
| `GET .../versions/commits?ref=&limit=` | History from a ref (default `main`), up to 10,000 |
| `GET .../versions/commits/{sha}` | One commit |
| `GET .../versions/refs?kind=` | Branches and tags (`kind`: `branch` or `tag`) |
| `POST .../versions/tags` | Tag: `{"name": "v3", "ref": "main"}` |
| `DELETE .../versions/tags/{tag}` | Delete a tag |
| `GET .../versions/diff?from=&to=&limit=` | Summary, relabel counts, and per-image changes for up to `limit` images (default 200, at most 5,000) |

```bash
VF=http://localhost:8000/api/v1
KEY=vfp_...

curl -s -X POST "$VF/projects/Harbour/versions/commits" -H "Authorization: Bearer $KEY" \
  -H 'Content-Type: application/json' -d '{"message":"Nightly"}'

curl -s "$VF/projects/Harbour/versions/diff?from=v1&to=v2&limit=0" -H "Authorization: Bearer $KEY"
# {"from":"v1","to":"v2","summary":{"images_changed":2,"added":0,"removed":0,"relabeled":1,"moved":1},
#  "relabels":{"car->person":1},"images":[]}
```

Two more places take a version:

- **Reading annotations at a version:**
  `GET .../images/{filename}/annotations?ref=v1`.
- **Exporting a version:** `POST .../exports` with `"ref": "v1"`, which is
  what `clone` and `pull` do:

```bash
curl -s -X POST "$VF/projects/Harbour/exports" -H "Authorization: Bearer $KEY" \
  -H 'Content-Type: application/json' -d '{"format":"COCO","ref":"v1"}' -o harbour-v1.zip
```

## From agents

Agents have `commit`, `list_commits`, `diff_versions` and `create_tag` as
[tools](mcp.md#tools). Their commits are credited to the agent's session in
the log.

## Branches and protected refs

The core versions `main` only. Branches beyond `main`, merging them, and
protected tags and branches are options that need a plugin enabling them.
Without one, `commit --branch <name>` and `tag --protected` are refused:

```
$ visiofirm tag v3 --protected
✗ Protected branches and tags is not available on this server
  feature: protected_refs
```

## Related

- [Exporting](exporting.md): the formats a version can be exported in
- [Command line](../cli.md) · [REST API](../api/index.md)
