"""Rewrite the golden files: ``python -m tools.statements``."""

from __future__ import annotations

import os

from tools.statements import golden_file, record


def main() -> None:
    server = os.environ.get("VISIOFIRM_DATABASE_URL", "")
    servers = {"sqlite": ""} | ({"postgresql": server} if server.startswith("postgresql") else {})
    for backend, url in servers.items():
        path = golden_file(backend)
        path.write_text(record(url), encoding="utf-8", newline="\n")
        print(f"Wrote {path}")
    if "postgresql" not in servers:
        print("PostgreSQL's was left alone: name a server in VISIOFIRM_DATABASE_URL to write it too")


if __name__ == "__main__":
    main()
