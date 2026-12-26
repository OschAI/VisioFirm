"""What somebody answers in the first setup holds at once: for the first account, and for the server after it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PASSWORD = "p@ss/w:rd ${x}%"
# The wizard as on a fresh install, in a process of its own: what is typed, then where the account and the
# server would go.
FIRST_RUN = """
import builtins, getpass, json, sys
from visiofirm.cli import command_line, console, serve, setup
from visiofirm.config import get_settings
from visiofirm.db.engine import address

typed = iter(json.loads(sys.argv[1]))
console.interactive = lambda: True
builtins.input = lambda prompt="": next(typed)
getpass.getpass = lambda prompt="": next(typed)
told = {}

def account():
    told["account"] = [address().host, address().password]

def server(args):
    told["server"] = [address().host, get_settings().port, get_settings().host]
    return 0

setup._offer_first_account = account
serve.serve = server
code = command_line.main([])
print("TOLD " + json.dumps(told | {"code": code}))
"""


def test_the_answers_hold_for_the_first_account_and_the_first_server(tmp_path: Path) -> None:
    network = ["", "", "9791"]
    database = ["2", "db.test", "", "", "", PASSWORD]
    models = ["", ""]
    ran = subprocess.run(
        [sys.executable, "-c", FIRST_RUN, json.dumps([*network, *database, *models, "y"])],
        env={k: v for k, v in os.environ.items() if not k.startswith("VISIOFIRM_")}
        | {"VISIOFIRM_CACHE_DIR": str(tmp_path / "cache")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    told = [line for line in ran.stdout.splitlines() if line.startswith("TOLD ")]
    assert told, ran.stdout + ran.stderr
    assert json.loads(told[0].removeprefix("TOLD ")) == {
        "account": ["db.test", PASSWORD],
        "server": ["db.test", 9791, "127.0.0.1"],
        "code": 0,
    }
