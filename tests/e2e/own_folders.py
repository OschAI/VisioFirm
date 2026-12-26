"""Folders of its own for the end-to-end server, never the developer's: import it before visiofirm."""

import os
import tempfile

# visiofirm reads it, and makes the folder, as it is imported.
if not os.environ.get("VISIOFIRM_CACHE_DIR", "").strip():
    os.environ["VISIOFIRM_CACHE_DIR"] = tempfile.mkdtemp(prefix="vf-e2e-cache-")

# The assistant session installs MCP clients there, not in the real agents' configuration.
os.environ.setdefault("VISIOFIRM_MCP_HOME", tempfile.mkdtemp(prefix="vf-e2e-home-"))
for agent_dir in (".qwen", ".hermes"):
    os.makedirs(os.path.join(os.environ["VISIOFIRM_MCP_HOME"], agent_dir), exist_ok=True)
