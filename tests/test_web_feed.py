"""The web app's feed (plain JavaScript, no build step), run in Node with a browser's parts
stubbed: a feed item's Telegram-style HTML becomes only allowed elements, the feed shows only
when the server has one for this person, live items land where they belong, and a
notification's link opens the feed at its item."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_the_feed_page_draws_safely_and_follows_the_server():
    script = Path(__file__).parent / "web_feed_scenarios.js"
    run = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=60, check=False
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "feed scenarios: ok" in run.stdout
