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
| Passwords | At least 8 characters, however one is set: registering, changing it, `visiofirm users`, the setup wizard. Shorter ones from before go on working. Stored as argon2id. Accounts created before 1.4 keep their bcrypt hash until their next sign-in, which re-hashes the password with argon2id. |
| Passkeys | WebAuthn discoverable credentials with user verification (fingerprint, face or device PIN). "Sign in with a passkey" needs no username or password. A passkey only works on the site that created it, so it cannot be phished. |
| Two-step sign-in | An authenticator app (TOTP, RFC 6238) after the password, with 10 single-use recovery codes. A code cannot be used twice. |
| Wrong tries | A few wrong passwords or codes are free; from then on each one doubles the wait before the next. See [Guessing passwords](#guessing-passwords). |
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

## The first account and sign-up

A server without any account opens on *Create an account*, unless a plugin
offers a way to sign in, and whatever the [sign-up
policy](guides/settings.md#the-admin-console) says. Whoever makes that account
administers the server. So on an address that others can reach, make it before
you open the address: `visiofirm users add`, or the setup wizard. From the
second account on, the sign-up policy decides.

Registering signs the browser in, as a password sign-in does: the session is
listed and can be ended, and where two-step sign-in is required, the new
account has to set it up first. A name or an address that is taken signs nobody
in, also with the right password. Nor does a form sent from another site: it
could make an account whose password it knows, and have a visitor work in it.

## Usernames and addresses

A person can type either one, to sign in or to name somebody. A new username
can be an email address only if it is the account's own, and nobody can take an
address that somebody else has as a username. A directory or single sign-on may
still name the people it knows by any address.

Where two accounts answer to the same text, an address means its owner, and
anything without an `@` the account with that username. So a role, a project or
a command for `jane@lab.org` reaches whoever has that address. An older account
with this address as its username still signs in with it, by its own password.
VisioFirm does not check that an address belongs to the person who gives it.

## Signing in from another site

A page elsewhere could send your browser the sign-in form with a name and
password of its own, and you would work in its account unawares. The server
refuses a sign-in that the browser marks as coming from another site
(`Sec-Fetch-Site: cross-site`). Browsers send that header only over HTTPS and
to `localhost`: one more reason for HTTPS. `Origin` is not compared, since it
does not fit behind a proxy that keeps the host name to itself.

The second step and passkeys need a cookie from the step before, which browsers
do not send along from another site (`SameSite`). A plugin's sign-in, such as a
SAML answer, comes from another site by design and has checks of its own.

## Guessing passwords

Wrong passwords and wrong second-step codes are counted in the database, so
every server of a deployment counts together. All counts forget as time goes by:

| Count | Free | Longest wait | One is forgotten every |
|---|---|---|---|
| An account from a browser it has signed in on before | 5 | 15 minutes | 10 minutes |
| An account from one address | 5 | 15 minutes | 10 minutes |
| An account from anywhere | 20 | 5 minutes | 5 minutes |
| An address, whatever the account (an IPv6 /64 counts as one) | 50 | 1 minute | minute |

The first wait is two seconds, and each further wrong try doubles it. Nothing
is locked for good, and the right password starts the account's counts afresh;
passkeys are not affected. When a wait begins, the audit trail records
`user.sign_in_limited` with the account, the address and the wait.

Signing in leaves a cookie, `vf_browser`, by which the server knows the browser
again. Such a browser has the first count to itself and skips the other three,
so no one else's guesses can make its owner wait. On a browser that is new to
the account, somebody guessing from the same address can: use a passkey there,
or another network. The cookie holds a random id and a signature, nothing about
the person, and signs nobody in. Changing the password and signing out
everywhere end it; signing out of the browser does not.

A computer that several people share knows only the last of them to sign in there.

A name that nobody has gets the same answers as an account, after the same
work, with three limits. An account from before 1.4 whose owner has not signed in
since has an older kind of password hash, which takes longer to check. So does an
address that a second account has as its username. And where
sign-up is open, registering tells anyway that a name is taken.

A username and the email address of the same account are counted apart, so an
address has about twelve free guesses at somebody whose two names it knows: one
count for both would tell that they belong together.

Behind a proxy, set `FORWARDED_ALLOW_IPS` to its address, as
[nginx](deployment/nginx.md) explains. Otherwise every visitor has the
proxy's address: the server notices, says so in its log and leaves ten times as
many tries free for each address, since a whole team may share it.

## Authorization model

Projects belong to a **workspace**, not to a user. Signing in creates a
personal workspace, so a single-user install never meets the concept; a shared
install puts people in a workspace together.

| Role | Read | Annotate, import, change classes | Delete the project | Manage members |
|---|---|---|---|---|
| `viewer` | yes | no | no | no |
| `editor` | yes | yes | no | no |
| `owner` | yes | yes | yes | yes |

Exports and image archives are reads despite being `POST`s: a viewer may take a
copy of data they can already see.

Refusing the export to somebody, as the project roles of Enterprise do, keeps a dataset from leaving in one step. It
is no protection against copying: whoever may look at images and annotations can save them one by one.

A request for a project in a workspace you do not belong to returns **404,
not 403**, so a request says nothing about whether the project exists. One does:
project names are unique on a server, and creating a project under a taken name
answers 409, whoever has it. Membership is
checked before the project is opened, and the same check guards the
server-rendered pages and the media route — a session alone does not grant
access to another workspace's pixels.

Upgrading an install that predates this model adopts every existing project
into the personal workspace of the oldest account, which on a single-user
install is the only account.

## Install administration

Install administrators are a separate role from workspace owners, kept in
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
opens a project only by joining its workspace; the 404 rule above still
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
invitations and their use, members added, re-roled or removed, workspaces
created, sign-ups, passwords or codes tried too often, accounts disabled, enabled, signed out or reset,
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
- The addresses people save for webhooks and LLM endpoints are checked at each
  request, on the address the server connects to. One that was public when it
  was saved is not called once its name leads to this machine or a private
  network. A request through an outgoing proxy is checked before it is sent,
  but the proxy looks the name up again.
- Filenames are sanitised and length-bounded.
- Unexpected errors are logged with a traceback, filed as an incident and
  returned without SQL, paths or stack internals. Tokens, passwords,
  credentials in URLs and e-mail addresses are removed before an incident is
  stored, and nothing is sent elsewhere unless Sentry or OpenTelemetry is
  configured; see [Errors and incidents](deployment/errors-and-incidents.md).
- Passwords are argon2id (older bcrypt hashes are upgraded at sign-in); API
  keys, token secrets and recovery codes are stored only as hashes.
