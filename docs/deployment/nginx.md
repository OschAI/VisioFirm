# nginx

VisioFirm does not need nginx. `pip install visiofirm && visiofirm` serves
everything from uvicorn, which is the right shape for one annotator on a
laptop. A shipped config lives at `deploy/nginx.conf` for the server case,
where two things are worth a second process.

## What it is for

**TLS, compression and request limits.** An application server should not be
the thing terminating TLS for a team.

**Media transfers.** A dataset grid pulls hundreds of images and a video
timeline seeks constantly. Those transfers do not belong on the same event
loop that answers the API. With `VISIOFIRM_MEDIA_ACCEL_PREFIX` set, VisioFirm
hands each one to nginx and returns immediately.

## What it is *not* for

**Authorization.** That stays in the application, entirely. For every request
to `/projects/<folder>/<file>` VisioFirm still:

1. resolves the path and checks containment *after* resolution, so `..`,
   symlinks and percent-encoded separators cannot escape the projects root;
2. requires a session cookie;
3. checks that the account belongs to the workspace owning that project
   folder, answering 404 — not 403 — when it does not.

Only then does it reply. With the accel prefix unset it streams the file
itself; with it set it returns an empty 200 carrying
`X-Accel-Redirect: /_media/<path>`, and nginx performs the transfer. The
checks are identical either way — moving the bytes is all that moves.

A request made straight to `/_media/` is refused by nginx itself, because that
location is marked `internal`. The files are not reachable without a session
at any point.

## Lining the two sides up

| Side | Value |
|---|---|
| Application | `VISIOFIRM_MEDIA_ACCEL_PREFIX=/_media` |
| nginx | `location /_media/ { internal; alias /data/projects/; }` |
| Mount | the data volume at `/data` in the nginx container, read-only |

The header the app emits is the prefix (with any trailing slash stripped) plus
the file's path relative to the projects root, percent-encoded — headers are
latin-1, so a raw `café.jpg` would arrive as mojibake. nginx's `alias` then
maps `/_media/` onto `<cache dir>/projects/`.

The three have to agree:

- the prefix in the environment must be the location in the config;
- the `alias` must be the projects directory *as nginx sees it* — `/data` is
  the container's `VISIOFIRM_CACHE_DIR`, so `/data/projects/`. If you changed
  the cache directory, change the alias with it;
- nginx needs the media on its own filesystem. In the compose file that is
  `visiofirm-data:/data:ro` on the `nginx` service. Read-only is enough;
  nginx only reads.

Get the prefix wrong and every image 404s while the API keeps working, which
is the signature of this mistake.

Nothing changes in the application if you leave `VISIOFIRM_MEDIA_ACCEL_PREFIX`
unset: nginx proxies, VisioFirm streams, everything works and the event loop
does the copying.

## The config

Here it is, in the order it appears in `deploy/nginx.conf`.

```nginx
upstream visiofirm {
    server visiofirm:8000;
    keepalive 32;
}
```

The service name and port from the compose file; `keepalive` holds a pool of
upstream connections open so each API call does not pay for a new one.

```nginx
server {
    listen 80;
    server_name _;

    client_max_body_size 64m;
```

Uploads arrive in requests of at most 8 MB (batches of small files, or chunks
of a large one), and the application enforces its own
per-upload ceiling (`VISIOFIRM_MAX_UPLOAD_BYTES`, 20 MiB by default). The
64 MB here is a backstop, not the real limit.

```nginx
    location /static/ {
        proxy_pass http://visiofirm;
        proxy_set_header Host $http_host;
    }
```

VisioFirm says itself how long a file may be kept, and compresses it. The scripts
and styles under `/static/dist/` have a hash of their content in their names, so
browsers keep them for a year and an upgrade gives them new names; everything else
is checked before it is used again, which costs a 304. An `expires` or a
`Cache-Control` of nginx's own would undo that: take them out of a configuration
made for an earlier version.

```nginx
    location /_media/ {
        internal;
        alias /data/projects/;
        expires 1h;
        add_header Cache-Control "private, max-age=3600";
    }
```

The internal location described above. `private` matters: these are one
workspace's pixels and must not land in a shared cache. The application
sends its own `Cache-Control: private, max-age=<VISIOFIRM_MEDIA_MAX_AGE>` and
an `ETag`, and honours `If-None-Match` with a 304.

```nginx
    location / {
        proxy_pass http://visiofirm;
        proxy_http_version 1.1;
        proxy_set_header Host              $http_host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Connection        "";

        proxy_read_timeout 300s;
        proxy_buffering off;

        location ~ ^/api/v1/projects/[^/]+/(exports|images/archive)$ {
            proxy_pass http://visiofirm;
            proxy_read_timeout 1h;
        }
    }
}
```

`proxy_http_version 1.1` with an empty `Connection` header is what makes the
upstream keepalive pool work. The read timeout is how long the app may be
silent: pre-annotation, tracking and bulk work return a job id immediately. An
export started in the editor or by the SDK, and a download of chosen images,
are built whole before their first byte is sent, so these two addresses have an
hour; past it nginx answers `504` and the export has to be asked for again.
Raise it there, not for every address, if your exports take longer. Buffering is
off so that the finished archive goes to the browser as nginx reads it, and not
through nginx's disk.

`$http_host` is the address as the browser sent it, with its port. nginx's `$host` leaves the
port out, and behind any port but 80 the redirect after signing in would lead nowhere.

## TLS

The shipped file listens on port 80 and contains no TLS configuration — it is
the media and proxying half, meant to sit behind whatever already terminates
TLS in your environment, or to be extended with a `listen 443 ssl` server
block and your certificates.

Whichever you do, the application does not infer anything from
`X-Forwarded-Proto`: nothing reads it. The `Secure` flag on session cookies
comes from `VISIOFIRM_SECURE_COOKIES=true` and nowhere else, so set it
explicitly once HTTPS is in front. Session cookies are `HttpOnly` and
`SameSite=Lax` either way.

## The client's address

VisioFirm records the address of the connection, which behind nginx is nginx
itself. To record the visitor's address instead, tell uvicorn which proxies it
may believe for `X-Forwarded-For`: set `FORWARDED_ALLOW_IPS` to nginx's
address (in Compose, the `nginx` container's network, for example
`172.16.0.0/12`). Never set it to `*` while the app's port is reachable
without going through nginx, or any client can claim any address.

The [limit on wrong passwords](../security.md#guessing-passwords) counts by
this address too, so set it wherever people sign in through a proxy.

Set `VISIOFIRM_PUBLIC_URL` to the address people open, such as
`https://label.example.com`: invitation links and passkeys then have it even
where the proxy does not pass the original host and scheme on.

## Running it

```bash
VISIOFIRM_MEDIA_ACCEL_PREFIX=/_media VISIOFIRM_SECURE_COOKIES=true \
  docker compose --profile nginx up
```

nginx publishes `${VISIOFIRM_HTTP_PORT:-80}`. The `visiofirm` service keeps
its own `${VISIOFIRM_PORT:-8000}` mapping under this profile, so the
application is also reachable directly — remove that mapping if only nginx
should be.

Outside compose, mount the same two things into your own nginx: the config
file, and the cache directory at whatever path the `alias` names.
