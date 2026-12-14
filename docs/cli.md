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
are in.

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
(`VISIOFIRM_CREDENTIALS` names another file). `VISIOFIRM_TOKEN`, if set, is
used instead of the stored token.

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
```

Your [display preferences](guides/settings.md#display-preferences), the same
ones as **Settings > Annotation display**. A value is read as JSON when it
parses (`0.6`, `true`) and as text otherwise (`dashed`).

### `visiofirm admin`

```bash
visiofirm admin overview --days 7        # the console's numbers, as JSON
visiofirm admin users
visiofirm admin audit --channel mcp --limit 20
visiofirm admin signup invite --require-two-factor
```

The [admin console](guides/settings.md#the-admin-console)'s reads: `overview`,
`users`, `orgs`, `projects`, `storage` and `audit` (tables, or `--json`), and
`signup open|invite|closed` to set the sign-up policy. For install
administrators: anyone else gets the API's reason and exit status 1.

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
`sam2`. It waits for the job and reports how many frames got boxes; the
results are predictions to review in the [video editor](guides/video.md).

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
