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


def _time(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _head(repo: str, where: str, what: str) -> str:
    """An item's first line, which becomes its title: repository · branch or #number · what
    happened. ``where`` and ``what`` come escaped (they may hold a link)."""
    return " · ".join(part for part in (f"<b>{_e(repo)}</b>", where, what) if part)


def event_item(event: dict[str, Any], login: str) -> dict[str, Any] | None:
    """One GitHub event as a feed item ({section, text, severity, key}), or None for one
    that says nothing worth keeping (a label added, a commit pushed to a pull request)."""
    kind = event.get("type")
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    repo = (event.get("repo") or {}).get("name") or "a repository"
    actor = (event.get("actor") or {}).get("login") or "someone"
    by = "" if actor.lower() == login.lower() else f" by {_e(actor)}"
    section, lines = "Other", []
    if kind == "PushEvent":
        section = "Pushes"
        branch = str(payload.get("ref") or "").removeprefix("refs/heads/")
        commits = [c for c in payload.get("commits") or [] if isinstance(c, dict)]
        count = payload.get("size") if isinstance(payload.get("size"), int) else len(commits)
        many = f" {count} commit{'s' if count != 1 else ''}" if count else ""
        lines.append(_head(repo, f"<code>{_e(branch)}</code>", f"pushed{many}{by}"))
        for commit in commits[-3:]:
            sha = str(commit.get("sha") or "")[:7]
            lines.append(f"<code>{_e(sha)}</code> {_e(_first_line(commit.get('message')))}")
        before, head = str(payload.get("before") or ""), str(payload.get("head") or "")
        if before and head and repo != "a repository":
            url = f"https://github.com/{repo}/compare/{before[:12]}...{head[:12]}"
            lines.append(_link(url, "See the changes"))
    elif kind == "PullRequestEvent":
        action = payload.get("action")
        if action not in PR_ACTIONS:
            return None
        pr = payload.get("pull_request") or {}
        verb = "merged" if action == "closed" and pr.get("merged") else action.replace("_", " ")
        if action == "ready_for_review":
            verb = "ready for review"
        section = "Pull requests"
        lines.append(_head(repo, f"#{_e(pr.get('number'))}", f"pull request {verb}{by}"))
        lines.append(_link(pr.get("html_url"), _e(_first_line(pr.get("title")))))
    elif kind in ("PullRequestReviewEvent", "PullRequestReviewCommentEvent"):
        pr = payload.get("pull_request") or {}
        if kind == "PullRequestReviewEvent":
            review = payload.get("review") or {}
            state = REVIEW_WORDS.get(str(review.get("state") or "").lower(), "reviewed")
            what, url, body = f"review{by}: {state}", review.get("html_url"), review.get("body")
        else:
            comment = payload.get("comment") or {}
            what, url, body = f"review comment{by}", comment.get("html_url"), comment.get("body")
        section = "Pull requests"
        lines.append(_head(repo, f"#{_e(pr.get('number'))}", what))
        lines.append(_link(url, _e(_first_line(pr.get("title")))))
        if body:
            lines.append(_e(_words(body)))
    elif kind == "IssuesEvent":
        action = payload.get("action")
        if action not in ISSUE_ACTIONS:
            return None
        issue = payload.get("issue") or {}
        section = "Issues"
        lines.append(_head(repo, f"#{_e(issue.get('number'))}", f"issue {action}{by}"))
        lines.append(_link(issue.get("html_url"), _e(_first_line(issue.get("title")))))
    elif kind == "IssueCommentEvent":
        if payload.get("action") != "created":
            return None
        issue = payload.get("issue") or {}
        comment = payload.get("comment") or {}
        # GitHub gives an issue that is a pull request a pull_request key.
        section = "Pull requests" if issue.get("pull_request") is not None else "Issues"
        lines.append(_head(repo, f"#{_e(issue.get('number'))}", f"comment{by}"))
        lines.append(_link(comment.get("html_url"), _e(_first_line(issue.get("title")))))
        if comment.get("body"):
            lines.append(_e(_words(comment.get("body"))))
    elif kind == "ReleaseEvent":
        if payload.get("action") not in ("published", "released"):
            return None
        release = payload.get("release") or {}
        tag = _e(release.get("tag_name") or "")
        section = "Releases"
        lines.append(_head(repo, f"<code>{tag}</code>" if tag else "", f"release published{by}"))
        name = _first_line(release.get("name") or release.get("tag_name"))
        lines.append(_link(release.get("html_url"), _e(name)))
    elif kind in ("CreateEvent", "DeleteEvent"):
        ref_type = str(payload.get("ref_type") or "")
        if ref_type not in ("branch", "tag"):
            return None
        verb = "created" if kind == "CreateEvent" else "deleted"
        section = "Releases" if ref_type == "tag" else "Pushes"
        lines.append(
            _head(repo, f"<code>{_e(payload.get('ref'))}</code>", f"{ref_type} {verb}{by}")
        )
    elif kind == "ForkEvent":
        lines.append(_head(repo, "", f"forked{by}"))
    elif kind == "WatchEvent":
        lines.append(_head(repo, "", f"starred{by}"))
    elif kind == "PublicEvent":
        lines.append(_head(repo, "", f"made public{by}"))
    elif kind == "MemberEvent":
        member = _e((payload.get("member") or {}).get("login"))
        action = _e(payload.get("action") or "changed")
        lines.append(_head(repo, "", f"collaborator {member} {action}{by}"))
    else:
        return None
    if not event.get("id"):
        return None
    text = "\n".join(line for line in lines if line)
    return {
        "section": section,
        "text": text,
        "severity": "info",
        "key": f"github-event-{event['id']}",
    }


def run_item(repo: str, run: dict[str, Any]) -> dict[str, Any] | None:
    """A finished Actions run as a feed item; None while it runs, or when it was skipped. A
    failure on the default branch is high (it breaks through every mode), elsewhere warn."""
    conclusion = run.get("conclusion")
    if run.get("status") != "completed" or conclusion not in RUN_WORDS or not run.get("id"):
        return None
    name = _e(_first_line(run.get("name") or "A workflow"))
    number = run.get("run_number")
    shown = f"{name} #{_e(number)}" if number else name
    branch = str(run.get("head_branch") or "")
    where = f"<code>{_e(branch)}</code>" if branch else ""
    lines = [_head(repo, where, f"{shown} {RUN_WORDS[conclusion]}")]
    title = _first_line(run.get("display_title"))
    if title and title != (run.get("name") or ""):
        lines.append(_e(title))
    if run.get("html_url"):
        lines.append(_link(run.get("html_url"), "Open the run"))
    default = (run.get("repository") or {}).get("default_branch") or ""
    on_default = branch == default if default else branch in ("main", "master")
    severity = "info"
    if conclusion in RUN_FAILED:
        severity = "high" if on_default else "warn"
    return {
        "section": "CI",
        "text": "\n".join(lines),
        "severity": severity,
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
