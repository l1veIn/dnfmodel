"""The project's scripts folder holds the shared NPK reader and the H3 runner helpers."""
import sys
from pathlib import Path

def _scripts():
    """The shared scripts folder: next to the kit when installed (runtime/scripts), at the repository root in development."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "scripts" / "dnfmodel_env.py").is_file():
            return parent / "scripts"
    return here.parents[5] / "scripts"


sys.path.insert(0, str(_scripts()))
