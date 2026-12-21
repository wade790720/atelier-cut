"""Atelier Cut CLI entrypoint. Usage: python tools/studio.py <command> -h

Thin facade over tools/atelier/ for backward compatibility with existing scripts and docs.
"""
import sys
from pathlib import Path

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from atelier import *  # noqa: F401,F403
from atelier.common import _media_info  # noqa: F401
from atelier.cli import CLI_DOC as __doc__, main, selftest

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        selftest()
    else:
        main()
