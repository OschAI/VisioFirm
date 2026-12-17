# Command line

Two groups of commands share the `visiofirm` program. The first runs and
administers an install, on the machine that holds its data. The second talks
to a running server over its API, from any machine, the way `git` talks to a
remote.

```
visiofirm                        start the server and open a browser
visiofirm serve     [-i] ...     start the server, with options
visiofirm worker    [--pool]     run queued jobs in a separate process
visiofirm setup                  interactive first-run configuration
visiofirm doctor                 check the install
visiofirm config    show|set|path
visiofirm users     list|add|passwd|sign-out|reset-2fa|api-key
visiofirm workspaces list|invite
visiofirm projects  list|show|archive|unarchive|delete
visiofirm db        status|upgrade|import

visiofirm login     <server>     sign in to a server
visiofirm logout | whoami
visiofirm clone | pull | push
visiofirm status | log | diff | commit | tag
visiofirm prefs     [show|set|reset]
visiofirm create    <name>       a project, with its files
visiofirm uploads   send|status|import|discard
visiofirm assign | queue         hand images out; your queue
visiofirm preannotate | accept | discard
visiofirm runs | evaluate | evaluations | uncertainty
visiofirm flags | comments | sets | compare
visiofirm bulk | similar | depth | log-time
visiofirm tasks | schema | fields | columns | document | templates
visiofirm webhooks  list|create|update|secret|delete|test|redeliver|deliveries
```

`visiofirm --help` lists everything, every command takes `--help`, and
`visiofirm -V` prints the version. The MCP server is a separate program,
[`visiofirm-mcp`](#visiofirm-mcp).

The administration commands act on the install named by `VISIOFIRM_CACHE_DIR`
(and `VISIOFIRM_DATABASE_URL`, if set), so run them with the same environment
as the server. In Docker, prefix them with
`docker compose exec visiofirm`.

## Running the server

### `visiofirm`

With no command: start the server and open a browser. On a fresh install, with
no configuration file and no account, it runs `visiofirm setup` first when
there is a terminal to ask in. It takes the same flags as `serve`.

### `visiofirm serve`

| Flag | Meaning |
|---|---|
| `--host HOST` | bind address (default: from settings, `127.0.0.1`) |
| `--port PORT` | port (default: from settings, else the first free one from 8000) |
| `--no-browser` | do not open a browser window |
| `--log-level LEVEL` | `critical`, `error`, `warning`, `info` (default) or `debug` |
| `-i`, `--interactive` | ask for the address, port and browser behaviour before starting |

```bash
visiofirm serve --host 0.0.0.0 --port 8000 --no-browser
```

### `visiofirm worker`

Claims jobs from the Redis queue and runs them. It needs
`VISIOFIRM_JOB_BACKEND=redis` and the same database and media as the server.
See [Scaling](deployment/scaling.md).

| Flag | Meaning |
|---|---|
| `--redis-url URL` | the queue (default: `VISIOFIRM_REDIS_URL`) |
| `--pool NAME` | the queue to take jobs from (default `default`). Other pools exist only when a plugin routes jobs to them, for example `gpu`. |

### `visiofirm setup`

Asks for the settings that differ between installs: bind address and port,
SQLite or PostgreSQL, the device models run on, where background jobs go. It
then offers to create the first account. Answers are written to
`visiofirm.env` in the cache directory, readable by the owner only, because it
can hold a database password.

It needs a terminal. In a container or a script, use `visiofirm config set`.

### `visiofirm doctor`

Prints the Python version, the cache directory and whether it is writable, the
configuration file, the database backend and schema revision, the number of
accounts, the job backend, which optional components are installed (torch,
ultralytics, transformers, redis, psycopg and others), and the device and
precision inference would use, with the reason. Start here when something
does not work.

## `visiofirm config`

```bash
visiofirm config show                    # every setting, its value and where it came from
visiofirm config set port=9000 device=cuda
visiofirm config path                    # the file `set` writes
```

Keys may be written with or without the `VISIOFIRM_` prefix, in any case.
Values are validated before the file is written, so a typo cannot leave the
install unable to start. To go back to a default, delete the line from the
file `config path` prints. Environment variables override the file. Every key
is listed in [Configuration](configuration.md).

## `visiofirm users`

```bash
visiofirm users list
visiofirm users add --username alice --email alice@lab.local   # prompts for the rest
visiofirm users passwd alice
visiofirm users reset-2fa alice
visiofirm users sign-out alice
visiofirm users api-key alice
```

| Action | Arguments | Does |
|---|---|---|
| `list` | | every account: id, username, email, name, company, whether it has an API key and two-step sign-in. Never the key itself. |
| `add` | `--username`, `--email`, `--password`, `--first-name`, `--last-name`, `--company`, `--api-key` | creates an account and its personal workspace. Missing values are asked for; the password without echo. `--api-key` also issues an API key and prints it. |
| `passwd` | `USER`, `--password` | sets a new password (asked for without echo if omitted) and ends every session of the account |
| `reset-2fa` | `USER` | turns two-step sign-in off, for someone who lost both their authenticator and their recovery codes |
| `sign-out` | `USER` | ends every browser session of the account, for example after a lost laptop |
| `api-key` | `USER` | issues a new API key and prints it; the previous one stops working at once |

`USER` is a username or an email. Passwords are stored as argon2id hashes and
cannot be recovered; `passwd` is how access is restored. None of these
commands touches the account's access tokens; the account revokes those under
**Settings > Security**. See
[Account security](guides/account-security.md#when-someone-is-locked-out).

In a script, give every value as a flag: `add` asks for whatever is missing.

```bash
visiofirm users add --username alice --email alice@lab.local \
    --first-name Alice --last-name Doe --password "$ALICE_PASSWORD"
```

## `visiofirm workspaces`

```bash
visiofirm workspaces list                          # every workspace and its members
visiofirm workspaces invite lab-team bob --role editor
```

`invite WORKSPACE USER [--role owner|editor|viewer]` adds an account to a
workspace (default role `editor`), or changes its role. `WORKSPACE` is the
slug `list` shows. Roles are described in [Concepts](concepts.md#workspaces).
To invite someone without an account, make an invitation link under
**Settings > Organisations** or with the SDK's `invite`.

## `visiofirm projects`

```bash
visiofirm projects list              # every project: folder, name, type, workspace, progress
visiofirm projects show Streets      # classes, counts, class distribution, media folder
visiofirm projects archive Streets   # read-only for everyone
visiofirm projects unarchive Streets
visiofirm projects delete Streets    # asks first; -y / --yes does not
```

These act as the install's administrator, whatever workspace the project is
in. An archived project can still be read and exported; every write is refused
with `409 archived` until it is unarchived. `delete` removes the media,
annotations and history for good. The same actions are in the UI under the
project's [Danger zone](guides/settings.md#danger-zone).

## `visiofirm db`

```bash
visiofirm db status     # backend, schema revision, latest revision, paths
visiofirm db upgrade    # apply pending migrations and exit
visiofirm db import     # bring a pre-1.4 install into this one
```

Migrations also run when the server starts. `db upgrade` applies them without
serving, which is the safer order with more than one replica. `db import` is
described in [Upgrading](deployment/upgrading.md).

## Working with a server from another machine

These commands use the server's API, with an access token stored per server.

```bash
visiofirm login https://labels.example.com           # asks for username, password and, if on, the code
visiofirm clone Streets --ref v1 --format YOLO       # the dataset at a version, in ./Streets
cd Streets
visiofirm status
visiofirm push ../new_images                         # upload images to the project
visiofirm commit -m "Second pass"
visiofirm tag v2
visiofirm log
visiofirm diff v1 v2
visiofirm pull --ref v2                              # move the clone to another version
visiofirm logout
```

Every one of them takes `--server URL`; without it, the server of the clone
you are in, or the one you last signed in to. The commands that act on a
project also take `--project NAME`; without it, the project of the clone you
are in. With `--json` a command prints what the API returned, a change included
(`null` when it returns nothing). Those that start a job wait for it and show
how far it is; `--no-wait` prints the job's id, alone, and returns at once.
Progress, warnings and errors go to standard error, so standard output can be
read by a script.

### `visiofirm login`

```bash
visiofirm login http://localhost:8000
visiofirm login http://localhost:8000 --token vfp_...
echo "$PASSWORD" | visiofirm login http://localhost:8000 --username alice --password-stdin
```

| Flag | Meaning |
|---|---|
| `SERVER` | the server's address, e.g. `http://localhost:8000` |
| `--token TOKEN` | use an access token you made under **Settings > Security**, instead of a password |
| `--username NAME` | the username or email to sign in with |
| `--password-stdin` | read the password from standard input |

With a password, `login` signs in and creates an access token named
`CLI on <hostname>`. An account with two-step sign-in is asked for the
authenticator code, or a recovery code, after its password; without a terminal
to ask in, use `--token`. The token is stored in
`~/.config/visiofirm/credentials.json`, readable by the owner only
(`VISIOFIRM_CREDENTIALS` names another file). `VISIOFIRM_API_KEY` (or
`VISIOFIRM_TOKEN`), if set, is used instead of the stored token, as
[`Client.from_env()`](guides/python-sdk.md#clientfrom_env) does.

### `visiofirm logout` and `visiofirm whoami`

`logout [SERVER]` forgets the stored token and, if `login` created it,
revokes it on the server. A token you passed with `--token` stays valid.
`whoami` prints the account and the server.

### `visiofirm clone`

`clone PROJECT [DIRECTORY]` exports the project and unpacks it into
`DIRECTORY` (default: the project's name), which must be empty or absent.

| Flag | Meaning |
|---|---|
| `--ref REF` | a tag, branch or commit (default: the live annotations) |
| `--format FORMAT` | the export format (default `YOLO`); see [Exporting](guides/exporting.md) |

A clone records its server, project, ref and format in
`.visiofirm/config.json`, so the commands below need no arguments inside it.

### `visiofirm pull`

Exports again and replaces the clone's files. `--ref` moves it to another
version and `--format` to another format; both are remembered.

### `visiofirm push`

`push PATH [PATH ...]` uploads images (`.jpg`, `.jpeg`, `.png`, `.webp`,
`.avif`) given one by one or as directories, 25 per request. A file whose name
is already in the project is not added again.

### `visiofirm status`

The branch, its last commit, counts of commits, tags and branches, and how
many images changed since the last commit. Inside a clone it also says when
the server has commits the clone has not pulled.

### `visiofirm log`

The commit history, newest first, with tags and branches beside the commits.
`--ref REF` shows another branch; `-n`, `--limit N` (default 20).

### `visiofirm diff`

`diff BASE [TARGET]` lists, per image, the annotations added, removed,
relabelled and moved between two versions. `BASE` and `TARGET` are a tag,
branch or commit; `TARGET` defaults to `main`, the live annotations; `@empty`
as `BASE` compares with nothing. `-n`, `--limit N` (default 50) caps the
images listed; `--json` prints the raw result.

### `visiofirm commit`

Records the current annotations as a version.

| Flag | Meaning |
|---|---|
| `-m`, `--message TEXT` | required |
| `--branch NAME` | the branch to commit (default `main`); branches other than `main` need a plugin that enables them |
| `--allow-empty` | commit even if nothing changed |

### `visiofirm tag`

```bash
visiofirm tag                 # list tags
visiofirm tag v2              # tag main's last commit
visiofirm tag v2 <ref>        # tag a branch, tag or commit
visiofirm tag v2 --delete     # or -d
```

`--protected` makes a tag that cannot be moved or deleted; it needs a plugin
that enables protected tags, and the server refuses it with `403` otherwise. See
[Dataset versions](guides/versions.md).

### `visiofirm prefs`

```bash
visiofirm prefs                                          # show
visiofirm prefs set show_labels=true prediction_opacity=0.6
visiofirm prefs reset
visiofirm prefs shortcuts                                # the editors' actions and your keys
visiofirm prefs shortcuts tool.rect=x,shift+x            # change one; tool.rect= puts it back
```

Your [display preferences](guides/settings.md#display-preferences), the same
ones as **Settings > Annotation display**. A value is read as JSON when it
parses (`0.6`, `true`) and as text otherwise (`dashed`). `shortcuts` lists and
changes your [keyboard shortcuts](guides/settings.md#keyboard-shortcuts), which
`reset` leaves alone.

### `visiofirm admin`

```bash
visiofirm admin overview --days 7        # the console's numbers, as JSON
visiofirm admin users --search ada
visiofirm admin audit --channel mcp --limit 20
visiofirm admin signup invite --require-two-factor
visiofirm admin signup closed            # two-step sign-in stays required
```

The [admin console](guides/settings.md#the-admin-console)'s reads: `overview`,
`users`, `orgs`, `projects`, `storage` and `audit` (tables, or `--json`), and
`signup open|invite|closed` to set the sign-up policy. Two-step sign-in is
then required or not as before, unless `--require-two-factor` or
`--no-require-two-factor` says otherwise. For install
administrators: anyone else gets the API's reason and exit status 1.

### `visiofirm incidents`

```bash
visiofirm incidents list --status open --source job
visiofirm incidents show 66f82c2f4b35     # the latest event and its traceback
visiofirm incidents resolve 66f82c2f4b35  # also ignore, reopen
```

The admin console's [Incidents](deployment/errors-and-incidents.md): unexpected
errors, grouped. `list` takes `--status`, `--source`, `--search` (a request id
works) and `--limit`; `--json` prints what the API returned. For install
administrators: anyone else gets the API's reason and exit status 1.

### `visiofirm support-bundle`

```bash
visiofirm support-bundle                        # from this machine's install
visiofirm support-bundle --server https://labels.example -o bundle.zip
```

A zip of versions, settings, open incidents and logs, with tokens, passwords,
e-mails, the cache and home folders and media file names removed, to attach
to a bug report. With `--server`, an administrator fetches the server's.

### `visiofirm balance`

```bash
visiofirm balance --project Streets
# Class   Annotations  Images  Share  S/M/L      
# car     78           41      87%    12/50/16       
# bus     12           9       13%    0/4/8       short
#
# 50/64 images labelled, 1.76 per labelled image, imbalance 6.5:1
# - Label more 'bus': 12 (13%) against 78 'car'. Images similar to road_07.jpg may hold more of them.
visiofirm balance --json
```

The [class balance](guides/mcp.md#class-balance): per class the annotations,
the images (frames and tracks in a video project) carrying it, its share and
its sizes (small, medium, large), the short classes, and what to do next.

### `visiofirm create` and `visiofirm uploads`

```bash
visiofirm create Harbour --type "Bounding Box" --classes boat,buoy ./photos labels.zip
visiofirm create Invoices --type "Text Recognition (OCR)" --ocr-language fr scans/
visiofirm create Picks --template count_video_events --org field-lab clip.mp4 --fps 10
visiofirm uploads send ./big_folder                  # stage files; prints the upload's id
visiofirm uploads send ./big_folder --resume <id>    # carry on one that was cut short
visiofirm uploads status <id>                        # what arrived, whole or in part
visiofirm uploads import <id> --project Harbour
visiofirm uploads discard <id>
```

`create` takes images, videos, zips, folders and COCO or YOLO files
([Importing](guides/importing.md)), and a `--type` as **New project** names it
or a `--template` key. `uploads` does the same in steps, for an upload too large
to send twice.

### `visiofirm preannotate`, `accept` and `discard`

```bash
visiofirm preannotate --project Harbour --threshold 0.3    # predict on what is left to annotate
visiofirm preannotate --mode custom-model --model mine.pt --images a.jpg b.jpg
visiofirm accept --min-confidence 0.8 --dry-run            # how many it would be
visiofirm accept --min-confidence 0.8 --classes boat
visiofirm discard --max-confidence 0.2 --run-id <run-id>
visiofirm discard --yes                                    # every prediction there is
```

[Pre-annotation](guides/pre-annotation.md), and what becomes of its
predictions. `accept` and `discard` narrow to `--images`, `--classes`,
`--origin`, `--run-id` and `--task`, and `accept` to a `--video`; `--dry-run`
only counts. `discard` without any of them asks for `--yes`. `preannotate
--prompt "boat=small sailing boat"` tells the detector what to look for.

### `visiofirm assign` and `visiofirm queue`

```bash
visiofirm assign a.jpg b.jpg c.jpg --to ada --to tom --split   # shared out between them
visiofirm assign a.jpg --to rui --review                       # to review
visiofirm assign a.jpg                                         # back to the pool
visiofirm queue                     # 12 image(s) to annotate, 3 assigned to you; you submitted 40
visiofirm queue --review --next     # claim the next image to review, and print it
visiofirm queue --next --order least_confident   # label next by uncertainty (margin, no_predictions_above)
```

The [team workflow](guides/teams-and-review.md) from a terminal: hand images
out, and see where your queue stands. `--order` picks the next image by
uncertainty (`least_confident`, `margin` or `no_predictions_above` with
`--threshold`), optionally restricted to `--task` or `--run-id`.

### `visiofirm flags`, `comments`, `sets` and `compare`

```bash
visiofirm flags --project Harbour                    # what waits for a person
visiofirm flags add a.jpg "Is this a buoy?"
visiofirm flags resolve 12 "Yes"
visiofirm comments a.jpg --unresolved                # also --issues, --mentions-me
visiofirm comments add a.jpg "@rui the mast is cut off" --issue inaccurate_shape
visiofirm comments resolve 31                        # or reopen
visiofirm sets a.jpg                                 # each annotator's own pass
visiofirm compare a.jpg --ai                         # where they agree, predictions included
```

[Teams and review](guides/teams-and-review.md) and
[several annotators](guides/multiple-annotators.md) from a terminal.

### `visiofirm bulk`, `similar`, `depth` and `log-time`

```bash
visiofirm bulk split --set split=val --images a.jpg b.jpg
visiofirm bulk assign --set 'to=["ada","tom"]' --set split_evenly=true --filter filter.json
visiofirm bulk delete --images blurred.jpg --yes
visiofirm similar --build --project Harbour          # index the images once
visiofirm similar a.jpg
visiofirm similar --text "a boat at night" --limit 20
visiofirm depth --models --project Yard              # 3D projects
visiofirm depth a.jpg --model moge-2-vitb
visiofirm depth --all
visiofirm log-time a.jpg 45                          # seconds worked on it in another tool
```

`bulk` runs one action (`assign`, `status`, `accept_predictions`,
`discard_predictions`, `split`, `tag`, `flag`, `export`, `delete`) on
`--images`, on the images a [filter](guides/image-browser.md) file matches, or
with `--all` on every one. `--set KEY=value` gives the action's options, the
value read as JSON when it is JSON. `delete`, and `discard_predictions` with
`--all`, need `--yes`.

### `visiofirm runs`, `evaluate`, `evaluations` and `uncertainty`

```bash
visiofirm runs --project Cars                         # prediction runs, newest first
visiofirm runs --project Cars --kind preannotate --json
visiofirm evaluate <run-id> --project Cars            # metrics against the Final set
visiofirm evaluate <run-id> --project Cars --baseline <other-run-id> --iou 0.5 --confidence 0.3
visiofirm evaluate --evaluation 12 --project Cars --json
visiofirm evaluations --project Cars                  # the stored ones
visiofirm uncertainty --project Cars --order margin   # what to label next
```

[Prediction runs](guides/evaluation.md): every pre-annotation, detection,
tracker, agent and import write with its model, parameters and counts.
`evaluate` prints per-task precision, recall, F1, mAP@0.5 and mAP@0.5:0.95,
OCR detection F1, CER and WER, and the per-class table; `--baseline` compares
two runs, `--json` prints the full result with the confusion matrix and
per-image FP/FN counts. `uncertainty` ranks the images by their predictions:
`least_confident`, `margin`, or `no_predictions_above` with `--threshold`.

### `visiofirm tasks`

```bash
visiofirm tasks --project Streets
# Key      Task     Type            Classes
# objects  Objects  box             car, bus
# signs    Signs    polygon         stop
# weather  Weather  classification  sunny, rain
visiofirm tasks --archived --json
visiofirm tasks --add signs --type polygon --name Signs --classes stop,yield
visiofirm tasks --update signs --name "Road signs" --position 0
visiofirm tasks --update signs --archive              # or --restore
visiofirm tasks --remove signs                        # an empty one; --archive for one with work in it
```

The project's [tasks](guides/tasks.md): each one's key (what `--task`-style
arguments of the API and SDK take), name, annotation type and classes.
`--archived` lists the archived ones too. `--config KEY=value` sets an option of
the task's type.

### `visiofirm schema`

```bash
visiofirm schema person --project Poses --task pose
# Attribute  Type    Options             Required  Hotkey
# occluded   bool                        Alt+1
# activity   select  Standing, Walking  yes
visiofirm schema person --project Poses --task pose --set schema.json
visiofirm schema person --project Poses --task pose --json
```

A class's [attributes](guides/attributes.md) and keypoint
[skeleton](guides/keypoints.md). `--set FILE` reads a JSON object with
`attributes` and/or `skeleton` (`"coco17"`, a template object, or `null`) and
replaces what it names; `--task` picks the task holding the class.

### `visiofirm document`

```bash
visiofirm document --project Picks > project.json     # the project's project.json
visiofirm document --versions                         # its history; --version 3 prints one
visiofirm document --apply project.json --dry-run     # what would change
visiofirm document --apply project.json --note "Add weather"
```

The whole [schema](guides/fields-columns.md) as one file: tasks, classes,
attributes, fields and columns. A change that would lose answers is listed and
refused until `--confirm`; `--strategy map` carries over what it can instead of
archiving it.

### `visiofirm templates`, `fields`, `columns` and `response`

```bash
visiofirm templates                       # the built-in and saved project.json templates
visiofirm templates --show count_video_events
visiofirm templates --save "Dock survey" --project Harbour   # or --from-file project.json
visiofirm templates --delete dock-survey
visiofirm fields --project Picks          # item fields
visiofirm fields --project Picks --add field.json --position 0
visiofirm fields --project Picks --remove road_type --confirm --strategy archive
visiofirm columns --project Streets       # custom grid columns
visiofirm columns --project Streets --add column.json
visiofirm columns --project Streets --remove pedestrians
visiofirm response 12 --project Picks --json
visiofirm response 12 --project Picks --write answer.json
visiofirm response 12 --project Picks --write answer.json --validate-only
```

[Fields, metadata and custom columns](guides/fields-columns.md) and
[templates](guides/templates.md) from the terminal: item fields, custom
columns, the template gallery, and one item's answers (fields, video events and
segments). `--write FILE` takes `values`, `events` and `segments`;
`--validate-only` reports blocking and warning issues without saving.

### `visiofirm ocr`

```bash
visiofirm ocr sign.jpg --project Signs --language en     # read one image, print the text
visiofirm ocr sign.jpg --region 10,20,240,30 --json      # read one box
visiofirm ocr --search 60606 --project Signs             # search the transcriptions
visiofirm ocr --preannotate --engine rapidocr            # OCR every pending image, as predictions
```

Reads text with a local engine ([OCR projects](guides/ocr.md)): RapidOCR
with PP-OCRv5 ONNX by default, docTR or Tesseract. `--language` (repeatable)
takes BCP-47 codes, `--granularity` is `word`, `line` or `block`, and
`--no-wait` returns the pre-annotation job id at once. `--task` names one OCR
task of several.

### `visiofirm videos` and `visiofirm track`

```bash
visiofirm videos --project Traffic                     # id, frames, fps, keyframes, tracked frames
visiofirm track 3 --project Traffic --to 120           # CSRT from the first keyframe to frame 120
visiofirm track 3 --method interpolate --from 0 --to 300
visiofirm track 3 --tracker kcf --keyframes            # restart on every keyframe in the range
visiofirm track 3 --method sam2 --device cuda --no-wait
```

The boxes saved on frames in the range are the keyframes. `--method` is
`cv2` (the default; `--tracker` names the OpenCV tracker), `interpolate` or
`sam2`; `--output mask` stores `sam2`'s outlines and `--padding PX` grows each
keyframe's box first. It waits for the job, printing the frames done as it goes, and reports
how many frames got boxes; the
results are predictions to review in the [video editor](guides/video.md).

### `visiofirm webhooks`

```bash
visiofirm webhooks --project Harbour                 # or --org field-lab for an organisation's
visiofirm webhooks create --project Harbour --url https://receiver.example/hook --events annotations.saved
visiofirm webhooks update 3 --project Harbour --events "annotations.saved,issue.*" --disable
visiofirm webhooks secret 3 --project Harbour        # replace the signing secret and print the new one
visiofirm webhooks test 3 --project Harbour
visiofirm webhooks deliveries 3 --project Harbour --status failed
```

[Webhooks](guides/webhooks.md) from a terminal. A signing secret is shown once,
when it is made.

## `visiofirm-mcp`

The MCP server that lets an external agent work in VisioFirm is installed
with the `visiofirm-mcp` package and has its own program:

```
visiofirm-mcp                     stdio server, what an agent launches
visiofirm-mcp serve [--http]      run the server; --http for remote clients
visiofirm-mcp clients             which agents are installed here, with snippets
visiofirm-mcp install <client>    register with an agent; --all for every one found
visiofirm-mcp uninstall <client>
visiofirm-mcp bundle              build a desktop extension (.mcpb)
visiofirm-mcp doctor              check the URL, the token and the tools
```

It reads `--url`, `--api-key` and `--project`, or `VISIOFIRM_URL`,
`VISIOFIRM_API_KEY` and `VISIOFIRM_PROJECT`. The simplest setup is from
**Settings > Assistant & MCP**, which writes the configuration with a new
token filled in. See [MCP and your own agents](guides/mcp.md).
