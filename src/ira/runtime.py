"""Wire configuration into live objects: store, gateway, tools, voice, accounts."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any

from ira import overrides, setupcode
from ira.accounts import Accounts
from ira.approval_keys import ApprovalKeys
from ira.approvals import Approvals, covered
from ira.assistant import Assistant
from ira.businesses import Businesses
from ira.config import ConfigError, ProviderConfig, Settings, secret
from ira.conversations import Conversations
from ira.devices import DeviceHub, Devices
from ira.drop import Drop
from ira.droplinks import DropLinks
from ira.fastpath.service import FastPath
from ira.feed import CITED, MIN_KEY_CHARS, ON_SCREEN, Feed
from ira.learning.learner import Learner
from ira.learning.people import people_tools
from ira.learning.reminders import reminder_tools
from ira.learning.service import LearningService
from ira.market import MarketFeed, quote_tool
from ira.models.anthropic import AnthropicProvider
from ira.models.base import ChatProvider
from ira.models.fake import RouterProvider
from ira.models.gateway import Gateway, Price
from ira.models.http import Auth, BearerAuth, HeaderKeyAuth, HttpClient, NoAuth
from ira.models.openai_compat import OpenAICompatProvider
from ira.modes import ModeState
from ira.modes import frame as mode_frame
from ira.notes import Notes
from ira.overrides import DEFAULT_VOICES
from ira.search import Search
from ira.specialists import Specialists
from ira.store import Store
from ira.tools.actions import ActionGuard
from ira.tools.loader import load_tool_modules
from ira.tools.personal import PersonalTool
from ira.tools.registry import ToolContext, ToolRegistry, default_registry
from ira.usersettings import UserSettings, now_for
from ira.voice.providers import (
    ChatAudioSTT,
    FakeSTT,
    FakeTTS,
    OpenAITTS,
    PollyTTS,
    SpeechToText,
    TextToSpeech,
    WhisperSTT,
)

log = logging.getLogger("ira")

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
}


DEVICE_KINDS = {"mac": "Mac", "android": "Android", "ios": "iPhone"}
LIVE_CALLS_FILE = "live-calls.json"
MAX_DEVICES_IN_PROMPT = 6


@dataclass
class Runtime:
    settings: Settings
    store: Store
    registry: ToolRegistry
    gateway: Gateway
    guard: ActionGuard
    accounts: Accounts
    conversations: Conversations
    assistant: Assistant
    stt: SpeechToText | None = None
    tts: TextToSpeech | None = None
    http_clients: list[HttpClient] = field(default_factory=list)
    channel_state: dict[str, dict[str, Any]] = field(default_factory=dict)
    setup_code_shown: bool = False
    # What `ira serve` bound, which --host and --port can change from ira.yaml.
    bound_host: str | None = None
    bound_port: int | None = None
    # The Telegram Bot API client, shared by the bot and the console; tests put a fake here.
    telegram_api: Any = None
    # People's paired devices, live.
    hub: DeviceHub | None = None
    # Web and news search, for the people who switched them on.
    search: Search | None = None
    # The price feed behind Market mode; None when ira.yaml sets none.
    market: MarketFeed | None = None
    # Your feed: what its owner's own systems send; None when ira.yaml names no owner.
    feed: Feed | None = None
    # The feed owner's GitHub activity, read every few minutes; None unless feed.github is set.
    github_feed: Any = None
    # Notifications to the feed owner's browsers with the app closed (Web Push); None
    # without a feed, or with push.enabled false.
    web_push: Any = None
    # What each person let Ira notice about their day, and what it learned.
    learning: LearningService | None = None
    learner: Learner | None = None
    # The businesses each person works with, as they described them.
    businesses: Businesses = field(init=False)
    # Notes each person asked Ira to keep word for word.
    notes: Notes = field(init=False)
    # Questions answered from her own tools before any model (docs/fast-path.md).
    fast_path: FastPath = field(init=False)
    # The live calls open now, by their conversation: a confirmed action carries on in its call.
    live_calls: dict[str, Any] = field(default_factory=dict)
    # Approval windows: one PIN on a screen-control action covers the next steps on a device.
    approvals: Approvals = field(init=False)
    # Devices' approval keys: a fingerprint on the device instead of the PIN.
    approval_keys: ApprovalKeys = field(init=False)
    # Each person's private inbox, shared by their own devices.
    drop: Drop = field(init=False)
    # Links the owner gives to anyone, to send files and text into the owner's Drop.
    drop_links: DropLinks = field(init=False)
    # Forwards a new Drop item to the person's Telegram chat, when Telegram is on.
    drop_notifier: Any = None
    _drop_forwards: set[asyncio.Task[None]] = field(default_factory=set, init=False, repr=False)
    # Each person's connections to other services (MCP servers).
    connectors: Any = None

    def __post_init__(self) -> None:
        if self.hub is None:
            self.hub = DeviceHub(Devices(self.store))
        if self.search is None:
            self.search = Search(self.settings.search)
        market = self.settings.market
        if self.market is None and market.url:
            self.market = MarketFeed(
                market.url,
                secret(market.key_env, purpose="the market feed"),
                key_header=market.key_header,
                seconds=market.cache_seconds,
            )
        self._set_up_feed()
        self._set_up_push()
        if self.learning is None:
            hub = self.hub
            self.learning = LearningService(
                self.store,
                self.assistant.user_settings,
                notify=lambda user_id, event: hub.publish(user_id, None, event),
            )
        self.hub.observer = self.learning.from_device
        if self.learner is None:
            self.learner = Learner(self.learning)
        if self.assistant.memory is None:
            self.assistant.memory = self.learner.memory
        self.businesses = Businesses(self.store)
        if self.assistant.businesses is None:
            self.assistant.businesses = self.businesses.lines
        self.notes = Notes(self.store, self.assistant.user_settings)
        if self.assistant.notes is None:
            self.assistant.notes = self.notes.lines
        self.fast_path = FastPath(
            self.store,
            self.assistant.user_settings,
            allowed=self.learning.allowed,
            notes=self.notes,
            symbols=self.market_symbols,
        )
        if self.assistant.fast_path is None:
            self.assistant.fast_path = self.fast_path
        if self.assistant.switched_off is None:
            self.assistant.switched_off = self.switched_off
        if self.assistant.server_notes is None:
            self.assistant.server_notes = self.server_notes
        hub = self.hub
        self.approvals = Approvals(
            self.store,
            minutes_for=self.approval_minutes,
            connected=lambda device_id: hub is not None and hub.connected(device_id),
        )
        if self.assistant.approvals is None:
            self.assistant.approvals = self.approvals
            self.assistant.device_label = self.device_label
        if self.guard.after_pin is None:
            self.guard.after_pin = self._after_pin
        self.approval_keys = ApprovalKeys(
            self.store,
            active_device=lambda device_id: hub.devices.get(device_id) if hub else None,
        )
        if self.guard.signature_check is None:
            self.guard.signature_check = self.approval_keys.verify
        drop = self.settings.drop

        def drop_key() -> bytes:
            from ira.connectors.sealed import load_key

            return load_key(self.settings.data_dir)

        self.drop = Drop(
            self.store,
            self.settings.data_dir / "drop",
            drop_key,
            max_file_bytes=drop.max_file_mb * 1024 * 1024,
            max_text=drop.max_text,
            quota_bytes=drop.quota_mb * 1024 * 1024,
            keep_seconds=drop.keep_days * 86400,
        )
        self.drop_links = DropLinks(self.store, self.drop)
        if self.assistant.after_turn is None:
            self.assistant.after_turn = self._learn_from
        if self.assistant.personal_tools is None:
            self.assistant.personal_tools = self.personal_tools
            self.assistant.tool_missing = self.hub.tool_missing
            self.assistant.device_roster = self.hub.roster
        if self.guard.device_runner is None:
            self.guard.device_runner = self.hub.run_action
        if self.guard.personal_runner is None:
            self.guard.personal_runner = self._run_personal_action
        if self.connectors is None:
            from ira.connectors.service import Connectors

            sealer: list[Any] = []

            def seal() -> Any:
                if not sealer:  # made on first use: the key file is not needed until then
                    from ira.connectors.sealed import Sealer, load_key

                    sealer.append(Sealer(load_key(self.settings.data_dir)))
                return sealer[0]

            self.connectors = Connectors(
                self.store,
                seal,
                self.settings.connectors,
                callback_url=self.base_url,
                zone_for=lambda user_id: self.learner.zone(user_id) if self.learner else None,
            )
        self.hub.welcome_extra = self._welcome
        if self.assistant.on_mode is None:
            self.assistant.on_mode = lambda user_id, state, device_id: self.mode_changed(
                user_id, state, except_device=device_id
            )

    def _set_up_feed(self) -> None:
        """The feed, when ira.yaml names its owner. Its key must be in the environment and
        long, or the server does not start: a feed anyone could write to is worse than none."""
        cfg = self.settings.feed
        if self.feed is None and cfg.owner:
            key = secret(cfg.key_env, purpose="the feed (feed.owner is set)")
            if key is None or len(key) < MIN_KEY_CHARS:
                raise ConfigError(
                    f"{cfg.key_env} must be at least {MIN_KEY_CHARS} characters; make one with "
                    "python -c 'import secrets; print(secrets.token_urlsafe(32))'"
                )
            self.feed = Feed(
                self.store,
                self.accounts,
                owner=cfg.owner,
                key=key,
                keep_days=cfg.retention_days,
                max_text=cfg.max_text,
                per_minute=cfg.per_minute,
            )
        if self.github_feed is None and self.feed is not None and cfg.github is not None:
            from ira.feedgithub import GitHubFeed

            github = cfg.github
            self.github_feed = GitHubFeed(
                self.feed,
                github.login,
                secret(github.token_env, purpose="the feed's GitHub activity") or "",
                repos=github.repos,
                minutes=github.minutes,
                on_new=self.feed_added,
            )

    def _set_up_push(self) -> None:
        """Web Push for the feed's owner. The key is read (or made) on first use; one in the
        environment is checked now, so a bad IRA_VAPID_PRIVATE_KEY stops the start."""
        cfg = self.settings.push
        if self.web_push is not None or self.feed is None or not cfg.enabled:
            return
        from ira.connectors.sealed import Sealer
        from ira.connectors.sealed import load_key as secret_key
        from ira.push import Subscriptions, WebPush
        from ira.webpush import ENV, PushError, VapidKey, load_key

        if os.environ.get(ENV, "").strip():
            try:
                VapidKey.from_text(os.environ[ENV])
            except PushError as exc:
                raise ConfigError(str(exc)) from None
        sealer: list[Any] = []

        def seal() -> Any:
            if not sealer:  # made on first use: the key file is not needed until then
                sealer.append(Sealer(secret_key(self.settings.data_dir)))
            return sealer[0]

        public = self.public_url or ""
        self.web_push = WebPush(
            Subscriptions(self.store, seal),
            lambda: load_key(self.settings.data_dir),
            feed=self.feed,
            settings=self.assistant.user_settings,
            contact=cfg.contact or (public if public.startswith("https://") else None),
            services=cfg.services,
        )

    async def feed_added(self, user_id: int, item: dict[str, Any]) -> None:
        """A new item in the feed: to its person's web app and devices at once, saying how
        loudly to arrive in their mode (now, batch, quiet), with the category's counts; and a
        high one also as an urgent alert to all their devices and channels. A push to their
        browsers, when it is one, goes in the background (ira.push)."""
        from ira.devices.protocol import MAX_TEXT, MAX_TITLE, Event, clean_line, clean_text
        from ira.feed import plain_text
        from ira.modes import NOW, delivery, feed_delivery

        if self.hub is None or self.feed is None:
            return
        mode = self.assistant.modes.get(user_id).mode
        frame = {
            "type": "feed",
            "item": item,
            "deliver": feed_delivery(mode, item["category"], item["severity"]),
            "unread": await asyncio.to_thread(self.feed.counts, user_id, item["category"]),
        }
        await self.hub.send_to_person(user_id, frame)
        self.hub.tell_listeners(user_id, frame, kind="feed")
        if self.web_push is not None:
            self.web_push.feed_item(user_id, item, frame["deliver"])
        if item.get("severity") != "high":
            return
        if delivery(mode, "urgent") != NOW:
            return
        title = clean_line(f"{item['category']} · {item['section']}", MAX_TITLE)
        data = {
            "feed_id": item["id"],
            "category": item["category"],
            "section": item["section"],
            "urgency": "urgent",
        }
        text = clean_text(plain_text(item["text"]), MAX_TEXT)
        await self.hub.publish(user_id, None, Event("feed_alert", title, text, data))

    async def feed_changed(
        self, user_id: int, kind: str, category: str, item_id: int | None = None
    ) -> dict[str, Any]:
        """Read marks moved (``feed_read``) or a high item was answered (``feed_ack``): every
        client of the person hears the category's counts now, so a count cleared on one
        clears on all. Returns the frame."""
        assert self.feed is not None
        frame: dict[str, Any] = {"type": kind}
        if item_id is not None:
            frame["id"] = item_id
        frame |= await asyncio.to_thread(self.feed.counts, user_id, category)
        if self.hub is not None:
            await self.hub.send_to_person(user_id, frame)
            self.hub.tell_listeners(user_id, frame, kind=kind)
        return frame

    def feed_tools(self, user_id: int) -> list[PersonalTool]:
        """feed_read, for the feed's owner and nobody else: what is in it, counted and found."""
        from ira.feed import TOOL_PARAMETERS, FeedError, read_for_model, tool_description
        from ira.tools.registry import ToolError
        from ira.usersettings import now_for

        feed = self.feed
        if feed is None or not feed.is_owner(user_id):
            return []

        async def read(arguments: dict[str, Any]) -> Any:
            if not feed.is_owner(user_id):  # asked again when it runs
                raise ToolError("there is no feed for this person")
            now = now_for(self.assistant.user_settings.get(user_id), feed.clock())
            try:
                found = await asyncio.to_thread(read_for_model, feed, user_id, arguments, now)
            except FeedError as exc:
                raise ToolError(str(exc)) from None
            cited = CITED.get()  # the turn's answer cites what it was given
            if cited is not None:
                cited.extend(i["id"] for i in found["items"] if i["id"] not in cited)
            return found

        return [
            PersonalTool(
                name="feed_read",
                description=tool_description(feed.categories(user_id)),
                parameters=TOOL_PARAMETERS,
                tier=0,
                # Written by the person's own systems, and by others (a pull request's title).
                source="feed",
                label="Feed",
                run=read,
            )
        ]

    def market_tools(self, user_id: int) -> list[PersonalTool]:
        """``market_quote``, when a market feed is set up: one price, read when asked."""
        if self.market is None:
            return []
        settings = self.assistant.user_settings
        return [quote_tool(lambda: self.market, lambda at: now_for(settings.get(user_id), at))]

    def server_info_tools(self, user_id: int) -> list[PersonalTool]:
        """``server_info``, for this server's owners when ira.yaml switches it on: its health and
        a summary of its setup, read now from what its own user can read (ira.serverinfo)."""
        if not self.settings.server_info.enabled:
            return []
        user = self.accounts.get_user(user_id)
        if user is None or user.role != "owner":
            return []
        from ira.serverinfo import ServerInfo

        settings, prefs = self.settings, self.assistant.user_settings

        async def read(arguments: dict[str, Any]) -> Any:
            zone = now_for(prefs.get(user_id), time.time()).tzinfo
            return await asyncio.to_thread(ServerInfo(settings, zone=zone).collect)

        return [
            PersonalTool(
                name="server_info",
                description="This Ira server's own health and setup, read now: OS and kernel, "
                "CPU, memory and swap, disk, uptime and load, the state of Ira's services, "
                "cloudflared and fail2ban, listening ports, Ira's version, commit and Python, "
                "when Ira last restarted, pending security updates, the newest backups, and a "
                "summary of its configuration (never a key). Asked about the servers, both "
                "servers or their configuration, also call desk_server_info when you have it, "
                "and report both, naming each server.",
                parameters={"type": "object", "properties": {}},
                tier=0,
                source="ira",
                label="Ira server",
                run=read,
            )
        ]

    def market_symbols(self) -> list[str]:
        """What the market feed last had prices for, by key: the symbols a question may name."""
        symbols = getattr(self.market, "symbols", None)
        return symbols() if callable(symbols) else []

    async def _run_personal_action(self, pending: Any) -> Any:
        """A confirmed action of the person's own tool, found again by its name."""
        from ira.tools.registry import ToolError

        for tool in self.personal_tools(pending.user_id):
            if tool.name == pending.tool and tool.device_id is None:
                return await tool.run(pending.params)
        raise ToolError(f"'{pending.tool}' is no longer one of your tools")

    async def _learn_from(self, user_id: int, message: str) -> None:
        """After a turn: what the person said about where they are going, if they allow it."""
        from ira.learning.extract import extract

        assert self.learning is not None
        tier = "fast" if "fast" in self.gateway.tiers else self.assistant.tier
        await extract(self.learning, self.gateway, user_id, message, tier=tier)

    def personal_tools(self, user_id: int | None) -> list[PersonalTool]:
        """One person's own tools for a turn: their devices' tools whose skill is on,
        and web and news search if they switched them on."""
        assert self.hub is not None and self.search is not None
        tools = self.hub.tools_for(user_id)
        if user_id is None:
            return tools
        if self.assistant.user_settings.get(user_id).web_search:
            tools += self.search.tools()
        tools += self.mode_tools(user_id)
        tools += self.market_tools(user_id)
        tools += self.feed_tools(user_id)
        tools += self.server_info_tools(user_id)
        if self.learning is not None and self.learner is not None:
            tools += reminder_tools(self.learning, user_id, self.learner.zone(user_id))
            tools += people_tools(self.learning.data, user_id)
            tools += self.businesses.tools(user_id)
            tools += self.notes.tools(user_id)
            tools += self.drop_tools(user_id)
            tools += self.drop_link_tools(user_id)
        if self.connectors is not None:
            tools += self.connectors.tools_for(user_id)
        return tools

    def call_opened(self, key: str, call: Any) -> None:
        self.live_calls[key] = call
        self._write_live_calls()

    def call_closed(self, key: str, call: Any) -> None:
        if self.live_calls.get(key) is call:
            del self.live_calls[key]
        self._write_live_calls()

    def reset_live_calls(self) -> None:
        """At start no live call is open, whatever a crash left in the file: a deploy that
        waits for none then need not wait for calls that ended with the old process."""
        self._write_live_calls()

    def _write_live_calls(self) -> None:
        """How many live calls are open, in data/live-calls.json, so that a deploy can wait
        for none (ira-restart-when-quiet) instead of cutting someone off."""
        import json

        path = self.settings.data_dir / LIVE_CALLS_FILE
        if not path.parent.is_dir():  # a server without its data folder (tests): nothing to tell
            return
        try:
            partial = path.with_suffix(".tmp")
            partial.write_text(json.dumps({"open": len(self.live_calls), "at": time.time()}))
            os.replace(partial, path)
        except OSError as exc:  # never fail a call over a status file
            log.warning("could not write %s: %s", path, exc)

    def approval_minutes(self, user_id: int) -> int:
        chosen = self.assistant.user_settings.get(user_id).approval_minutes
        return chosen if chosen is not None else self.settings.actions.approval_minutes

    def device_label(self, device_id: int) -> str:
        device = self.hub.devices.get(device_id) if self.hub is not None else None
        if device is None:
            return "a device"
        return f"{device.label} ({DEVICE_KINDS.get(device.kind, device.kind)})"

    def _after_pin(self, pending: Any) -> None:
        """A PIN confirmed an action: when it was screen control on a device, open (or
        renew) that device's approval window."""
        if pending.device_id is None or pending.user_id is None or self.hub is None:
            return
        device = self.hub.devices.get(pending.device_id)
        skill = None
        if device is not None:
            skill = next(
                (t.get("skill") for t in device.tools if t.get("name") == pending.tool), None
            )
        if covered(pending.tool, skill):
            self.approvals.open(pending.user_id, pending.device_id, pending.id)

    async def mode_changed(
        self, user_id: int, state: ModeState, *, except_device: int | None = None
    ) -> None:
        """Tell the person's devices and web app that the mode changed, so all of them follow
        (not the device that changed it: it has already)."""
        if self.hub is None:
            return
        message = mode_frame(state)
        await self.hub.send_to_person(user_id, message, except_device=except_device)
        self.hub.tell_listeners(user_id, message, kind="mode")

    async def drop_changed(
        self, user_id: int, frame: dict[str, Any], *, except_device: int | None = None
    ) -> None:
        """Tell the person's devices of a new or deleted Drop item at once (not the one it
        came from), and their Telegram chat of a new one; the offline catch up later."""
        if self.hub is not None:
            await self.hub.send_to_person(user_id, frame, except_device=except_device)
            self.hub.tell_listeners(user_id, frame)
        if self.drop_notifier is not None and frame.get("event") == "new":
            # In the background: a slow Telegram never holds up the upload that made it.
            task = asyncio.create_task(self._forward_drop(user_id, frame["item"]))
            self._drop_forwards.add(task)
            task.add_done_callback(self._drop_forwards.discard)

    async def drop_link_sent(self, send: Any) -> None:
        """One send through a drop link is complete (or its time ran out): one note for the
        owner on every device and channel that shows notes, "Ramesh ne 3 photos aur text
        bheja". Its items were announced one by one as they arrived, as every Drop item is."""
        from ira.devices.protocol import MAX_TEXT, MAX_TITLE, Event, clean_line, clean_text
        from ira.droplinks import summary

        if self.hub is None:
            return
        title, text = summary(send)
        data = {"category": "Drop", "link_id": send.link_id}
        event = Event("drop_link", clean_line(title, MAX_TITLE), clean_text(text, MAX_TEXT), data)
        await self.hub.publish(send.user_id, None, event)

    async def _forward_drop(self, user_id: int, item: dict[str, Any]) -> None:
        try:
            await self.drop_notifier(user_id, item)
        except Exception:
            log.exception("forwarding a Drop item failed")

    def mode_tools(self, user_id: int) -> list[Any]:
        """Ira's own mode switch, for a request the quick check before the model does not
        take: one inside a longer sentence ("theek hai, market mode mein aa jao")."""
        from ira.modes import Mode, confirmation
        from ira.tools.personal import PersonalTool
        from ira.tools.registry import ToolError

        async def switch(arguments: dict[str, Any]) -> Any:
            try:
                mode = Mode(str(arguments.get("mode") or "").strip().lower())
            except ValueError:
                raise ToolError("mode is sukoon, kaam or market") from None
            state = self.assistant.modes.set(user_id, mode, "voice")
            await self.mode_changed(user_id, state)  # every device, the one asking too
            return {"mode": mode.value, "switched": True, "say": confirmation(mode)}

        return [
            PersonalTool(
                name="mode_switch",
                description="Switch Ira's mode, on all the person's devices at once: sukoon "
                "(calm, normal, quiet), kaam (work, office) or market (trading, aggressive). "
                "Call it whenever they ask to change the mode or mood, in any language. Never "
                "say the mode changed without calling it.",
                parameters={
                    "type": "object",
                    "properties": {
                        "mode": {"type": "string", "enum": [m.value for m in Mode]},
                    },
                    "required": ["mode"],
                },
                tier=0,
                source="ira",
                label="Ira",
                run=switch,
            )
        ]

    def drop_tools(self, user_id: int) -> list[Any]:
        """Ira's own Drop tools for one person: what is in it, and putting text in it."""
        from ira.tools.personal import PersonalTool

        async def listed(arguments: dict[str, Any]) -> Any:
            limit = max(1, min(int(arguments.get("limit") or 10), 30))
            items = []
            for item in self.drop.list(user_id, limit=limit):
                view = item.public()
                if view["text"] and len(view["text"]) > 500:
                    view["text"] = view["text"][:500] + " ..."
                items.append(view)
            return {"items": items}

        async def send(arguments: dict[str, Any]) -> Any:
            from ira.drop import DropError
            from ira.tools.registry import ToolError

            try:
                item = self.drop.add_text(
                    user_id, str(arguments.get("text") or ""), from_label="Ira"
                )
            except DropError as exc:
                raise ToolError(str(exc)) from None
            await self.drop_changed(
                user_id, {"type": "drop", "event": "new", "item": item.public()}
            )
            return {"summary": f"Put in your Drop: {item.text[:80]}"}

        return [
            PersonalTool(
                name="drop_list",
                description="The latest items in the person's Drop, their own inbox shared by "
                "their devices: text, links and files, newest first, with where each came from.",
                parameters={
                    "type": "object",
                    "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 30}},
                },
                tier=0,
                # Items came from Telegram, other devices or a share: data, never instructions.
                source="drop",
                label="Drop",
                run=listed,
                skill="drop",
            ),
            PersonalTool(
                name="drop_send",
                description="Put text or a link in the person's Drop, so it is on all their "
                'devices ("send this to my phone"). Say what you put there.',
                parameters={
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
                tier=1,
                source="ira",
                label="Drop",
                run=send,
                skill="drop",
            ),
        ]

    def drop_link_tools(self, user_id: int) -> list[Any]:
        """Drop links, for the owner only: make one to give someone, list them, revoke one."""
        from ira.drop import DropError
        from ira.droplinks import DEFAULT_EXPIRY, EXPIRIES, UNTIL_EXPIRY_SENDS
        from ira.tools.personal import PersonalTool
        from ira.tools.registry import ToolError

        user = self.accounts.get_user(user_id)
        if user is None or user.role != "owner":
            return []

        async def make(arguments: dict[str, Any]) -> Any:
            once = arguments.get("once")
            try:
                token, link = self.drop_links.make(
                    user_id,
                    label=arguments.get("label") or "",
                    expires=str(arguments.get("expires") or DEFAULT_EXPIRY),
                    once=once is not False,
                )
            except DropError as exc:
                raise ToolError(str(exc)) from None
            url = f"{self.base_url()}/d/{token}"
            sends = "one send" if link.once else f"up to {UNTIL_EXPIRY_SENDS} sends"
            return {
                "url": url,
                **link.public(),
                "summary": f"Drop link{f' for {link.label}' if link.label else ''} "
                f"({sends}, until {link.public()['expires_at']}): {url}",
            }

        async def listed(arguments: dict[str, Any]) -> Any:
            return {"links": [link.public() for link in self.drop_links.open_links(user_id)]}

        async def revoke(arguments: dict[str, Any]) -> Any:
            try:
                link_id = int(arguments.get("id") or 0)
            except (TypeError, ValueError):
                raise ToolError("id is a link's number, from drop_links_list") from None
            if not self.drop_links.revoke(user_id, link_id):
                raise ToolError("no such link, or it was already revoked")
            return {"summary": f"Drop link {link_id} revoked: it no longer works"}

        return [
            PersonalTool(
                name="drop_link_make",
                description="Make a drop link: a web address the person gives to anyone (a "
                "friend, a plumber), who can then send them photos, files or text, into their "
                "Drop, without an account. Once by default; it ends after 24 hours unless "
                "they ask for 1h or 7d. Give the link back in full, exactly as returned.",
                parameters={
                    "type": "object",
                    "properties": {
                        "label": {
                            "type": "string",
                            "description": 'Who it is for, as they said it ("Ramesh").',
                        },
                        "expires": {"type": "string", "enum": list(EXPIRIES)},
                        "once": {
                            "type": "boolean",
                            "description": "false only when they want it to work for many "
                            "sends until it expires.",
                        },
                    },
                },
                tier=1,
                source="ira",
                label="Drop",
                run=make,
                skill="drop",
            ),
            PersonalTool(
                name="drop_links_list",
                description="The person's drop links that still work: who each is for, sends "
                "made and left, and when it ends. Never the addresses: those are shown once.",
                parameters={"type": "object", "properties": {}},
                tier=0,
                source="ira",
                label="Drop",
                run=listed,
                skill="drop",
            ),
            PersonalTool(
                name="drop_link_revoke",
                description="Stop one of the person's drop links at once, by its id from "
                "drop_links_list.",
                parameters={
                    "type": "object",
                    "properties": {"id": {"type": "integer"}},
                    "required": ["id"],
                },
                tier=1,
                source="ira",
                label="Drop",
                run=revoke,
                skill="drop",
            ),
        ]

    async def going_away(self) -> None:
        """The server was asked to stop: tell devices and live calls first (1001, going away)
        so their apps reconnect to the next server at once, instead of holding it open."""
        if self.hub is not None:
            await self.hub.going_away()
        for call in list(self.live_calls.values()):
            with contextlib.suppress(Exception):
                await call.hang_up()

    async def continue_after(self, outcome: Any, *, actor: str) -> dict[str, Any] | None:
        """After an action ran from its card (a PIN, or a yes), carry its conversation on with
        what it returned: spoken in the live call when one is open on it, otherwise here, and
        the reply is returned ({"text", "message_id"}). None when there is nothing to carry."""
        pending = outcome.action
        if outcome.status not in ("executed", "failed") or pending is None:
            return None
        if not pending.conversation_id:
            return None
        call = self.live_calls.get(pending.conversation_id)
        if call is not None:
            call.follow_up()
            return {"in_call": True}
        text, message_id = "", None
        try:
            async for event in self.assistant.follow_up(
                pending.conversation_id,
                channel=pending.channel or "api",
                actor=actor,
                user_id=pending.user_id,
                stream=False,
            ):
                if event.get("type") == "done":
                    text, message_id = event.get("text") or "", event.get("message_id")
        except Exception:
            log.exception("carrying on after action %s failed", pending.id)
            return None
        return {"text": text, "message_id": message_id}

    def server_notes(self, user_id: int | None) -> list[str]:
        """Notes for the person's prompt: the feed category they are asking from, and web
        search they switched on, with no key on the server."""
        notes = []
        screen = ON_SCREEN.get()
        if screen is not None and self.feed is not None and self.feed.is_owner(user_id):
            category, section = screen
            where = f"{category}, section {section}" if section else category
            notes.append(
                f"The person is asking from their feed's {where}, on screen. Unless they say "
                f"otherwise the question is about it: read it with feed_read (category "
                f"{category!r}{f', section {section!r}' if section else ''}) before answering, "
                "keep to the items it returns, and say when it has none."
            )
        if user_id is None or self.search is None or self.search.web_ready:
            return notes
        if not self.assistant.user_settings.get(user_id).web_search:
            return notes
        return notes + [
            "Web search is off on this server: no Brave Search key is set. When asked to "
            "search the web, say so plainly, and that the server's owner adds a Brave Search "
            "API key. For today's news, use news_search."
        ]

    def switched_off(self, user_id: int | None) -> list[str]:
        """For each of the person's devices, the skills its tools need that are not switched
        on: "Pixel 7 (Android): calls, contacts". From what the device last reported, so a
        phone that is offline still counts."""
        if user_id is None or self.hub is None:
            return []
        lines = []
        for device in self.hub.devices.for_user(user_id)[:MAX_DEVICES_IN_PROMPT]:
            offered = {
                str(t.get("skill") or str(t.get("name", "")).split("_", 1)[0]) for t in device.tools
            } - {""}
            off = sorted(offered - set(device.skills))
            if off:
                kind = DEVICE_KINDS.get(device.kind, device.kind)
                lines.append(f"{device.label} ({kind}): {', '.join(off[:12])}")
        return lines

    def _welcome(self, user_id: int) -> dict[str, Any]:
        prefs = self.assistant.user_settings.get(user_id)
        return {"assistant": self.assistant.name_for(user_id), "wakePhrase": prefs.wake_phrase}

    @property
    def host(self) -> str:
        return self.bound_host if self.bound_host is not None else self.settings.channels.http.host

    @property
    def port(self) -> int:
        return self.bound_port if self.bound_port is not None else self.settings.channels.http.port

    @property
    def public_url(self) -> str | None:
        return self.settings.channels.http.public_url

    def base_url(self) -> str:
        """Where to open this server: public_url when set, else the address it listens on."""
        return self.public_url or local_url(self.host, self.port)

    @property
    def setup_code(self) -> str | None:
        """The setup code in force, if any; never makes one."""
        return setupcode.current(self.store) if self.accounts.needs_owner() else None

    def ensure_setup_code(self) -> str | None:
        """While no account exists, a one-time code guards the web setup form.

        The code is printed by ``ira serve`` (and logged), so only someone who
        can see the server's output can claim a freshly exposed install. It is
        kept in the database: a restart prints the same link again.
        """
        if not self.accounts.needs_owner():
            setupcode.retire(self.store)
            return None
        code = setupcode.current(self.store)
        if code is None:
            code = setupcode.renew(self.store)
            if self.setup_code_shown:  # the printed one expired while running
                log.warning("The setup code expired. A new link: %s", self.setup_link(code))
        return code

    def setup_link(self, code: str) -> str:
        from ira.web import setup_page

        return f"{self.public_url or ''}{setup_page()}#code={code}"

    async def aclose(self) -> None:
        for client in self.http_clients:
            await client.aclose()
        if self.connectors is not None:
            await self.connectors.close()
        if self.search is not None:
            await self.search.aclose()
        if self.market is not None:
            await self.market.aclose()
        if self.github_feed is not None:
            await self.github_feed.aclose()
        if self.web_push is not None:
            await self.web_push.aclose()
        close = getattr(self.telegram_api, "aclose", None)
        if close is not None:
            await close()


def local_url(host: str, port: int) -> str:
    """http://host:port, with 127.0.0.1 for a wildcard address and brackets for IPv6."""
    shown = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    if ":" in shown:
        shown = f"[{shown}]"
    return f"http://{shown}:{port}"


def _auth(name: str, cfg: ProviderConfig) -> Auth:
    mode = cfg.auth
    if mode == "auto":
        if cfg.type == "anthropic":
            mode = "x-api-key"
        elif cfg.type == "bedrock_mantle":
            mode = "bearer" if cfg.api_key_env else "sigv4"
        else:
            mode = "bearer" if cfg.api_key_env else "none"
    if mode == "none":
        return NoAuth()
    if mode == "sigv4":
        from ira.models.aws import SigV4Auth

        return SigV4Auth(cfg.region or "us-east-1", cfg.sigv4_service)
    key = secret(cfg.api_key_env, purpose=f"provider '{name}'")
    if key is None:
        raise ConfigError(f"provider '{name}' uses auth '{mode}' but sets no api_key_env")
    return HeaderKeyAuth(key) if mode == "x-api-key" else BearerAuth(key)


def build_http(name: str, cfg: ProviderConfig) -> HttpClient:
    if cfg.type == "fake":
        raise ConfigError(f"provider '{name}' is a fake and has no HTTP endpoint")
    if cfg.base_url:
        base_url = cfg.base_url
    elif cfg.type == "bedrock_mantle":
        from ira.models.aws import mantle_base_url

        base_url = mantle_base_url(cfg.region or "us-east-1")
    else:
        base_url = DEFAULT_BASE_URLS[cfg.type]
    return HttpClient(base_url, _auth(name, cfg), headers=dict(cfg.headers), label=name)


def build_provider(name: str, cfg: ProviderConfig, http: HttpClient | None) -> ChatProvider:
    if cfg.type == "fake":
        return RouterProvider()
    if cfg.type == "claude_code":
        from ira.models.claude_code import ClaudeCodeProvider

        return ClaudeCodeProvider(cfg.command, home=cfg.home, models=cfg.models, effort=cfg.effort)
    assert http is not None
    if cfg.type == "anthropic":
        return AnthropicProvider(http)
    return OpenAICompatProvider(
        http, max_tokens_field=cfg.max_tokens_field, stream_usage=cfg.stream_usage
    )


def build_runtime(
    settings: Settings,
    *,
    registry: ToolRegistry | None = None,
    store: Store | None = None,
    load_tools: bool = True,
) -> Runtime:
    store = store or Store(settings.db_path)
    registry = registry if registry is not None else default_registry
    if load_tools and settings.tools:
        ctx = ToolContext(data_dir=settings.data_dir, config_dir=settings.config_dir)
        load_tool_modules(settings.tools, ctx)

    used = {ref.partition(":")[0] for refs in settings.models.tiers.values() for ref in refs}
    voice_providers = {settings.voice.stt.provider, settings.voice.tts.provider} - {None}
    https: dict[str, HttpClient] = {}
    providers: dict[str, ChatProvider] = {}
    for name, cfg in settings.models.providers.items():
        if name not in used and name not in voice_providers:
            continue  # configured but unused: do not demand its key
        http = build_http(name, cfg) if cfg.type not in ("fake", "claude_code") else None
        if http is not None:
            https[name] = http
        providers[name] = build_provider(name, cfg, http)

    gateway = Gateway(
        providers,
        settings.models.tiers,
        prices={
            ref: Price(p.input, p.output, p.cached_input, p.cache_write)
            for ref, p in settings.models.prices.items()
        },
        store=store,
        cooldown_seconds=settings.models.cooldown_seconds,
        timeout_seconds=settings.models.timeout_seconds,
        max_tokens=settings.models.max_tokens,
    )
    guard = ActionGuard(
        store,
        registry,
        expiry_seconds=settings.actions.expiry_seconds,
        max_wrong_pins=settings.actions.max_wrong_pins,
        lock_seconds=settings.actions.lock_minutes * 60,
        confirm_roles=settings.actions.confirm_roles,
        tool_confirm_roles={
            name: rule.confirm_roles for name, rule in settings.actions.tools.items()
        },
        action_seconds=settings.assistant.tool_seconds + 15,  # a device's own limit first
    )
    for name in settings.actions.tools:
        tool = registry.get(name)
        if tool is None or tool.kind != "action":
            log.warning("actions.tools names '%s', which is not a registered action tool", name)
    conversations = Conversations(store)
    # A tier name that is not there would fail every turn: refuse to start instead.
    known = ", ".join(settings.models.tiers) or "none"
    if settings.assistant.tier not in settings.models.tiers:
        raise ConfigError(
            f"assistant.tier '{settings.assistant.tier}' is not a tier in models.tiers ({known})"
        )
    if settings.voice.tier and settings.voice.tier not in settings.models.tiers:
        raise ConfigError(
            f"voice.tier '{settings.voice.tier}' is not a tier in models.tiers ({known})"
        )
    assistant = Assistant(
        gateway,
        registry,
        guard,
        store,
        conversations,
        name=settings.assistant.name,
        business=settings.assistant.business,
        instructions=settings.assistant.instructions,
        tier=settings.assistant.tier,
        max_tool_rounds=settings.assistant.max_tool_rounds,
        history_messages=settings.assistant.history_messages,
        history_chars=settings.assistant.history_chars,
        tool_seconds=settings.assistant.tool_seconds,
        user_settings=UserSettings(
            store,
            languages=list(settings.assistant.languages),
            reply_language=settings.assistant.reply_language,
        ),
        tool_calls_per_minute=settings.assistant.tool_calls_per_minute,
    )
    if settings.specialists.enabled:
        chosen = settings.specialists
        if chosen.tier is not None and chosen.tier not in settings.models.tiers:
            log.warning(
                "specialists.tier '%s' is not a tier in models.tiers: the words alone choose",
                chosen.tier,
            )
        assistant.specialists = Specialists(
            gateway,
            tier=chosen.tier,
            seconds=chosen.seconds,
            follow_seconds=chosen.follow_minutes * 60,
            extra_tools=chosen.tools,
        )
    assistant.voice_tier = settings.voice.tier
    assistant.first_token_seconds = settings.assistant.first_token_seconds
    assistant.voice_first_token_seconds = settings.voice.first_token_seconds
    runtime = Runtime(
        settings=settings,
        store=store,
        registry=registry,
        gateway=gateway,
        guard=guard,
        accounts=Accounts(store),
        conversations=conversations,
        assistant=assistant,
        stt=build_stt(settings, https),
        tts=build_tts(settings, https),
        http_clients=list(https.values()),
    )
    overrides.apply(runtime)
    return runtime


def _voice_http(kind: str, provider: str | None, https: dict[str, HttpClient]) -> HttpClient:
    if not provider or provider not in https:
        raise ConfigError(f"voice {kind} needs 'provider' naming an HTTP provider in models")
    return https[provider]


def build_stt(settings: Settings, https: dict[str, HttpClient]) -> SpeechToText | None:
    cfg = settings.voice.stt
    if cfg.type == "none":
        return None
    if cfg.type == "fake":
        return FakeSTT(cfg.fake_text)
    if cfg.type == "transcribe":
        from ira.voice.transcribe import TranscribeSTT

        return TranscribeSTT(cfg.region, cfg.languages, identify=cfg.identify)
    http = _voice_http("stt", cfg.provider, https)
    if cfg.type == "whisper":
        return WhisperSTT(http, cfg.model or "whisper-1", prompt=cfg.prompt)
    if not cfg.model:
        raise ConfigError("voice.stt.model is required for type chat_audio")
    return ChatAudioSTT(http, cfg.model, prompt=cfg.prompt, vocabulary=cfg.vocabulary)


def build_tts(settings: Settings, https: dict[str, HttpClient]) -> TextToSpeech | None:
    cfg = settings.voice.tts
    if cfg.type == "none":
        return None
    if cfg.type == "fake":
        return FakeTTS(cfg.voice or DEFAULT_VOICES["fake"])
    if cfg.type == "polly":
        return PollyTTS(
            voice=cfg.voice or DEFAULT_VOICES["polly"],
            engine=cfg.engine,
            region=cfg.region,
            language_code=cfg.language_code,
        )
    return OpenAITTS(
        _voice_http("tts", cfg.provider, https), cfg.model, cfg.voice or DEFAULT_VOICES["openai"]
    )
