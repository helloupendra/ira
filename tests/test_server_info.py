"""server_info: the Ira server's health from local reads, never a secret, owners only."""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

import pytest

from ira import serverinfo
from ira.config import Settings
from ira.models.fake import ScriptedProvider
from ira.serverinfo import ServerInfo, run_command
from ira.specialists import Specialists
from ira.tools.registry import ToolRegistry

from .conftest import make_runtime

PASSWORD = "correct-horse-battery"  # pragma: allowlist secret
# A Linux server's /proc, made in a folder with symlinks; and a POSIX `env` to run.
posix_only = pytest.mark.skipif(os.name == "nt", reason="stands in for a Linux server")
NOW = 1_800_000_000.0
UTC = dt.UTC

LIST_UNITS = (
    "ira@me.service loaded active running IRA (me)\n"
    "cloudflared.service loaded active running cloudflared\n"
)
SHOW = (
    "Id=ira@me.service\nActiveState=active\nSubState=running\n"
    "ActiveEnterTimestamp=Fri 2026-12-04 10:00:01 UTC\n\n"
    "Id=cloudflared.service\nActiveState=failed\nSubState=failed\nActiveEnterTimestamp=\n"
)
TCP = (
    "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  "
    "timeout inode\n"
    "   0: 0100007F:223D 00000000:0000 0A 00000000:00000000 00:00000000 00000000  999 "
    "0 12345 1 0000000000000000 100 0 0 10 0\n"
    "   1: 00000000:0016 00000000:0000 0A 00000000:00000000 00:00000000 00000000    0 "
    "0 999 1 0000000000000000 100 0 0 10 0\n"
    "   2: 0100007F:9C40 0100007F:223D 01 00000000:00000000 00:00000000 00000000  999 "
    "0 777 1 0000000000000000 100 0 0 10 0\n"
)


def write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def fake_root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    write(root, "etc/os-release", 'NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 24.04.1 LTS"\n')
    write(root, "proc/sys/kernel/osrelease", "6.8.0-1015-example\n")
    write(root, "proc/cpuinfo", "processor\t: 0\nmodel name\t: Example CPU @ 2.0GHz\n")
    write(
        root,
        "proc/meminfo",
        "MemTotal:        4194304 kB\nMemFree:          500000 kB\n"
        "MemAvailable:    1048576 kB\nSwapTotal:       2097152 kB\nSwapFree:        1048576 kB\n",
    )
    write(root, "proc/uptime", "93784.25 180000.00\n")
    write(root, "proc/loadavg", "0.52 0.48 0.40 2/310 4242\n")
    write(root, "proc/net/tcp", TCP)
    write(root, "proc/stat", "cpu  1 2 3\nbtime 1799996400\n")
    write(
        root,
        "proc/self/stat",
        "4242 (ira serve) S" + " 0" * 18 + f" {300 * os.sysconf('SC_CLK_TCK')}\n",
    )
    write(root, "proc/4242/comm", "ira\n")
    (root / "proc/4242/fd").mkdir(parents=True)
    os.symlink("socket:[12345]", root / "proc/4242/fd/7")
    write(
        root,
        "var/lib/update-notifier/updates-available",
        "\n5 updates can be applied immediately.\n"
        "3 of these updates are standard security updates.\n"
        "To see these additional updates run: apt list --upgradable\n",
    )
    write(root, "var/run/reboot-required", "*** System restart required ***\n")
    return root


class Commands:
    """What systemctl answers, and every command asked for."""

    def __init__(self, answers: dict[str, str | None]) -> None:
        self.answers = answers
        self.asked: list[list[str]] = []

    def __call__(self, argv: list[str]) -> str | None:
        self.asked.append(argv)
        return self.answers.get(argv[1])


class FakeDistribution:
    version = "0.2.0"

    def __init__(self, origin: dict[str, Any]) -> None:
        self.origin = origin

    def read_text(self, name: str) -> str | None:
        return json.dumps(self.origin) if name == "direct_url.json" else None


def reader(settings: Settings, root: Path, commands: Commands) -> ServerInfo:
    return ServerInfo(settings, zone=UTC, root=root, run=commands, clock=lambda: NOW, user="ira")


@posix_only
def test_it_reads_the_server_from_local_files_and_systemctl(fake_root, tmp_path, monkeypatch):
    backups = tmp_path / "backups"
    backups.mkdir()
    for name, at in (("old.tar.gz", NOW - 7200), ("new.tar.gz", NOW - 600)):
        (backups / name).write_bytes(b"x")
        os.utime(backups / name, (at, at))
    commit = "0123456789abcdef0123456789abcdef01234567"  # pragma: allowlist secret
    origin = {
        "url": "https://github.com/example/ira",
        "vcs_info": {"vcs": "git", "commit_id": commit},
    }
    monkeypatch.setattr(serverinfo.metadata, "distribution", lambda name: FakeDistribution(origin))
    settings = Settings(data_dir=tmp_path, server_info={"enabled": True, "backups": [backups]})
    commands = Commands({"list-units": LIST_UNITS, "show": SHOW})

    info = reader(settings, fake_root, commands).collect()

    assert info["server"] == "this Ira server"
    assert info["os"]["name"] == "Ubuntu 24.04.1 LTS"
    assert info["os"]["kernel"] == "6.8.0-1015-example"
    assert info["cpu"]["model"] == "Example CPU @ 2.0GHz"
    assert info["memory"] == {
        "total_gb": 4.0,
        "used_gb": 3.0,
        "available_gb": 1.0,
        "used_percent": 75.0,
        "swap_total_gb": 2.0,
        "swap_used_gb": 1.0,
    }
    assert info["disk"]["/"]["total_gb"] > 0
    assert info["uptime"]["up_for"] == "1 d 2 h"
    assert info["load"] == {"one_minute": 0.52, "five_minutes": 0.48, "fifteen_minutes": 0.4}
    assert info["services"] == [
        {
            "unit": "ira@me.service",
            "state": "active (running)",
            "since": "Fri 2026-12-04 10:00:01 UTC",
        },
        {"unit": "cloudflared.service", "state": "failed (failed)"},
        {"unit": "fail2ban*", "state": "not installed"},
    ]
    # Ports and process names only: never an address. Another user's process stays unnamed.
    assert info["listening"] == [
        {"port": 22, "process": "not readable as the ira user"},
        {"port": 8765, "process": "ira"},
    ]
    assert "0100007F" not in json.dumps(info) and "127.0.0.1" not in json.dumps(info)
    assert info["ira"]["version"] == "0.2.0"
    assert info["ira"]["commit"] == commit
    assert info["ira"]["last_restart"] == "2027-01-15T07:05+00:00"
    assert info["security_updates"] == {"pending": 5, "security": 3, "reboot_required": True}
    assert info["backups"] == [
        {"folder": "backups", "files": 2, "newest": "2027-01-15T07:50+00:00"}
    ]
    # Read, never escalated: only systemctl, and never sudo.
    assert {argv[0] for argv in commands.asked} == {"systemctl"}


def test_what_it_cannot_read_says_so_and_the_rest_still_comes(tmp_path, monkeypatch):
    def missing(name: str) -> Any:
        raise serverinfo.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(serverinfo.metadata, "distribution", missing)
    empty = tmp_path / "empty"
    empty.mkdir()
    settings = Settings(data_dir=tmp_path)
    info = reader(settings, empty, Commands({})).collect()
    unreadable = "not readable as the ira user"
    for part in ("memory", "uptime", "load", "services", "listening", "security_updates"):
        assert info[part] == unreadable, part
    assert info["ira"]["version"] == unreadable
    assert info["cpu"]["cores"] == os.cpu_count()
    assert info["backups"] == "no backup folder is named (server_info.backups in ira.yaml)"
    assert info["config"]["specialists"] is False


@posix_only
def test_a_git_install_and_a_folder_install_are_told_apart(fake_root, tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path)
    monkeypatch.setattr(
        serverinfo.metadata, "distribution", lambda name: FakeDistribution({"dir_info": {}})
    )
    info = reader(settings, fake_root, Commands({})).collect()
    assert info["ira"]["commit"] == "installed from a folder, not from git"


# Fake values, set in the environment and .env for the test only.
SECRETS = {
    "OPENAI_API_KEY": "sk-test-openai-0123456789",  # pragma: allowlist secret gitleaks:allow
    "TELEGRAM_BOT_TOKEN": "123456:test-telegram-token",  # pragma: allowlist secret gitleaks:allow
    "IRA_FEED_KEY": "feed-key-0123456789abcdefghij",  # pragma: allowlist secret gitleaks:allow
    "IRA_MARKET_KEY": "market-key-0123456789",  # pragma: allowlist secret gitleaks:allow
    "IRA_GITHUB_TOKEN": "ghp_test0123456789",  # pragma: allowlist secret gitleaks:allow
}


@posix_only
def test_it_never_returns_a_secret_nor_where_one_is_kept(fake_root, tmp_path, monkeypatch):
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    (tmp_path / ".env").write_text(
        "".join(f"{k}={v}\n" for k, v in SECRETS.items()), encoding="utf-8"
    )
    settings = Settings(
        data_dir=tmp_path,
        config_dir=tmp_path,
        models={
            "providers": {
                "openai": {
                    "type": "openai",
                    "api_key_env": "OPENAI_API_KEY",  # pragma: allowlist secret
                }
            },
            "tiers": {"default": ["openai:gpt-4o-mini"], "fast": ["openai:gpt-4o-mini"]},
        },
        channels={"telegram": {"enabled": True}},
        feed={"owner": "avery@example.com", "github": {"login": "avery-example"}},
        market={"url": "https://prices.example.com/quotes"},
        specialists={"enabled": True},
        server_info={"enabled": True},
    )
    info = reader(settings, fake_root, Commands({"list-units": LIST_UNITS, "show": SHOW})).collect()
    shown = json.dumps(info)
    for name, value in SECRETS.items():
        assert value not in shown
        assert name not in shown
    assert ".env" not in shown and "api_key" not in shown
    assert info["config"] == {
        "assistant_tier": "default",
        "model_tiers": {"default": ["openai:gpt-4o-mini"], "fast": ["openai:gpt-4o-mini"]},
        "voice": {"speech_to_text": "none", "text_to_speech": "none"},
        "channels": {"web": True, "public_url_set": False, "telegram": True},
        "feed_owner_set": True,
        "feed_github": True,
        "market_feed": True,
        "web_push": True,
        "specialists": True,
        "tool_modules": 0,
    }


@posix_only
def test_a_command_runs_without_the_servers_environment(monkeypatch):
    monkeypatch.setenv("IRA_TEST_SECRET", "s3cr3t-value-for-the-test")
    out = run_command(["env"])
    assert out is not None and "LC_ALL=C" in out
    assert "s3cr3t-value-for-the-test" not in out
    assert run_command(["no-such-command-here"]) is None


def test_only_the_servers_owners_get_the_tool_and_only_when_switched_on(tmp_path):
    for enabled in (True, False):
        settings = Settings(data_dir=tmp_path, server_info={"enabled": enabled})
        runtime = make_runtime(registry=ToolRegistry(), settings=settings)
        owner = runtime.accounts.create_user(f"o{enabled}@example.com", PASSWORD, "owner")
        admin = runtime.accounts.create_user(f"a{enabled}@example.com", PASSWORD, "admin")
        names = {t.name for t in runtime.personal_tools(owner.id)}
        assert ("server_info" in names) is enabled
        assert "server_info" not in {t.name for t in runtime.personal_tools(admin.id)}


@pytest.mark.anyio
async def test_the_tool_answers_with_the_servers_own_reads(tmp_path):
    settings = Settings(data_dir=tmp_path, server_info={"enabled": True})
    runtime = make_runtime(registry=ToolRegistry(), settings=settings)
    owner = runtime.accounts.create_user("owner@example.com", PASSWORD, "owner")
    tool = next(t for t in runtime.personal_tools(owner.id) if t.name == "server_info")
    assert tool.tier == 0 and tool.source == "ira"
    info = await tool.run({})
    assert info["server"] == "this Ira server" and "config" in info


@pytest.mark.anyio
async def test_the_desk_watcher_owns_server_info(tmp_path):
    provider = ScriptedProvider(["Both servers are fine."])
    settings = Settings(data_dir=tmp_path, server_info={"enabled": True})
    runtime = make_runtime(provider=provider, registry=ToolRegistry(), settings=settings)
    owner = runtime.accounts.create_user("owner@example.com", PASSWORD, "owner")
    runtime.assistant.specialists = Specialists(runtime.gateway)
    reply = await runtime.assistant.ask("server ki info do", user_id=owner.id)
    assert reply.specialist == "desk"
    offered = {t["name"] for t in provider.calls[0]["tools"]}
    assert "server_info" in offered and "mode_switch" in offered
    assert "note_read" not in offered and "remind_me" not in offered
    system = provider.calls[0]["messages"][0].text
    assert "server_info (this Ira server) and desk_server_info" in system
