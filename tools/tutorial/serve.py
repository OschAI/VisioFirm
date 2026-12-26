"""The server a recording is made on: VisioFirm with made-up people, and the projects that a chapter opens.

    python -m tools.tutorial.serve --pictures <folder> --projects street survey

``VISIOFIRM_CACHE_DIR`` has to name an empty folder; nothing is written elsewhere. ``FILM_PORT`` is its port, and
the next one answers in place of a language model: with what a chapter has given it beforehand, never by itself.
``FILM_DIST`` is a build of ``tools/build.mjs --inspect``. It prints ``SEED {...}``, for server.mjs, then ``READY``.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
from pathlib import Path

import httpx
import uvicorn

import visiofirm.plugins
from tests.e2e.inspected import create_app
from tests.fake_llm import FakeLLM
from tools.tutorial import material
from tools.tutorial.projects import NAMES, PROJECTS, World
from visiofirm import preferences
from visiofirm.accounts.user import create_user, generate_api_key, get_user_by_username, init_db
from visiofirm.config import get_settings

PASSWORD = "demo-pass"
TEAM = "Field Lab"
#: The first one is the administrator of the installation. Mira is new, and has nothing yet.
PEOPLE = {
    "iris": ("Iris", "Moreau", "owner"),
    "noah": ("Noah", "Brandt", "editor"),
    "lena": ("Lena", "Okafor", "editor"),
    "omar": ("Omar", "Haddad", "editor"),
    "mira": ("Mira", "Jensen", None),
}
START_LIMIT = 60


def people() -> dict[str, str]:
    """Their accounts; returns a key for each."""
    init_db()
    keys = {}
    for name, (first, last, role) in PEOPLE.items():
        create_user(first, last, name, f"{name}@fieldlab.example", PASSWORD, TEAM if role else "")
        user = get_user_by_username(name)
        if user is None:
            raise RuntimeError(f"{name} has no account")
        if role:  # not new here: no card offers them a tour
            preferences.update_preferences(user.id, {"offer_tour": False})
        keys[name] = generate_api_key(user.id)
    return keys


def team(base: str, keys: dict[str, str]) -> str:
    """The workspace they share, and work in."""
    headers = {"Authorization": f"Bearer {keys['iris']}"}
    with httpx.Client(base_url=f"{base}/api/v1", headers=headers, timeout=60) as client:
        slug: str = client.post("/orgs", json={"name": TEAM}).raise_for_status().json()["slug"]
        for name, (_, _, role) in PEOPLE.items():
            if role in (None, "owner"):
                continue
            client.put(f"/orgs/{slug}/members", json={"username": name, "role": role}).raise_for_status()
    return slug


def start(port: int) -> str:
    """The server itself, in a thread; returns its address once it answers."""
    config = uvicorn.Config(create_app(os.environ.get("FILM_DIST")), "127.0.0.1", port, log_level="warning")
    threading.Thread(target=uvicorn.Server(config).run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(START_LIMIT * 5):
        try:
            if httpx.get(f"{base}/api/v1/health", timeout=5).is_success:
                return base
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError("The server does not answer")


def objects() -> dict[str, list[dict[str, object]]]:
    """Where the things are on each picture, for the pointer."""
    return {
        shown: [
            {
                "label": one.label,
                "x": one.x,
                "y": one.y,
                "width": one.width,
                "height": one.height,
                "click": one.click,
            }
            for one in material.things(name, 0.009)
        ]
        for shown, name in NAMES.items()
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--pictures", type=Path, required=True, help="where photographs and clip are kept")
    parser.add_argument("--projects", nargs="*", default=[], choices=sorted(PROJECTS), metavar="project")
    chosen = parser.parse_args()
    cache = Path(os.environ.get("VISIOFIRM_CACHE_DIR", "")).resolve()
    if "VISIOFIRM_CACHE_DIR" not in os.environ or Path(get_settings().cache_dir).resolve() != cache:
        raise SystemExit("Set VISIOFIRM_CACHE_DIR to an empty folder of its own")
    pictures: Path = chosen.pictures.resolve()
    material.fetch(pictures)
    # The films show the core: an installed plugin would add its own pages to each.
    visiofirm.plugins.entry_points = lambda **_: []
    # Two agents to connect to, in a home of their own, and none of those of whoever records.
    os.environ["PATH"] = "/usr/bin:/bin"
    for name in (".codex", ".cursor"):
        Path(os.environ["VISIOFIRM_MCP_HOME"], name).mkdir(parents=True)
    port = int(os.environ["FILM_PORT"])
    keys = people()
    base = start(port)
    model = FakeLLM(models=("prepared-answers",))
    model.thread.start()
    folder = cache.parent / "files"
    folder.mkdir()
    world = World(base, pictures, folder, keys, team(base, keys))
    for name in chosen.projects:
        PROJECTS[name](world)
    given = {
        "base": base,
        "llm": model.base_url,
        "keys": keys,
        "team": world.team,
        "objects": objects(),
        "names": NAMES,
    }
    print("SEED", json.dumps(given | world.found), flush=True)
    print("READY", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
