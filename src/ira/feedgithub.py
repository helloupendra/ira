"""The feed owner's GitHub activity, read every few minutes into the feed's GitHub category.

GitHub's REST API, with a token from .env (``feed.github.token_env``): what the owner did
anywhere (pushes, pull requests, reviews and comments, issues, releases, branches and tags),
what others did in the owner's repositories, and those repositories' Actions runs (CI, passed
or failed). It only reads: nothing is written to GitHub and no webhook is made. Each item's id
comes from GitHub's own (an event's; a run's with its attempt), so the same event seen twice,
or again after a restart, is kept once. ETags make an unchanged answer free against GitHub's
rate limit. What others wrote (a title, a comment) is escaped here, and is data to the model
like everything in the feed.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import html
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from ira.feed import DAY, Feed, FeedError

log = logging.getLogger("ira.feed.github")

API = "https://api.github.com"
CATEGORY = "GitHub"
EVENTS = 100  # of the owner's own, a page
REPO_EVENTS = 50
RUNS = 20  # a repository's latest Actions runs
MAX_REPOS = 10
MAX_BYTES = 5 * 1024 * 1024
WORDS = 300  # of a comment or a review

OnNew = Callable[[int, dict[str, Any]], Awaitable[None]]

RUN_WORDS = {
    "success": "passed",
    "failure": "failed",
    "timed_out": "timed out",
    "cancelled": "was cancelled",
    "action_required": "is waiting for approval",
    "startup_failure": "failed to start",
}
RUN_FAILED = ("failure", "timed_out", "startup_failure")
PR_ACTIONS = ("opened", "closed", "reopened", "ready_for_review")
ISSUE_ACTIONS = ("opened", "closed", "reopened")
REVIEW_WORDS = {
    "approved": "approved",
    "changes_requested": "asked for changes",
    "commented": "commented",
    "dismissed": "was dismissed",
}


def _e(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _link(url: Any, words: str) -> str:
    """A link to GitHub's own page; any other address is left out."""
    if isinstance(url, str) and url.startswith("https://github.com/"):
        return f'<a href="{_e(url)}">{words}</a>'
    return words


def _first_line(text: Any, limit: int = 120) -> str:
    line = str(text or "").strip().split("\n", 1)[0].strip()
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _words(text: Any, limit: int = WORDS) -> str:
    words = " ".join(str(text or "").split())
    return words if len(words) <= limit else words[: limit - 1] + "…"


def _numbered(thing: dict[str, Any]) -> str:
    """A pull request or an issue: "#12 Fix the build", escaped."""
    return f"#{_e(thing.get('number'))} {_e(_first_line(thing.get('title')))}"


def _time(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def event_item(event: dict[str, Any], login: str) -> dict[str, Any] | None:
    """One GitHub event as a feed item ({section, text, severity, key}), or None for one
    that says nothing worth keeping (a label added, a commit pushed to a pull request)."""
    kind = event.get("type")
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    repo = (event.get("repo") or {}).get("name") or "a repository"
    actor = (event.get("actor") or {}).get("login") or "someone"
    who = "" if actor.lower() == login.lower() else f"{_e(actor)} "
    where = f"<b>{_e(repo)}</b>"
    section, text = "Other", ""
    if kind == "PushEvent":
        section = "Pushes"
        branch = str(payload.get("ref") or "").removeprefix("refs/heads/")
        commits = [c for c in payload.get("commits") or [] if isinstance(c, dict)]
        count = payload.get("size") if isinstance(payload.get("size"), int) else len(commits)
        many = f"{count} commit{'s' if count != 1 else ''} " if count else ""
        text = f"{where}: {who}pushed {many}to <code>{_e(branch)}</code>"
        for commit in commits[-3:]:
            sha = str(commit.get("sha") or "")[:7]
            text += f"\n<code>{_e(sha)}</code> {_e(_first_line(commit.get('message')))}"
        before, head = str(payload.get("before") or ""), str(payload.get("head") or "")
        if before and head and repo != "a repository":
            url = f"https://github.com/{repo}/compare/{before[:12]}...{head[:12]}"
            text += f"\n{_link(url, 'See the changes')}"
    elif kind == "PullRequestEvent":
        action = payload.get("action")
        if action not in PR_ACTIONS:
            return None
        pr = payload.get("pull_request") or {}
        verb = "merged" if action == "closed" and pr.get("merged") else action.replace("_", " ")
        if action == "ready_for_review":
            verb = "marked ready for review"
        title = _link(pr.get("html_url"), _numbered(pr))
        section, text = "Pull requests", f"{where}: {who}{verb} pull request {title}"
    elif kind in ("PullRequestReviewEvent", "PullRequestReviewCommentEvent"):
        pr = payload.get("pull_request") or {}
        target = _numbered(pr)
        if kind == "PullRequestReviewEvent":
            review = payload.get("review") or {}
            state = REVIEW_WORDS.get(str(review.get("state") or "").lower(), "reviewed")
            text = f"{where}: {who}reviewed {_link(review.get('html_url'), target)}: {state}"
            body = review.get("body")
        else:
            comment = payload.get("comment") or {}
            text = f"{where}: {who}commented on {_link(comment.get('html_url'), target)}"
            body = comment.get("body")
        if body:
            text += f"\n{_e(_words(body))}"
        section = "Pull requests"
    elif kind == "IssuesEvent":
        action = payload.get("action")
        if action not in ISSUE_ACTIONS:
            return None
        issue = payload.get("issue") or {}
        title = _link(issue.get("html_url"), _numbered(issue))
        section, text = "Issues", f"{where}: {who}{action} issue {title}"
    elif kind == "IssueCommentEvent":
        if payload.get("action") != "created":
            return None
        issue = payload.get("issue") or {}
        comment = payload.get("comment") or {}
        # GitHub gives an issue that is a pull request a pull_request key.
        section = "Pull requests" if issue.get("pull_request") is not None else "Issues"
        text = f"{where}: {who}commented on {_link(comment.get('html_url'), _numbered(issue))}"
        if comment.get("body"):
            text += f"\n{_e(_words(comment.get('body')))}"
    elif kind == "ReleaseEvent":
        if payload.get("action") not in ("published", "released"):
            return None
        release = payload.get("release") or {}
        name = _link(
            release.get("html_url"), _e(_first_line(release.get("name") or release.get("tag_name")))
        )
        section, text = "Releases", f"{where}: {who}published {name}"
    elif kind in ("CreateEvent", "DeleteEvent"):
        ref_type = str(payload.get("ref_type") or "")
        if ref_type not in ("branch", "tag"):
            return None
        verb = "created" if kind == "CreateEvent" else "deleted"
        section = "Releases" if ref_type == "tag" else "Pushes"
        text = f"{where}: {who}{verb} {ref_type} <code>{_e(payload.get('ref'))}</code>"
    elif kind == "ForkEvent":
        text = f"{where}: {who}forked it"
    elif kind == "WatchEvent":
        text = f"{where}: {who}starred it"
    elif kind == "PublicEvent":
        text = f"{where}: {who}made it public"
    elif kind == "MemberEvent":
        member = _e((payload.get("member") or {}).get("login"))
        text = f"{where}: {who}{_e(payload.get('action') or 'changed')} {member} as a collaborator"
    else:
        return None
    if not event.get("id"):
        return None
    key = f"github-event-{event['id']}"
    return {"section": section, "text": text, "severity": "info", "key": key}


def run_item(repo: str, run: dict[str, Any]) -> dict[str, Any] | None:
    """A finished Actions run as a feed item; None while it runs, or when it was skipped."""
    conclusion = run.get("conclusion")
    if run.get("status") != "completed" or conclusion not in RUN_WORDS or not run.get("id"):
        return None
    name = _e(_first_line(run.get("name") or "A workflow"))
    number = run.get("run_number")
    shown = f"{name} #{_e(number)}" if number else name
    text = f"<b>{_e(repo)}</b>: {_link(run.get('html_url'), shown)} {RUN_WORDS[conclusion]}"
    if run.get("head_branch"):
        text += f" on <code>{_e(run['head_branch'])}</code>"
    title = _first_line(run.get("display_title"))
    if title and title != (run.get("name") or ""):
        text += f"\n{_e(title)}"
    return {
        "section": "CI",
        "text": text,
        "severity": "warn" if conclusion in RUN_FAILED else "info",
        "key": f"github-run-{run['id']}-{run.get('run_attempt') or 1}",
    }


class GitHubFeed:
    def __init__(
        self,
        feed: Feed,
        login: str,
        token: str,
        *,
        repos: list[str] | tuple[str, ...] = (),
        minutes: float = 5,
        on_new: OnNew | None = None,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        from ira.search import USER_AGENT

        self.feed = feed
        self.login = login
        self.token = token
        self.repos = list(repos)[:MAX_REPOS]
        self.seconds = minutes * 60
        self.on_new = on_new
        self.user_agent = USER_AGENT
        self.client = client or httpx.AsyncClient(
            base_url=API, timeout=15.0, follow_redirects=False
        )
        self._owns_client = client is None
        self.clock = clock
        self.sleep = sleep
        self._etags: dict[str, str] = {}
        self._bodies: dict[str, Any] = {}
        self._until = 0.0  # rate limited until then
        self.state = "not read yet"  # or "ok", or why the last read failed (never the token)

    async def run(self) -> None:
        while True:
            try:
                await self.poll()
            except Exception:
                log.exception("reading GitHub activity failed")
            await self.sleep(max(self.seconds, self._until - self.clock()))

    async def poll(self) -> int:
        """One round. Returns how many new items were kept."""
        owner = self.feed.owner_id()
        if owner is None or not self.token or self.clock() < self._until:
            return 0
        events, fresh = await self._get(f"/users/{self.login}/events", EVENTS)
        if events is None:
            return 0
        kept = await self._events(owner, events) if fresh else 0
        for repo in self._repos(events):
            if self.clock() < self._until:
                break  # rate limited half way: the rest waits for the next round
            found, fresh = await self._get(f"/repos/{repo}/events", REPO_EVENTS)
            if found is not None and fresh:
                kept += await self._events(owner, found)
            runs, fresh = await self._get(f"/repos/{repo}/actions/runs", RUNS)
            if isinstance(runs, dict) and fresh:
                kept += await self._runs(owner, repo, runs.get("workflow_runs") or [])
        self.state = "ok"
        return kept

    def _repos(self, events: Any) -> list[str]:
        """The repositories ira.yaml names, then the owner's own in their latest activity."""
        repos = list(self.repos)
        for event in events if isinstance(events, list) else []:
            name = str((event.get("repo") or {}).get("name") or "")
            mine = name.split("/", 1)[0].lower() == self.login.lower()
            if mine and name not in repos and len(repos) < MAX_REPOS:
                repos.append(name)
        return repos

    async def _events(self, owner: int, events: Any) -> int:
        kept = 0
        for event in events if isinstance(events, list) else []:
            if isinstance(event, dict):
                item = event_item(event, self.login)
                kept += await self._keep(owner, item, _time(event.get("created_at")))
        return kept

    async def _runs(self, owner: int, repo: str, runs: list[Any]) -> int:
        kept = 0
        for run in runs:
            if isinstance(run, dict):
                at = _time(run.get("updated_at") or run.get("created_at"))
                kept += await self._keep(owner, run_item(repo, run), at)
        return kept

    async def _keep(self, owner: int, item: dict[str, Any] | None, at: float | None) -> int:
        # Older than the feed keeps: it would only be deleted at the next clean, and read again.
        if item is None or at is None or at < self.clock() - self.feed.keep_days * DAY:
            return 0
        try:
            kept, new = self.feed.add(owner, category=CATEGORY, at=at, **item)
        except FeedError as exc:
            log.warning("a GitHub item was refused: %s", exc)
            return 0
        if new and self.on_new is not None:
            await self.on_new(owner, kept)
        return int(new)

    async def _get(self, path: str, per_page: int) -> tuple[Any, bool]:
        """GitHub's answer and whether it changed since the last one; (None, False) when
        there is none to read. The token goes in a header and never into a log."""
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": self.user_agent,
        }
        if path in self._etags:
            headers["If-None-Match"] = self._etags[path]
        try:
            response = await self.client.get(path, params={"per_page": per_page}, headers=headers)
        except httpx.HTTPError as exc:
            self._failed(f"GitHub did not answer ({type(exc).__name__})")
            return None, False
        if response.status_code == 304:
            return self._bodies.get(path), False
        limited = response.headers.get("x-ratelimit-remaining") == "0"
        if response.status_code == 429 or (response.status_code == 403 and limited):
            wait = response.headers.get("retry-after")
            reset = response.headers.get("x-ratelimit-reset")
            if wait and wait.isdigit():
                self._until = self.clock() + int(wait)
            elif reset and reset.isdigit():
                self._until = float(reset)
            else:
                self._until = self.clock() + 60
            self._failed("GitHub's rate limit was reached; reading again after it resets")
            return None, False
        if response.status_code == 401:
            self._failed("GitHub refused the token (401): check feed.github.token_env")
            return None, False
        if response.status_code != 200:
            self._failed(f"GitHub answered {response.status_code} for {path}")
            return None, False
        if len(response.content) > MAX_BYTES:
            self._failed(f"GitHub sent more than 5 MB for {path}")
            return None, False
        try:
            body = response.json()
        except ValueError:
            self._failed(f"GitHub did not send JSON for {path}")
            return None, False
        etag = response.headers.get("etag")
        if etag:
            self._etags[path], self._bodies[path] = etag, body
        return body, True

    def _failed(self, why: str) -> None:
        if why != self.state:  # once for each new reason, not every few minutes
            log.warning("GitHub activity: %s", why)
        self.state = why

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()
