# Security

## Reporting

Report vulnerabilities privately through GitHub's **Report a vulnerability**
button on the Security tab, or by email to the maintainer listed in `setup.py`.
Please do not open a public issue for an exploitable flaw.

Include what you did, what happened, and what you expected. A proof of concept
helps; a working exploit against a third party's instance does not.

## Deployment model

VisioFirm defaults to a single user on `127.0.0.1` with no external services.
Those defaults are also its security assumptions. Exposing an instance means
changing them:

| Setting | Default | Exposed instance |
|---|---|---|
| `VISIOFIRM_HOST` | `127.0.0.1` | `0.0.0.0` behind a TLS-terminating proxy |
| `VISIOFIRM_SECRET_KEY` | generated, persisted `0600` | set explicitly; required with more than one replica |
| `VISIOFIRM_SECURE_COOKIES` | `false` | `true` — session cookies then require HTTPS |
| `VISIOFIRM_TOKEN_TTL_DAYS` | 15 | shorten to taste |
| `VISIOFIRM_DATABASE_URL` | one local SQLite file | PostgreSQL once more than one replica shares the data |

Session cookies are `HttpOnly` and `SameSite=Lax`. API keys are bearer tokens
with no expiry; rotating one invalidates the previous key immediately.

## Authorization model

Projects belong to an **organisation**, not to a user. Signing in creates a
personal workspace, so a single-user install never meets the concept; a shared
install puts people in a workspace together.

| Role | Read | Annotate, import, change classes | Delete the project | Manage members |
|---|---|---|---|---|
| `viewer` | yes | no | no | no |
| `editor` | yes | yes | no | no |
| `owner` | yes | yes | yes | yes |

Exports and image archives are reads despite being `POST`s: a viewer may take a
copy of data they can already see.

A request for a project in an organisation you do not belong to returns **404,
not 403**, so project names are not discoverable by probing. Membership is
checked before the project database is opened, and the same check guards the
server-rendered pages and the media route — a session alone does not grant
access to another organisation's pixels.

Upgrading an install that predates this model adopts every existing project
into the personal workspace of the oldest account, which on a single-user
install is the only account.

## What is enforced

- Project media requires a session, and paths are resolved before containment is
  checked, so `..`, symlinks and percent-encoded separators cannot escape the
  projects root. This holds whether the app or nginx performs the transfer.
- Upload ids are server-issued and validated on use; a client cannot name its
  own staging directory.
- Filenames are sanitised and length-bounded.
- Unexpected errors are logged with a traceback under an incident id and
  returned without SQL, paths or stack internals.
- Passwords are bcrypt with a per-password salt.
