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

Session cookies are `HttpOnly` and `SameSite=Lax`. Passkeys need the site to
be reached over HTTPS by a domain name, or at `localhost`: browsers refuse
them at an IP address such as `127.0.0.1`.

## Signing in

Everything below is under **Settings > Security**.

| | How it works |
|---|---|
| Passwords | argon2id. Accounts created before 1.4 keep their bcrypt hash until their next sign-in, which re-hashes the password with argon2id. |
| Passkeys | WebAuthn discoverable credentials with user verification (fingerprint, face or device PIN). "Sign in with a passkey" needs no username or password. A passkey only works on the site that created it, so it cannot be phished. |
| Two-step sign-in | An authenticator app (TOTP, RFC 6238) after the password, with 10 single-use recovery codes. A code cannot be used twice. Ten wrong codes lock the account's two-step sign-in for 15 minutes. |
| Sessions | Each sign-in is a session row, listed with its browser, address and last activity. Any of them can be ended, or all but the current one. Changing the password ends every other session. Signing out ends the session on the server, not only in the browser. |
| Access tokens | Fine-grained: read, read and annotate, or everything; all projects or a chosen few; an expiry (90 days by default). Each shows when it was last used, and is shown once. |
| API key | One key per account with all of its rights, kept for older scripts. Stored as a SHA-256 hash and shown once. Upgrading hashes existing keys, which keep working. |

Making a token, a key or MCP connection snippets, and any change to how the
account signs in, needs a signed-in **browser**: a request carrying a token or
an API key is refused. A leaked token, however narrow, can never mint a broader
one or turn off two-step sign-in. Turning two-step sign-in off, or replacing the
recovery codes, also asks for the password again.

An administrator on the server can help someone who is locked out:

```bash
visiofirm users passwd alice      # new password; signs alice out everywhere
visiofirm users reset-2fa alice   # lost phone and recovery codes
visiofirm users sign-out alice    # end every session, e.g. a lost laptop
```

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

## Install administration

Install administrators are a separate role from organisation owners, kept in
the install settings. Every route under `/api/v1/admin` and the `/admin`
console refuse anyone else with `403` and the code `admin_required`;
`context.reason` says why:

| Reason | When |
|---|---|
| `not_admin` | The account is not an install administrator, or no longer is: an admin token stops working the moment its owner is removed from the administrators |
| `token_scope` | An administrator's token without the `admin` scope |
| `token_projects` | An administrator's token limited to some projects |
| `agents_off` | An MCP agent or the assistant, while *Agents may use admin tokens* is off (the default) |

There is always at least one administrator, and an administrator cannot
disable their own account. An administrator sees project names and sizes but
opens a project only by joining its organisation; the 404 rule above still
applies to them.

A disabled account cannot sign in, its sessions end, and its API key and
tokens are refused until an administrator enables it again. Invitation links
are stored only as hashes, expire after 1 to 90 days, and an emailed
invitation works only for an account with that address. Opening a link joins
nobody: a signed-in account sees who invites it, to what and as which role,
and joins only by pressing *Accept* (a `POST`, which a `SameSite=Lax` cookie
does not follow from another site). With the two-step sign-in rule on, an
account without it is refused from its API key and tokens as well as its
browser, with `403 two_factor_required`; service accounts are exempt.

The **audit trail** is an append-only table of administrator-relevant actions:
invitations and their use, members added, re-roled or removed, organisations
created, sign-ups, accounts disabled, enabled, signed out or reset,
administrators named or removed, admin tokens made, revoked and used, policy
changes, and projects transferred, archived or deleted. Each entry records who,
when, from which address, and the channel: `web`, `api` (scripts and the SDK),
`cli`, `mcp` or `agent` (the assistant).

## What is enforced

- Project media requires a session, and paths are resolved before containment is
  checked, so `..`, symlinks and percent-encoded separators cannot escape the
  projects root. This holds whether the app or nginx performs the transfer.
- Upload ids are server-issued and validated on use; a client cannot name its
  own staging directory.
- Filenames are sanitised and length-bounded.
- Unexpected errors are logged with a traceback, filed as an incident and
  returned without SQL, paths or stack internals. Tokens, passwords,
  credentials in URLs and e-mail addresses are removed before an incident is
  stored, and nothing is sent elsewhere unless Sentry or OpenTelemetry is
  configured; see [Errors and incidents](deployment/errors-and-incidents.md).
- Passwords are argon2id (older bcrypt hashes are upgraded at sign-in); API
  keys, token secrets and recovery codes are stored only as hashes.
