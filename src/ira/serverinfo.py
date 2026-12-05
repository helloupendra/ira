"""server_info: this server's health and a summary of its setup, from what its own user can read.

It asks for nothing it may not have: files under /proc, /etc/os-release, the package's own
metadata, ``systemctl`` as the server's user (never sudo), and the folders ``server_info.backups``
names. A part it cannot read says so, in those words, and the rest still comes back.

It never returns an environment value, a key, a token, a PIN, or what .env holds; of ira.yaml
only a summary: which model tiers there are, which channels are on, whether a feed owner is set.
Listening sockets are reported as port numbers and process names, never their addresses.
"""

from __future__ import annotations

import datetime as dt
import getpass
import json
import os
import platform
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from importlib import metadata
from pathlib import Path
from typing import Any

from ira.config import Settings

PACKAGE = "ira-assistant"
GB = 1024**3
# A command that has not answered by then is given up on: the tool must answer quickly.
COMMAND_SECONDS = 5.0
# At most this many files are looked at in one backup folder.
MAX_BACKUP_FILES = 10_000
_LISTEN = "0A"  # a TCP socket's state in /proc/net/tcp: LISTEN
_SOCKET = re.compile(r"socket:\[(\d+)\]")


def _user() -> str:
    try:
        return getpass.getuser()
    except (KeyError, OSError):  # no name for this uid (a container): say the number
        return str(os.getuid())


def run_command(argv: list[str]) -> str | None:
    """A read-only command's output, or None when it is not there or fails. Its environment is
    a plain one, so the server's own (its keys) never reaches it."""
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "SYSTEMD_PAGER": "", "SYSTEMD_COLORS": "0"}
    try:
        done = subprocess.run(  # noqa: S603  (fixed argv, no shell)
            argv, capture_output=True, text=True, timeout=COMMAND_SECONDS, env=env, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


class Unreadable(Exception):
    """A part of the answer this user cannot read."""


@dataclass
class ServerInfo:
    """Reads the server it runs on, with times in ``zone`` (the person's; else the server's).
    ``root`` and ``run`` are for tests: a folder that stands for "/", and what runs a command."""

    settings: Settings
    zone: dt.tzinfo | None = None
    root: Path = Path("/")
    run: Callable[[list[str]], str | None] = run_command
    clock: Callable[[], float] = time.time
    user: str = field(default_factory=_user)

    @property
    def not_readable(self) -> str:
        return f"not readable as the {self.user} user"

    def collect(self) -> dict[str, Any]:
        """Everything, read now."""
        parts: dict[str, Callable[[], Any]] = {
            "os": self._os,
            "cpu": self._cpu,
            "memory": self._memory,
            "disk": self._disk,
            "uptime": self._uptime,
            "load": self._load,
            "services": self._services,
            "listening": self._listening,
            "ira": self._ira,
            "security_updates": self._updates,
            "backups": self._backups,
            "config": self._config,
        }
        out: dict[str, Any] = {"server": "this Ira server", "read_at": self._time(self.clock())}
        for name, part in parts.items():
            try:
                out[name] = part()
            except (OSError, ValueError, IndexError, Unreadable):
                out[name] = self.not_readable
        return out

    # Reading.

    def _read(self, relative: str) -> str:
        try:
            return (self.root / relative).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise Unreadable(relative) from exc

    def _time(self, at: float) -> str:
        zone = self.zone or dt.datetime.now().astimezone().tzinfo
        return dt.datetime.fromtimestamp(at, zone).isoformat(timespec="minutes")

    # The parts.

    def _os(self) -> dict[str, Any]:
        release = dict(_key_values(self._read("etc/os-release")))
        try:
            kernel = self._read("proc/sys/kernel/osrelease").strip()
        except Unreadable:
            kernel = platform.release()
        return {
            "name": release.get("PRETTY_NAME") or platform.system(),
            "kernel": kernel,
            "machine": platform.machine(),
        }

    def _cpu(self) -> dict[str, Any]:
        out: dict[str, Any] = {"cores": os.cpu_count()}
        try:
            for line in self._read("proc/cpuinfo").splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "model name":
                    out["model"] = value.strip()
                    break
        except Unreadable:
            pass  # the count is enough
        return out

    def _memory(self) -> dict[str, Any]:
        kb = {key: int(value.split()[0]) for key, value in _colon_pairs(self._read("proc/meminfo"))}
        total, available = kb["MemTotal"] * 1024, kb["MemAvailable"] * 1024
        swap_total, swap_free = kb.get("SwapTotal", 0) * 1024, kb.get("SwapFree", 0) * 1024
        return {
            "total_gb": _gb(total),
            "used_gb": _gb(total - available),
            "available_gb": _gb(available),
            "used_percent": _percent(total - available, total),
            "swap_total_gb": _gb(swap_total),
            "swap_used_gb": _gb(swap_total - swap_free),
        }

    def _disk(self) -> dict[str, Any]:
        out = {"/": _usage(self.root)}
        data = self.settings.data_dir
        try:
            if data.is_dir() and os.stat(data).st_dev != os.stat(self.root).st_dev:
                out["data folder"] = _usage(data)
        except OSError:
            out["data folder"] = self.not_readable
        return out

    def _uptime(self) -> dict[str, Any]:
        seconds = float(self._read("proc/uptime").split()[0])
        return {"booted": self._time(self.clock() - seconds), "up_for": _duration(seconds)}

    def _load(self) -> dict[str, Any]:
        one, five, fifteen = (float(v) for v in self._read("proc/loadavg").split()[:3])
        return {"one_minute": one, "five_minutes": five, "fifteen_minutes": fifteen}

    def _services(self) -> list[dict[str, Any]]:
        """Each unit the patterns name: whether it runs, and since when. A pattern that names
        no unit here says so."""
        patterns = self.settings.server_info.units
        if not patterns:
            return []
        listed = self.run(
            ["systemctl", "list-units", "--all", "--plain", "--no-legend", "--no-pager", *patterns]
        )
        if listed is None:
            raise Unreadable("systemctl")
        units = [line.split()[0] for line in listed.splitlines() if line.strip()]
        missing = [
            {"unit": pattern, "state": "not installed"}
            for pattern in patterns
            if not any(_unit_matches(unit, pattern) for unit in units)
        ]
        if not units:
            return missing
        shown = self.run(
            ["systemctl", "show", "--no-pager"]
            + ["--property=Id,ActiveState,SubState,ActiveEnterTimestamp", *units]
        )
        if shown is None:
            raise Unreadable("systemctl show")
        out = []
        for block in shown.strip().split("\n\n"):
            values = dict(_key_values(block))
            if not values.get("Id"):
                continue
            entry = {"unit": values["Id"], "state": values.get("ActiveState", "")}
            if values.get("SubState"):
                entry["state"] += f" ({values['SubState']})"
            if values.get("ActiveEnterTimestamp"):
                entry["since"] = values["ActiveEnterTimestamp"]
            out.append(entry)
        return out + missing

    def _listening(self) -> list[dict[str, Any]]:
        """Listening TCP ports and the process holding each, when this user may see it."""
        inodes: dict[str, int] = {}
        for table in ("proc/net/tcp", "proc/net/tcp6"):
            try:
                lines = self._read(table).splitlines()[1:]
            except Unreadable:
                continue
            for line in lines:
                fields = line.split()
                if len(fields) > 9 and fields[3] == _LISTEN:
                    inodes[fields[9]] = int(fields[1].rsplit(":", 1)[1], 16)
        if not inodes:
            raise Unreadable("proc/net/tcp")
        owners = self._socket_owners(set(inodes))
        seen = {(port, owners.get(inode, self.not_readable)) for inode, port in inodes.items()}
        return [{"port": port, "process": name} for port, name in sorted(seen)]

    def _socket_owners(self, inodes: set[str]) -> dict[str, str]:
        """{socket inode: process name}, from the processes this user may look into."""
        owners: dict[str, str] = {}
        for pid in (self.root / "proc").glob("[0-9]*"):
            try:
                links = [os.readlink(fd) for fd in (pid / "fd").iterdir()]
                name = (pid / "comm").read_text(encoding="utf-8").strip()
            except OSError:  # another user's process, or gone
                continue
            for link in links:
                found = _SOCKET.fullmatch(link)
                if found and found.group(1) in inodes:
                    owners[found.group(1)] = name
        return owners

    def _ira(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "version": self.not_readable,
            "commit": self.not_readable,
            "python": platform.python_version(),
        }
        try:
            distribution = metadata.distribution(PACKAGE)
        except metadata.PackageNotFoundError:
            return out
        out["version"] = distribution.version
        origin = json.loads(distribution.read_text("direct_url.json") or "{}")
        commit = (origin.get("vcs_info") or {}).get("commit_id")
        if commit:
            out["commit"] = commit
        elif origin.get("dir_info") is not None:
            out["commit"] = "installed from a folder, not from git"
        else:
            out["commit"] = "installed from a package, not from git"
        try:
            out["last_restart"] = self._time(self._started())
        except Unreadable:
            out["last_restart"] = self.not_readable
        return out

    def _started(self) -> float:
        """When this process started: its start in clock ticks after boot, and the boot time."""
        stat = self._read("proc/self/stat")
        ticks = int(stat.rsplit(")", 1)[1].split()[19])  # field 22, after the command's name
        boot = next(
            int(line.split()[1])
            for line in self._read("proc/stat").splitlines()
            if line.startswith("btime ")
        )
        return boot + ticks / os.sysconf("SC_CLK_TCK")

    def _updates(self) -> dict[str, Any]:
        """What Ubuntu's update notifier last counted, which any user may read."""
        text = self._read("var/lib/update-notifier/updates-available")
        pending = re.search(r"(\d+) updates? can be applied", text)
        security = re.search(r"(\d+) of these updates? (?:is a|are) (?:standard )?security", text)
        return {
            "pending": int(pending.group(1)) if pending else 0,
            "security": int(security.group(1)) if security else 0,
            "reboot_required": (self.root / "var/run/reboot-required").exists(),
        }

    def _backups(self) -> list[dict[str, Any]] | str:
        folders = self.settings.server_info.backups
        if not folders:
            return "no backup folder is named (server_info.backups in ira.yaml)"
        out = []
        for folder in folders:
            entry: dict[str, Any] = {"folder": folder.name or str(folder)}
            try:
                times = [
                    path.stat().st_mtime
                    for _, path in zip(range(MAX_BACKUP_FILES), folder.rglob("*"), strict=False)
                    if path.is_file()
                ]
            except OSError:
                entry["newest"] = self.not_readable
            else:
                entry["files"] = len(times)
                entry["newest"] = self._time(max(times)) if times else "no files"
            out.append(entry)
        return out

    def _config(self) -> dict[str, Any]:
        """ira.yaml in outline: names and switches, never a key, nor which variable holds it."""
        s = self.settings
        return {
            "assistant_tier": s.assistant.tier,
            "model_tiers": {name: list(refs) for name, refs in s.models.tiers.items()},
            "voice": {"speech_to_text": s.voice.stt.type, "text_to_speech": s.voice.tts.type},
            "channels": {
                "web": True,
                "public_url_set": bool(s.channels.http.public_url),
                "telegram": s.channels.telegram.enabled,
            },
            "feed_owner_set": bool(s.feed.owner),
            "feed_github": s.feed.github is not None,
            "market_feed": bool(s.market.url),
            "web_push": s.push.enabled and bool(s.feed.owner),
            "specialists": s.specialists.enabled,
            "tool_modules": len(s.tools),
        }


def _colon_pairs(text: str) -> list[tuple[str, str]]:
    """Lines of "Key:   value" (/proc/meminfo)."""
    split = (line.partition(":") for line in text.splitlines())
    return [(key.strip(), value) for key, sep, value in split if sep]


def _key_values(text: str) -> list[tuple[str, str]]:
    """KEY=value lines (os-release, systemctl show), quotes taken off."""
    out = []
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip():
            out.append((key.strip(), value.strip().strip('"')))
    return out


def _unit_matches(unit: str, pattern: str) -> bool:
    """systemctl's own match: a pattern without a type means a service."""
    return fnmatchcase(unit, pattern) or fnmatchcase(unit.removesuffix(".service"), pattern)


def _usage(path: Path) -> dict[str, Any]:
    usage = shutil.disk_usage(path)
    return {
        "total_gb": _gb(usage.total),
        "used_gb": _gb(usage.used),
        "free_gb": _gb(usage.free),
        "used_percent": _percent(usage.used, usage.total),
    }


def _gb(size: float) -> float:
    return round(size / GB, 1)


def _percent(part: float, whole: float) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _duration(seconds: float) -> str:
    days, rest = divmod(int(seconds), 86_400)
    hours, rest = divmod(rest, 3_600)
    minutes = rest // 60
    if days:
        return f"{days} d {hours} h"
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"
