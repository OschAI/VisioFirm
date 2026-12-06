# Command line

```
visiofirm                       start the server and open a browser
visiofirm setup                 interactive first-run configuration
visiofirm serve   [-i] …        start the server, with options
visiofirm worker                run queued jobs in a separate process
visiofirm config  show|set|path
visiofirm users   list|add|passwd|api-key
visiofirm workspaces list|invite
visiofirm projects list|show|delete
visiofirm db      status|upgrade|import
visiofirm doctor                check the install
```

`visiofirm --help` lists everything, and every subcommand takes `--help`.

## `visiofirm`

With no arguments: start the server and open a browser. On a fresh install
with no configuration and no accounts it runs the setup wizard first.

## `visiofirm setup`

Walks through the handful of settings that genuinely differ per install —
bind address and port, SQLite or PostgreSQL, which device runs models, where
background jobs go — and offers to create the first account. Answers are
written to `visiofirm.env` in the cache directory with owner-only permissions,
because it can hold a database password.

Needs a terminal. In a container or a script, use `visiofirm config set`.

## `visiofirm serve`

| Flag | Meaning |
|---|---|
| `--host` | bind address (default `127.0.0.1`) |
| `--port` | port; `0` picks the first free one from 8000 |
| `--no-browser` | do not open a browser window |
| `--log-level` | `critical`, `error`, `warning`, `info`, `debug` |
| `-i`, `--interactive` | ask for address, port and browser before starting |

## `visiofirm worker`

Claims jobs from the Redis queue and executes them. Needs
`VISIOFIRM_JOB_BACKEND=redis` and the same database and media volume as the
platform. `--redis-url` overrides the configured queue.

## `visiofirm config`

```bash
visiofirm config show              # every setting, its value, and where it came from
visiofirm config set port=9000 device=cuda
visiofirm config set port=          # remove a key, back to the default
visiofirm config path              # print the file being written
```

Values are validated before the file is written, so a typo cannot leave the
install unbootable. Environment variables override the file, which is what
makes a container able to set one variable without losing the rest.

## `visiofirm users`

```bash
visiofirm users list
visiofirm users add --username alice --email alice@lab.local   # prompts for the password
visiofirm users passwd alice
visiofirm users api-key alice      # issues a new key, invalidating the old one
```

Passwords are bcrypt hashes and cannot be recovered; `passwd` is how access is
restored. `users add` also creates the account's personal workspace.

## `visiofirm workspaces`

```bash
visiofirm workspaces list
visiofirm workspaces invite lab-team bob --role editor
```

Roles are `owner`, `editor` and `viewer` — see [Concepts](concepts.md#workspaces).

## `visiofirm projects`

```bash
visiofirm projects list            # every project, owner and progress
visiofirm projects show LabWork    # classes, counts, class distribution
visiofirm projects delete LabWork  # asks first unless -y
```

## `visiofirm db`

```bash
visiofirm db status                # backend, schema revision, paths
visiofirm db upgrade               # apply pending migrations
visiofirm db import                # pull a pre-1.4 install into this one
```

Migrations run automatically at startup; `db upgrade` is for applying them
without serving. `db import` is described in [Upgrading](deployment/upgrading.md).

## `visiofirm doctor`

Prints what is installed and reachable: Python version, cache directory and
whether it is writable, database backend and schema revision, how many
accounts exist, which optional components are present, and the device and
precision inference would choose. Start here when something will not start.
