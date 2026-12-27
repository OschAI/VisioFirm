# FAQ and troubleshooting

Start with `visiofirm doctor` when something does not work. It prints the
cache directory and whether it is writable, the database and its schema
revision, the installed optional components, and the device models will run
on, with the reason.

## Installing

### Which package do I install?

`pip install -U visiofirm` gives the platform: the API, the UI and storage.
Pre-annotation, tracking, one-click segmentation and depth need the model
stack:

```bash
pip install -U "visiofirm[inference]"     # torch, transformers: Grounding DINO, RT-DETR, SAM 2, depth
pip install -U "visiofirm[ultralytics]"   # the above plus the YOLO models
pip install -U "visiofirm[all]"           # inference, PostgreSQL, Redis queue, plots; not ultralytics
```

The extras are listed in [Getting started](getting-started.md#install).

### The YOLO models are missing from the model menu

They come from Ultralytics, which is an optional extra because of its AGPL-3.0
licence, and `all` does not include it. Install it where the models run (the
server, or the workers) and restart:

```bash
pip install -U "visiofirm[ultralytics]"
```

`visiofirm doctor` lists `ultralytics` as installed once it is there. See
[AI pre-annotation](guides/pre-annotation.md).

### CSRT and other video trackers are missing, or VisioFirm stops at `libxcb.so.1`

An extra brought another OpenCV, which overwrote VisioFirm's. `visiofirm doctor` prints the command that brings it
back; see [Getting started](getting-started.md#bring-back-the-video-trackers).

### PyTorch does not see my GPU

`pip` may install a CPU-only build of torch, or one built for another CUDA
version. Install the torch build for your CUDA version first, using the
command the PyTorch website gives for your system, then install
`visiofirm[inference]`, which keeps the torch it finds. `visiofirm doctor`
should then print `Device cuda`. Check that `nvidia-smi` works if it does not.

### I have no GPU

Everything works on the CPU, more slowly. The default device, `auto`, falls
back to the CPU when no GPU is found; `VISIOFIRM_DEVICE=cpu` forces it. Smaller
models (`yolo26n.pt`, `rtdetr-v2-r18`, Grounding DINO *tiny*) keep
pre-annotation usable. On Apple silicon, `auto` picks `mps`.

### Can it run without internet access?

Yes, once the models are on disk; the pages themselves load nothing from the
internet. Models are downloaded on first use into two places:

- `weights/` in the cache directory: YOLO and SAM checkpoints, the depth model;
- the Hugging Face cache (`~/.cache/huggingface`, or `$HF_HOME`): Grounding
  DINO, RT-DETR, SAM 2 and the CLIP model used for similarity search.

On a machine with internet access, run each model you need once, then copy
both folders to the same places on the offline machine and start it with
`HF_HUB_OFFLINE=1`, so the Hugging Face libraries do not try the network:

```bash
HF_HUB_OFFLINE=1 visiofirm serve --no-browser
```

VisioFirm already reads the cache before asking the Hub, so a cached model
loads at once even without that variable; it saves the wait for a network
timeout on a model that is not cached.

## Running

### The port is already in use

With no port configured, VisioFirm takes the first free port from 8000. With
one configured, choose another:

```bash
visiofirm serve --port 9000            # this time
visiofirm config set port=9000         # from now on
```

### Where is my data?

Everything lives in one cache directory:

| Platform | Path |
|---|---|
| Linux | `~/.cache/visiofirm_cache` |
| macOS | `~/Library/Caches/visiofirm_cache` |
| Windows | `%LOCALAPPDATA%\visiofirm_cache` |

It holds `visiofirm.db` (accounts, projects, annotations), `projects/<name>/`
(the images and videos), `weights/`, `visiofirm.env`, `secret.key` and
`logs/visiofirm.jsonl`.
Set `VISIOFIRM_CACHE_DIR` before the first start to have it elsewhere, for
example on a larger disk or a Docker volume. `visiofirm db status` prints the
paths in use. A backup is a copy of
the whole directory, taken while the server is stopped; with PostgreSQL, a
`pg_dump` plus a copy of `projects/`, and of the object storage if a plugin
keeps the media there.

Restore a backup to the place it was taken from: the database names each image
and video by its whole path. A copy opened anywhere else still leads to the
original files. To try another version, start it with an empty directory and
import an export of the project.

### Someone forgot their password

There is no self-service reset. An administrator on the server sets a new one,
which also signs the account out everywhere:

```bash
visiofirm users passwd alice
```

For a lost authenticator and lost recovery codes, `visiofirm users reset-2fa
alice`. See [Account security](guides/account-security.md#when-someone-is-locked-out).

### The passkey buttons are missing

Browsers allow passkeys only over HTTPS with a domain name, or at `localhost`.
At `http://127.0.0.1:8000` or a LAN address they are hidden. Open
`http://localhost:8000` on your own machine; for a server, put TLS in front of
it ([nginx](deployment/nginx.md)) and use its domain name. A passkey made at one
address does not work at another.

### Can I put it on the network for a team?

Bind to all interfaces, put a TLS proxy in front, and mark cookies secure:

```bash
visiofirm config set host=0.0.0.0 secure_cookies=true
```

Then create accounts with `visiofirm users add`. See
[Deployment](deployment/index.md).

### Something went wrong: what do I send?

An error message ending in *(incident 66f82c2f4b35)* names an incident an
install administrator can open under **Admin console > Incidents**, with the
traceback and what led to it. To report a bug, run `visiofirm support-bundle`
on the server and attach the zip after a look: tokens, passwords, e-mail
addresses and file names are already removed. See
[Errors and incidents](deployment/errors-and-incidents.md).

## Labelling

### Some files were not uploaded

The upload summary lists every skipped file and why: an unsupported type, an
unreadable image or video, a name already in the project, or a file over
`VISIOFIRM_MAX_UPLOAD_BYTES`. Images may be `.jpg`, `.jpeg`, `.png`, `.webp`
or `.avif`; videos `.mp4`, `.avi`, `.mov` or `.mkv`; archives `.zip` or
`.tar`. Rename a file whose name is taken, or convert it, and upload it again.
See [Importing data](guides/importing.md).

### Pre-annotation finished but I see no suggestions

The editor hides suggestions below the **Minimum confidence** of its
suggestions filter (0.40 by default, set per project under **Project
settings > Pre-annotation**). The button above the canvas says how many are
shown, e.g. `0 of 12 predictions`; open it and lower the slider. If the count
is `0 of 0`, the model found nothing it could match to your classes: a
pretrained model keeps only detections whose class name matches one of yours,
so try an open-vocabulary model or a lower detection threshold. The job's
result (`by_class`) says what each run produced. See
[Annotating](guides/annotating.md#suggestions).

### Saving fails with "This project is archived"

An archived project is read-only for everyone: reads and exports work, every
write is refused with `409 archived`. An owner unarchives it from the project's
**Danger zone**, or on the server:

```bash
visiofirm projects unarchive MyProject
```

### The export fails or is empty

An export contains only annotated images; a project with none answers "No
annotated images to export". Suggestions are not exported until they are
accepted, so accept or save them first. Each setup type exports to its own
formats ([Exporting](guides/exporting.md)). To export a past state, pass a tag
or commit as `ref` ([Dataset versions](guides/versions.md)).

## Agents

### An agent or MCP client cannot connect

Check these in order:

1. `visiofirm-mcp doctor --url http://localhost:8000 --api-key vfp_...` checks
   the address, the token and the tools in one go.
2. The token is valid: listed under **Settings > Security**, not revoked, not
   expired, and covering the project you are asking about (a token limited to
   other projects gets `404`).
3. MCP access is on for your account under **Settings > Assistant & MCP**.
4. An administrator has not turned agents off for the install under
   **Admin console > Agents & MCP**.
5. The address is one the agent's machine can reach: `127.0.0.1` on the
   server means the server itself, not your laptop.

See [MCP and your own agents](guides/mcp.md).

## Upgrading and storage

### How do I upgrade?

```bash
pip install -U visiofirm
visiofirm
```

Database migrations run at startup. With more than one replica, run
`visiofirm db upgrade` once before starting them. `visiofirm db status` says
whether anything is pending. A pre-1.4 install is converted on its first start;
see [Upgrading](deployment/upgrading.md).

### How do I move to PostgreSQL?

Install the extra and point the database URL at an empty database:

```bash
pip install -U "visiofirm[postgres]"
visiofirm config set database_url='postgresql+psycopg://visiofirm:secret@db.lab.local:5432/visiofirm'
visiofirm db upgrade
```

That starts an empty install. There is no built-in copy of an existing SQLite
database into PostgreSQL; an install upgraded from before 1.4 can be imported
straight into PostgreSQL by setting the URL before its first start. See
[PostgreSQL](deployment/postgres.md).
