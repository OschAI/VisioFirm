"""Make an install of the 2.0.0 beta whose project has several stored versions of its label schema.

Run with the beta's code on the path and an empty cache folder of its own::

    git archive 3d6fdd3 | tar x -C /some/beta
    VISIOFIRM_CACHE_DIR=/some/empty/cache PYTHONPATH=/some/beta python tests/beta/generate.py

It works through the REST API, then writes ``install.zip`` next to itself, as ``tests/v161/generate.py`` does;
``expected.json`` in it is what ``observe.py`` read.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from observe_beta import observe  # noqa: E402
from v161.generate import PASSWORD, Install, archive, picture  # noqa: E402

import visiofirm  # noqa: E402
from visiofirm.config import get_settings  # noqa: E402
from visiofirm.models.user import create_user, generate_api_key, get_user_by_username, init_db  # noqa: E402

AT = "/projects/Yard"
SKY = {"key": "sky", "type": "select", "options": ["sun", "rain"], "required": True}
SEATS = {"key": "seats", "type": "number", "min": 1, "max": 90}


def main() -> None:
    cache = get_settings().cache_dir.resolve()
    init_db()
    create_user("Ada", "Owner", "ada", "ada@test.local", PASSWORD, "Field Lab")
    key = generate_api_key(get_user_by_username("ada").id)
    with TestClient(visiofirm.create_app()) as client:
        install = Install(client, {"ada": key})
        fill(install)
        client.headers["Authorization"] = f"Bearer {key}"
        answers = {"key": key, **observe(client)}
    archive(cache, json.dumps(answers, indent=1, sort_keys=True).encode(), str(HERE / "install.zip"))


def fill(install: Install) -> None:
    ask = install.ask
    upload = ask("POST", "/uploads")["upload_id"]  # type: ignore[index]
    files = [("files", (f"im{n}.png", picture(n))) for n in range(3)]
    ask("POST", f"/uploads/{upload}/batch", files=files)
    ask(
        "POST",
        "/projects",
        json={"name": "Yard", "setup_type": "Bounding Box", "classes": ["car", "bus"], "upload_id": upload},
    )

    def change(note: str, **parts: object) -> None:
        document = ask("GET", f"{AT}/schema") | parts  # type: ignore[operator]
        ask("PUT", f"{AT}/schema", json={"document": document, "confirm": True, "note": note})

    change("Fields", fields=[SKY, {"key": "note", "type": "text"}])
    [task] = ask("GET", f"{AT}/schema")["tasks"]  # type: ignore[index]
    task["classes"][1]["attributes"] = [SEATS]
    scene = {
        "key": "scene",
        "name": "Scene",
        "type": "classification",
        "classes": [{"name": "indoor"}, {"name": "outdoor"}],
    }
    change("Seats and a second task", tasks=[task, scene])
    column = {"key": "weather", "name": "Weather", "source": {"type": "field", "field": "sky"}}
    change("A column", columns=[column])

    box = {"label": "bus", "bbox": [4, 6, 20, 14], "attributes": {"seats": 40}}
    ask("PUT", f"{AT}/images/im0.png/annotations", json={"annotations": [box]})
    for image, sky in zip(ask("GET", f"{AT}/images"), ("rain", "sun"), strict=False):  # type: ignore[call-overload]
        ask("PUT", f"{AT}/items/{image['id']}/response", json={"values": {"sky": sky}})
    ask("PATCH", f"{AT}/tasks/scene", json={"archived": True})
    change("Without the note", fields=[SKY])


if __name__ == "__main__":
    main()
