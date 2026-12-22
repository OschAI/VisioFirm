"""Start this version on an existing install and print what it answers; run in a process of its own."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from observe import observe

import visiofirm
from visiofirm import invitations


def main(key: str) -> None:
    # The recorded invitation lasts a week: it is asked about as of the day of the recording.
    invitations._now = lambda: datetime(2026, 12, 17, 12, tzinfo=UTC)
    with TestClient(visiofirm.create_app()) as client:  # starting up brings the database to date
        client.headers["Authorization"] = f"Bearer {key}"
        client.base_url = f"{client.base_url}/api/v1"
        json.dump(observe(client), sys.stdout)


if __name__ == "__main__":
    main(sys.argv[1])
