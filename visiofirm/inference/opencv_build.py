"""The OpenCV build VisioFirm runs on, and how an install gets it back.

docTR and Ultralytics require ``opencv-python`` and RapidOCR ``opencv-python-headless``. Both unpack into the
``cv2`` folder of ``opencv-contrib-python-headless``, over it or under it as the installer happens to finish, and
no requirement can keep them out. They have one tracker of seven, and ``opencv-python`` does not even load on a
Linux without a desktop. This module is read when ``cv2`` cannot be, so it does not import it.
"""

from __future__ import annotations

import importlib.util
import sys

BUILD = "opencv-contrib-python-headless"
REPLACED = "Another package replaced VisioFirm's OpenCV"


def repair_command(python: str | None = None) -> str:
    """Puts the build back, with the installer this environment has; for the one of ``python``, if named."""
    where = f'"{python}"' if python and " " in python else python
    if importlib.util.find_spec("pip") is not None:
        pip = f"{where} -m pip" if where else "pip"
        return f"{pip} install --force-reinstall --no-deps {BUILD}"
    into = f" --python {where}" if where else ""
    return f"uv pip install{into} --reinstall --no-deps {BUILD}"


def repair_here() -> str:
    """The command as somebody at this machine runs it, whichever environment is active."""
    return repair_command(sys.executable)
