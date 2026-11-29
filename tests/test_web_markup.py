"""The web app draws an answer's **bold** and `code` as nodes, never as HTML."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_answers_show_bold_and_code_without_html():
    script = Path(__file__).parent / "web_markup_scenarios.js"
    run = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=60, check=False
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "markup scenarios: ok" in run.stdout
