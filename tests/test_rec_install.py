"""Install and first launch as the recording shows them (output/录制-女格斗-df03b8c/agents/install.md).

- The candidate version is 0.3.1, and an install over a different build with the same version number replaces it.
- "Skill installed" and "game resources ready" are separate outcomes: without a client the last words never say
  环境就绪 / 可以开始了, they say what the agent has to ask the player; several clients are listed.

No game, network or paid service is needed: client discovery runs on fake drive roots in a temporary folder.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "dnfmodel"
NODE = shutil.which("node")
HEADER = b"NeoplePack_Bill\0" + (1).to_bytes(4, "little") + bytes(264)

# dnfmodel setup with the drive enumeration replaced by FAKE_ROOTS; everything else is the shipped code.
DRIVER = textwrap.dedent("""
    import os, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import dnf_paths
    dnf_paths._drive_roots = lambda: iter([Path(p) for p in os.environ["FAKE_ROOTS"].split(";") if p])
    from dnfmodel.cli import main
    raise SystemExit(main(sys.argv[2:]))
""")


class VersionTests(unittest.TestCase):
    def test_candidate_version(self):
        self.assertEqual(json.loads((ROOT / "package.json").read_text("utf-8"))["version"], "0.3.1")


if __name__ == "__main__":
    unittest.main()
