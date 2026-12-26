# Account security

How you sign in, where you are signed in, and the credentials scripts and
agents use, all under **Settings > Security** (the menu at the top left, then
*Security*). This page is the how-to; the reasoning behind each mechanism is
in [Security](../security.md).

Watch it in a short film: [Secure your account](https://oshai.dev/docs/getting-started/video-tutorials/#secure-your-account).

Everything on this page needs a signed-in browser. A request made with an
access token or an API key cannot change a password, add a passkey, turn
two-step sign-in on or off, make a token or issue a key, so a leaked token
cannot be used to take the account over.

## Password

Enter the current password and the new one twice, at least 8 characters, then
*Change password*. Every other browser signed in to your account is signed out;
the one you are using stays signed in.

A forgotten password cannot be recovered or reset from the sign-in page. An
administrator sets a new one on the server; see
[When someone is locked out](#when-someone-is-locked-out).

## Passkeys

A passkey signs you in with your fingerprint, face or device PIN instead of a
password. It works only on the site that created it, so a look-alike site
cannot phish it.

**Add one.** Type a name that says which device it is on (*Work laptop*), then
*Add a passkey*. The browser asks you to confirm with your fingerprint, face,
PIN or security key. Closing that prompt adds nothing. Add one on each device
you sign in from, or keep them in a password manager that syncs passkeys.

**Sign in with it.** On the sign-in page, *Sign in with a passkey*. No
username, password or authenticator code is asked: a passkey with user
verification counts as both steps.

**Rename or remove one.** Each passkey is listed with its name; *Remove* asks
first, and the passkey no longer signs you in. Your password keeps working.

**Where passkeys work.** Browsers allow passkeys only over HTTPS with a domain
name, or at `localhost`. At an IP address such as `http://127.0.0.1:8000` or
`http://192.168.1.20:8000`, the passkey buttons are hidden and the section
says so. On your own machine, open `http://localhost:8000` instead; on a
server, put it behind a proxy with TLS ([nginx](../deployment/nginx.md)). A
passkey made at one address does not work at another, so add passkeys at the
address people will use. With
[`VISIOFIRM_PUBLIC_URL`](../configuration.md#server) set, they work at that
address only: passkeys made at another host name stop working, so set it before
people add them, or ask them to sign in with their password and add a new one.

## Two-step sign-in

After your password, VisioFirm also asks for a 6-digit code from an
authenticator app (Google Authenticator, 1Password, Authy or any TOTP app).

**Turn it on.**

1. *Set up an authenticator app*.
2. Scan the QR code with the app, or type the key shown below it.
3. Enter the 6-digit code the app shows, and confirm.
4. Ten **recovery codes** appear. Each one signs you in once if you lose your
   phone. Copy them (*Copy codes*) and keep them somewhere safe, outside this
   browser. They are shown only now.

**Signing in.** After the username and password, a second page asks for the
code. Type the app's current code, or one of your recovery codes. Each code
works once: the same app code cannot be used twice, and a used recovery code
is gone. You have five minutes to enter it; after that, start over. After a
few wrong codes, as after wrong passwords, each further one makes you wait
longer; see [Guessing passwords](../security.md#guessing-passwords).

**While it is on**, the section shows how many recovery codes are left.
*New recovery codes* replaces all of them (the old ones stop working) and asks
for your password first. Do it when you are running low.

**Turn it off.** *Turn off* asks for your password, then two-step sign-in is
off and your recovery codes are deleted.

Passkey sign-in does not ask for a code. The command line asks for the code
when you run `visiofirm login`; scripts use an access token instead.

## Where you are signed in

Every sign-in is listed: the browser and system, its address, how it signed in
(password or passkey), when, and when it was last active. *this browser* marks
the one you are using.

- *Sign out* beside a session ends it. That browser is asked to sign in again
  at its next request.
- *Sign out everywhere else* ends every session but this one. Do it after
  signing in on a shared computer, or if a session you do not recognise
  appears.

Signing out from the menu ends the session on the server too, not only in the
browser. Sessions also end on their own after `VISIOFIRM_TOKEN_TTL_DAYS` (15
days by default; see [Configuration](../configuration.md#server)).

## Access tokens

A token is how a script, the [Python SDK](python-sdk.md), the
[command line](../cli.md#visiofirm-login) or an [MCP agent](mcp.md) acts as
you. Give each one its own token, with only what it needs.

**Make one.** Fill in the form under *Access tokens*:

| Field | Choices |
|---|---|
| Name | what uses it, e.g. *training pipeline* |
| Expires | in 7 days, 30 days, 90 days (default), a year, or never (not recommended) |
| Access | *Read only*, *Read and annotate*, or *Everything you can do* |
| Projects | *All projects*, or *Only the ones I pick* and a tick beside each |

*Create token* shows the token, starting `vfp_`, **once**. Copy it now; it is
stored only as a hash and cannot be shown again. Use it as
`Authorization: Bearer vfp_...`.

A token never has more rights than you: on a project where you are a viewer,
even an *Everything* token only reads. A read-only token is refused every
write, and may only revoke itself. A *Read and annotate* token can draw, edit, save and add classes, but
cannot accept suggestions, delete annotations or suggestions on more than one image in one step, edit the labelling guide, reorder classes, change
visibility, archive, transfer or delete a project, or administer a
workspace or the server: those need *Everything you can do*. A token
limited to some projects cannot see the others, nor a later project that takes
the name of a deleted one: it gets `404 Not found` for them, and lists leave them
out, with their jobs, templates and workspaces. It cannot read who is in a
workspace, manage one or administer the server.

**Keep track.** Each token is listed with its access, its projects, when it
was created, when it expires and when it was last used. A token that was never
used, or not for months, is a good one to revoke.

**Revoke one.** *Revoke* asks first; anything using the token stops working at
its next request. Revoking one token leaves the others alone, which is why
each script or agent should have its own.

`visiofirm login` with a password makes a token named `CLI on <hostname>`, and
`visiofirm logout` revokes it. **Settings > Assistant & MCP** makes one per
agent it configures.

An **admin token**, for scripts that read the admin console, is made by an
administrator in the console under *Access & sign-up*; see
[the admin console](settings.md#the-admin-console).

## The API key

Each account can have one API key with all of its rights and no expiry. It
exists for older scripts. Prefer an access token, which can be limited and
revoked on its own.

*Generate a new key* asks first, then shows the new key once. The previous key
stops working at once. There is no way to see the current key again, only to
replace it.

## When someone is locked out

An administrator with a shell on the server can restore access with
[`visiofirm users`](../cli.md#visiofirm-users). Run it with the same
`VISIOFIRM_CACHE_DIR` and database settings as the server; in Docker, prefix
it with `docker compose exec visiofirm`.

| Situation | Command | Effect |
|---|---|---|
| Forgotten password | `visiofirm users passwd alice` | asks for a new password (or `--password`), and signs alice out everywhere |
| Lost phone and recovery codes | `visiofirm users reset-2fa alice` | turns two-step sign-in off; alice signs in with her password and sets it up again |
| Account was disabled | `visiofirm users enable alice` | lets alice sign in again |
| Lost or stolen laptop | `visiofirm users sign-out alice` | ends every browser session of alice |
| Leaked API key | `visiofirm users api-key alice` | issues a new key and prints it; the old one stops working |

`alice` may be a username or an email. `visiofirm users list` shows who has
two-step sign-in and an API key. Access tokens are not touched by these
commands; after a lost laptop, the account should also revoke the tokens that
were on it.
