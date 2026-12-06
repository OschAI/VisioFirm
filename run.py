"""Launch the VisioFirm web application.

Kept because ``python run.py`` has always worked from a clone. The
implementation lives in :mod:`visiofirm.cli.serve`, which is what the
installed ``visiofirm`` command and the container both use.
"""

from __future__ import annotations

import sys

from visiofirm.cli import main

if __name__ == "__main__":
    sys.exit(main(["serve", *sys.argv[1:]]))
