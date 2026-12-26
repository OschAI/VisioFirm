"""The first-run wizard and the ``config`` commands.

Everything here could be done by exporting environment variables; the wizard
exists because nobody should have to read the settings reference to get a
server listening on the right port with one account on it.
"""

from __future__ import annotations

import argparse
from urllib.parse import quote

from pydantic import ValidationError

from visiofirm.cli import console, settings_file
from visiofirm.cli.arguments import Commands, group
from visiofirm.config import Settings, faults, get_settings, read_settings
from visiofirm.errors import InvalidSettings, ValidationFailed


def show_config(args: argparse.Namespace) -> int:
    settings = get_settings()
    stored = settings_file.read()

    console.heading("Configuration")
    console.hint(f"  file: {settings.config_file}" if stored else "  file: (none yet)")
    rows = []
    fields = settings.model_dump()
    for key, description in settings_file.known_keys().items():
        name = key.removeprefix("VISIOFIRM_").lower()
        value = settings.database_url if name == "database_url" else fields[name]
        source = "config file" if key in stored else "default"
        rows.append([key, settings_file.shown(key, str(value)), source, description[:48]])
    console.table(["Key", "Value", "Source", "Meaning"], rows)
    console.hint("\n  Environment variables override this file; `visiofirm config set KEY=value` edits it.")
    return 0


def set_config(args: argparse.Namespace) -> int:
    known = settings_file.known_keys()
    changes: dict[str, str] = {}
    for assignment in args.assignments:
        if "=" not in assignment:
            console.error(f"Expected KEY=value, got '{assignment}'.")
            return 2
        key, _, value = assignment.partition("=")
        key = key.strip().upper()
        if not key.startswith("VISIOFIRM_"):
            key = f"VISIOFIRM_{key}"
        if key not in known:
            console.error(f"Unknown setting '{key}'. Run `visiofirm config show` for the list.")
            return 2
        changes[key] = value.strip()
        if "\n" in changes[key] or "\r" in changes[key]:
            console.error(f"{key}: a value is one line; nothing was changed")
            return 2

    # Validate before writing, so a typo cannot leave the install unbootable.
    # An empty value removes the key, so it is validated as absent.
    merged = {key: value for key, value in (settings_file.read() | changes).items() if value}
    try:
        Settings.model_validate(_as_settings_kwargs(merged))
    except ValidationError as exc:
        # Others may be wrong as well: they are put right one at a time, and told of below.
        wrong = {key: fault for key, fault in faults(exc).items() if changes.get(key)}
        for key, fault in wrong.items():
            console.error(f"{key}: {fault}")
        if wrong:
            return 2

    path = settings_file.update(changes)
    for key, value in changes.items():
        console.success(f"{key} = {settings_file.shown(key, value)}" if value else f"{key} removed")
    console.hint(f"  written to {path}")
    try:
        read_settings()
    except InvalidSettings as still:
        for problem in still.problems:
            console.warn(problem)
    return 0


def _as_settings_kwargs(values: dict[str, str]) -> dict[str, str]:
    """Turn ``VISIOFIRM_PORT`` into the field name :class:`Settings` expects."""
    kwargs = {}
    for key, value in values.items():
        kwargs[key if key == "VISIOFIRM_DATABASE_URL" else key.removeprefix("VISIOFIRM_").lower()] = value
    return kwargs


def config_path(args: argparse.Namespace) -> int:
    print(get_settings().config_file)
    return 0


def wizard(args: argparse.Namespace) -> int:
    """Walk through the handful of settings that actually differ per install."""
    if not console.interactive():
        console.error("`visiofirm setup` needs a terminal. Use `visiofirm config set` instead.")
        return 2

    from visiofirm.version import __version__

    settings = get_settings()
    console.heading(f"VisioFirm {__version__} setup")
    console.hint("Enter accepts the value in brackets. Nothing here is permanent --")
    console.hint(f"the answers go to {settings.config_file}, which you can edit or delete.")

    changes: dict[str, str] = {}

    console.heading("1. Where it listens")
    shared = console.confirm("Will other people reach this over the network", default=False)
    changes["VISIOFIRM_HOST"] = console.ask("Bind address", "0.0.0.0" if shared else "127.0.0.1")
    changes["VISIOFIRM_PORT"] = str(
        console.ask_int(
            "Port (0 picks the first free one from 8000)",
            settings.port,
        )
    )
    if shared:
        behind_tls = console.confirm("Is it behind HTTPS (a proxy or load balancer)", default=True)
        changes["VISIOFIRM_SECURE_COOKIES"] = "true" if behind_tls else "false"
        if not behind_tls:
            console.warn("Session cookies will travel unencrypted. Put a TLS proxy in front.")

    console.heading("2. Where the data lives")
    backend = console.choose(
        "Storage backend",
        [
            ("sqlite", "one file, no server, right for a single machine"),
            ("postgres", "needed once more than one instance shares the data"),
        ],
    )
    if backend == "postgres":
        host = console.ask("PostgreSQL host", "localhost")
        port = console.ask_int("PostgreSQL port", 5432, minimum=1)
        name = quote(console.ask("Database name", "visiofirm"), safe="")
        user = quote(console.ask("Database user", "visiofirm"), safe="")
        password = quote(console.secret("Database password"), safe="")
        changes["VISIOFIRM_DATABASE_URL"] = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"
        console.hint("  Install the driver with: pip install 'visiofirm[postgres]'")
    else:
        changes["VISIOFIRM_DATABASE_URL"] = ""

    console.heading("3. Running the models")
    changes["VISIOFIRM_DEVICE"] = console.choose(
        "Device for pre-annotation",
        [
            ("auto", "pick the best available at run time"),
            ("cuda", "an NVIDIA GPU"),
            ("cpu", "force CPU even if a GPU exists"),
            ("mps", "Apple silicon"),
        ],
    )
    changes["VISIOFIRM_JOB_BACKEND"] = console.choose(
        "Where background jobs run",
        [
            ("inprocess", "inside the web process; nothing else to deploy"),
            ("redis", "separate `visiofirm worker` processes, scaled on their own"),
        ],
    )
    if changes["VISIOFIRM_JOB_BACKEND"] == "redis":
        changes["VISIOFIRM_REDIS_URL"] = console.ask("Redis URL", settings.redis_url)

    path = settings_file.update(changes)
    console.success(f"Configuration written to {path}")

    _offer_first_account()

    console.heading("Ready")
    console.info("  visiofirm            start the server")
    console.info("  visiofirm doctor     check the install")
    console.info("  visiofirm config show  review these answers")
    return 0


def _offer_first_account() -> None:
    """A server with no account cannot be signed into; offer to make one."""
    from visiofirm.accounts.passwords import hash_password
    from visiofirm.accounts.user import check_new_account, init_db
    from visiofirm.db.organisations import get_organisation_store
    from visiofirm.db.users import get_account_store

    init_db()
    accounts = get_account_store()
    if accounts.users():
        return

    console.heading("4. The first account")
    if not console.confirm("Create one now", default=True):
        console.hint("  You can register in the browser, or run `visiofirm users add`.")
        return

    while True:
        username = console.ask("Username", "admin")
        email = console.ask("Email", f"{username}@localhost")
        first_name = console.ask("First name", username.title())
        last_name = console.ask("Last name", "")
        password = console.secret("Password")
        if not password:
            console.error("A password is required.")
            continue
        try:
            check_new_account(username, email, password)
        except ValidationFailed as exc:
            console.error(exc.detail)
            continue
        user_id = accounts.create_user(
            first_name=first_name,
            last_name=last_name,
            username=username,
            email=email,
            password_hash=hash_password(password),
        )
        if user_id is None:
            console.error("That username or email is already taken.")
            continue
        workspace = get_organisation_store().personal_organisation(user_id, username)
        console.success(f"Created '{username}' with workspace '{workspace.slug}'.")
        return


def add_commands(sub: Commands) -> None:
    actions = group(sub, "config", "Read and write stored settings.")
    actions.add_parser("show", help="Every setting, its value and where it came from.").set_defaults(
        run=show_config
    )
    set_parser = actions.add_parser("set", help="Store settings, e.g. `config set port=9000`.")
    set_parser.add_argument("assignments", nargs="+", metavar="KEY=value")
    set_parser.set_defaults(run=set_config)
    actions.add_parser("path", help="Print the configuration file path.").set_defaults(run=config_path)

    sub.add_parser("setup", help="Interactive first-run configuration.").set_defaults(run=wizard)
