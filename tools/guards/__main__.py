from __future__ import annotations

import sys

from tools.guards.functions import functions
from tools.guards.lists import ROOT, compare, lists
from tools.guards.modules import mypy_overrides, mypy_problems, override_problems
from tools.guards.source import count, python_files, rules
from tools.guards.suites import suites


def problems() -> list[str]:
    today = lists()
    found = functions(ROOT) | suites(ROOT)
    for path in python_files(ROOT, today["exempt"]):
        counts = count((ROOT / path).read_text(encoding="utf-8"))
        found.setdefault(path, {}).update({rule: counts[rule] for rule in rules(path)})
    listed = {
        path: {rule: n for rule, n in counts.items() if rule != "mypy"}
        for path, counts in today["files"].items()
    }
    return override_problems(mypy_overrides()) + compare(found, listed, "tools/guards.toml")


if __name__ == "__main__":
    breaches = mypy_problems() if "--mypy" in sys.argv[1:] else problems()
    print("\n".join(breaches) or "No new breach.")
    sys.exit(bool(breaches))
