"""Fill a VisioFirm instance with one project per annotation type.

Used for the documentation recordings. Sample images are frames lifted from
the product's own setup-card clips, so the demo shows real scenes rather than
synthetic noise.

    python tools/tutorial/seed.py <base-url> <api-key> <samples-dir>
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import httpx

PROJECTS = [
    ("Highway Traffic", "Bounding Box", ["car", "truck", "bus"], "road"),
    ("Parking Aerial", "Oriented Bounding Box", ["car", "van"], "aerial"),
    ("Animal Shapes", "Segmentation", ["horse", "field"], "horse"),
    ("Pet Sorting", "Classification", ["cat", "dog"], "cat"),
    ("Depth Scenes", "3D Bounding Box", ["car", "truck"], "traffic"),
]


def upload(client: httpx.Client, files: list[Path]) -> str:
    upload_id = client.post("/uploads").json()["upload_id"]
    for index, path in enumerate(files):
        data = path.read_bytes()
        client.put(
            f"/uploads/{upload_id}/chunks",
            files={"chunk": (path.name, data)},
            data={"file_id": f"f{index}", "chunk_index": 0},
        )
        client.post(
            f"/uploads/{upload_id}/files",
            data={"file_id": f"f{index}", "filename": path.name,
                  "total_chunks": 1, "checksum": hashlib.md5(data).hexdigest()},
        )
    return upload_id


def main() -> int:
    base, key, samples = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    client = httpx.Client(base_url=f"{base}/api/v1",
                          headers={"Authorization": f"Bearer {key}"}, timeout=300)

    for name, setup_type, classes, prefix in PROJECTS:
        files = sorted(samples.glob(f"{prefix}_*.jpg"))
        if not files:
            print(f"  no samples for {name}; skipped")
            continue
        response = client.post("/projects", json={
            "name": name, "description": f"{setup_type} example",
            "setup_type": setup_type, "classes": classes,
            "upload_id": upload(client, files),
        })
        body = response.json()
        print(f"  {response.status_code}  {name:18} {setup_type:22} "
              f"{body.get('image_count', 0)} images")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
