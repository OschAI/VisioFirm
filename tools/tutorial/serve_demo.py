"""A clean VisioFirm instance for screenshots and the tutorial recording.

Its own cache directory, so nothing here touches the real projects in
~/.cache/visiofirm_cache. Usage: serve_demo.py CACHE_DIR [PORT]
"""

import json
import os
import sys
import threading
import time
from pathlib import Path

CACHE = sys.argv[1]
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8950
# Read when visiofirm is imported, so it must be set first.
os.environ["VISIOFIRM_CACHE_DIR"] = CACHE

import httpx  # noqa: E402
import uvicorn  # noqa: E402

import visiofirm  # noqa: E402
import visiofirm.plugins  # noqa: E402

# The tutorials show the core. An installed plugin would add its own sidebar
# entries and routes to every clip, so none is loaded unless VF_DEMO_PLUGINS=1
# asks for it.
if os.environ.get("VF_DEMO_PLUGINS") != "1":
    visiofirm.plugins.entry_points = lambda **_: []
from visiofirm.models.user import (  # noqa: E402
    create_user,
    generate_api_key,
    get_user_by_username,
    init_db,
)

init_db()
create_user("Demo", "User", "demo", "demo@visiofirm.local", "demo-pass", "VisioFirm")
user = get_user_by_username("demo")
assert user is not None
KEY = generate_api_key(user.id)

server = uvicorn.Server(
    uvicorn.Config(app=visiofirm.create_app(), host="127.0.0.1", port=PORT, log_level="warning")
)
threading.Thread(target=server.run, daemon=True).start()
for _ in range(120):
    try:
        if httpx.get(f"http://127.0.0.1:{PORT}/api/v1/health", timeout=5).status_code == 200:
            break
    except httpx.HTTPError:
        time.sleep(0.5)

# To a file, not to stdout: uvicorn logs on the same stream and interleaved
# writes have truncated the key mid-line before now.
Path(CACHE, "demo-session.json").write_text(
    json.dumps({"port": PORT, "cache": CACHE, "key": KEY, "user": "demo", "password": "demo-pass"})
)
print(f"READY port={PORT} cache={CACHE}", flush=True)
while True:
    time.sleep(3600)
