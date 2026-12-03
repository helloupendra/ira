"""The web app's "What Ira knows about you" (plain JavaScript, no build step), run in Node with a
browser's parts stubbed: the fast path's routes are listed, and its switches and "Forget it"
reach the server."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_fast_path_is_shown_switched_and_forgotten():
    script = Path(__file__).parent / "web_knows_scenarios.js"
    result = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
