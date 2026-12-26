"""What an install answers about the schema of its project; asked of the beta when recorded, and of this version."""

from __future__ import annotations

import io
import json
import sys
import zipfile

from fastapi.testclient import TestClient

import visiofirm

AT = "/api/v1/projects/Yard"


def observe(client: TestClient) -> dict[str, object]:
    def ask(path: str) -> object:
        answer = client.get(f"{AT}/{path}")
        assert answer.is_success, answer.text
        return answer.json()

    versions = ask("schema/versions")
    built = client.post(f"{AT}/exports", json={"format": "COCO"})
    assert built.is_success, built.text
    with zipfile.ZipFile(io.BytesIO(built.content)) as archive:
        files = {
            name: json.loads(archive.read(name)) for name in archive.namelist() if name.endswith(".json")
        }
    for file in files.values():
        del file["info"]  # it has the day of the export
    return {
        "schema": ask("schema"),
        "versions": versions,
        "documents": {str(v["version"]): ask(f"schema?version={v['version']}") for v in versions},  # type: ignore[attr-defined]
        "tasks": ask("tasks?archived=true"),
        "export": files,
    }


def main(key: str) -> None:
    with TestClient(visiofirm.create_app()) as client:  # starting up brings the database to date
        client.headers["Authorization"] = f"Bearer {key}"
        json.dump(observe(client), sys.stdout)


if __name__ == "__main__":
    main(sys.argv[1])
