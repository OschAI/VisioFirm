"""The ``visiofirm`` command line.

    visiofirm                       start the server and open a browser
    visiofirm setup                 interactive first-run configuration
    visiofirm serve   [-i] …        start the server, with options
    visiofirm worker                run queued jobs in a separate process
    visiofirm config  show|set|path
    visiofirm users   list|add|passwd|sign-out|enable|reset-2fa|api-key
    visiofirm workspaces list|invite
    visiofirm projects list|show|archive|unarchive|delete
    visiofirm db      status|upgrade|import
    visiofirm doctor                check the install
    visiofirm support-bundle        a redacted zip for a bug report

``serve`` and ``worker`` are the two halves of a split deployment: the
platform serves the API and the UI without a model stack, and workers execute
inference. Run neither and you get both in one process, which is what bare
``visiofirm`` has always done.

The others talk to a server, from any machine, as ``git`` talks to a remote:

    visiofirm login http://labels.acme.com      sign in once; stores an access token
    visiofirm clone warehouse-ppe --ref v3      the dataset at a tag, branch or commit
    visiofirm status | log | diff v2 v3         where the annotations stand
    visiofirm create Harbour --type "Bounding Box" --classes boat,buoy ./photos

Each feature has a module here, with its commands and their options, which
``command_line`` puts together; ``server``, ``arguments`` and ``answers`` hold
what they share.
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    """Run a command; returns 0 when done, 1 when it failed, 2 when used wrongly.

    Ended from outside, it is 128 and the signal's number, as a shell has it: 130 after Ctrl-C.
    """
    try:
        # Here, since loading them takes a second in which Ctrl-C is pressed as well.
        from visiofirm.cli import command_line
    except KeyboardInterrupt:
        print("✗ Stopped", file=sys.stderr)
        return 130
    except ImportError as exc:
        if exc.name != "cv2":
            raise
        from visiofirm.inference.opencv_build import REPLACED, repair_here

        print(f"✗ {REPLACED} with one that does not load here: {exc}", file=sys.stderr)
        print(f"  Bring it back with: {repair_here()}", file=sys.stderr)
        return 1
    return command_line.main(argv)
