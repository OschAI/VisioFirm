"""Fail if a wheel makes an AGPL dependency anything but an opt-in extra.

VisioFirm is Apache-2.0 and its default install, model stack included, must
stay that way. Ultralytics is AGPL-3.0: it may appear only under its own
``ultralytics`` extra, never in the base requirements or another extra.

    python tools/check_licences.py dist/visiofirm-*.whl
"""

from __future__ import annotations

import re
import sys
import zipfile
from email.parser import Parser

COPYLEFT = {"ultralytics"}
ALLOWED_EXTRA = "ultralytics"


def offending(metadata: str) -> list[str]:
    """``Requires-Dist`` lines that pull a copyleft package outside its own extra."""
    problems = []
    for requirement in Parser().parsestr(metadata).get_all("Requires-Dist") or []:
        name = re.split(r"[\s;<>=!~\[(]", requirement, maxsplit=1)[0].lower()
        extra = re.search(r"""extra\s*==\s*["']([^"']+)["']""", requirement)
        if name in COPYLEFT and (extra is None or extra.group(1) != ALLOWED_EXTRA):
            problems.append(requirement)
    return problems


def main(wheels: list[str]) -> int:
    failed = False
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
            problems = offending(archive.read(name).decode())
        for problem in problems:
            print(f"{wheel}: copyleft requirement outside the '{ALLOWED_EXTRA}' extra: {problem}")
        failed = failed or bool(problems)
    if not failed:
        print(f"OK: {', '.join(sorted(COPYLEFT))} only under the '{ALLOWED_EXTRA}' extra")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
