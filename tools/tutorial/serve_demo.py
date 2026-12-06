"""A clean VisioFirm instance for screenshots and the tutorial recording.

Its own cache directory, so nothing here touches the real projects in
~/.cache/visiofirm_cache.
"""
import os, sys, threading, time

CACHE = sys.argv[1]
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8950
os.environ["VISIOFIRM_CACHE_DIR"] = CACHE

import uvicorn
import visiofirm
from visiofirm.models.user import create_user, init_db

init_db()
create_user("Demo", "User", "demo", "demo@visiofirm.local", "demo-pass", "VisioFirm")

app = visiofirm.create_app()
server = uvicorn.Server(uvicorn.Config(app=app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
import httpx
for _ in range(120):
    try:
        if httpx.get(f"http://127.0.0.1:{PORT}/api/v1/health", timeout=5).status_code == 200:
            break
    except Exception:
        time.sleep(0.5)
print(f"READY port={PORT} cache={CACHE}", flush=True)
while True:
    time.sleep(3600)
