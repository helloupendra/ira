"""The web app's modes (plain JavaScript, no build step), run in Node with a browser's parts
stubbed: Ira opens in Sukoon, a switch reaches the server, an offer changes nothing until it
is answered, and Market shows only what the price feed sent."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_modes_switch_and_ask_the_server():
    script = Path(__file__).parent / "web_modes_scenarios.js"
    result = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
