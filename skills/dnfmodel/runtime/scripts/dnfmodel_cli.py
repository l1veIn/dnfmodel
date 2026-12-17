"""Entry point for the dnfmodel command. The Node launcher runs this with the prepared Python.

--home must take effect before any module resolves the workspace, so it is read here first.
"""
import os
import sys
from pathlib import Path


def _take_home(argv):
    for i, arg in enumerate(argv):
        if arg == "--home" and i + 1 < len(argv):
            os.environ["DNFMODEL_HOME"] = argv[i + 1]
            return argv[:i] + argv[i + 2:]
        if arg.startswith("--home="):
            os.environ["DNFMODEL_HOME"] = arg.split("=", 1)[1]
            return argv[:i] + argv[i + 1:]
        if not arg.startswith("-"):
            break
    return argv


if __name__ == "__main__":
    args = _take_home(sys.argv[1:])
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from dnfmodel.cli import main
    raise SystemExit(main(args))
