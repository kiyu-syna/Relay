"""Read Douyin search pages through a Relay browser profile.

Read-only: it opens search pages and listens to the JSON each page requests itself (the page
signs those requests). It never likes, follows, comments or publishes.
"""

from __future__ import annotations

import random
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Sequence
from urllib.parse import quote

from application.discovery.ranking import Candidate, block_reason, decode_payloads, iter_awemes, to_candidate


SEARCH_PATHS = ("/aweme/v1/web/search/item/", "/aweme/v1/web/general/search/")


# Pages scrolled for one keyword at most, and how many scrolls in a row may bring nothing.
MAX_SCROLLS = 40
MAX_IDLE_SCROLLS = 4


def search_url(keyword: str, *, tab: str = "general", sort_type: int = 0, publish_time: int = 0) -> str:
    """The address of a Douyin search.

    tab: "general" is what the search box opens, "video" lists videos only.
    sort_type: 0 relevance, 1 most liked, 2 newest. publish_time: days, 0 for any.
    """
    # The address Douyin's own search box leads to, with any filters added after it.
    url = f"https://www.douyin.com/root/search/{quote(keyword)}?type={tab}"
    if sort_type or publish_time:
        url += f"&sort_type={sort_type}&publish_time={publish_time}"
    return url


def is_logged_in(context) -> bool:
    return any(
        cookie["name"] == "sessionid" and cookie.get("value")
        for cookie in context.cookies("https://www.douyin.com")
    )


@dataclass
class PageResult:
    candidates: list[Candidate] = field(default_factory=list)
    # Why Douyin refused to answer, empty when it did not.
    blocked: str = ""
    # Whether any search response arrived.
    answered: bool = False
    # Douyin said there are no further pages.
    exhausted: bool = False
    # The choice in Douyin's filter panel that could not be clicked, empty when all were.
    unapplied: str = ""


class DouyinPage:
    """One browser tab used for a series of searches."""

    def __init__(self, page, context, cancel: threading.Event) -> None:
        self.page = page
        self.context = context
        self.cancel = cancel

    def logged_in(self) -> bool:
        return is_logged_in(self.context)

    def _wait(self, seconds: float) -> None:
        # Through Playwright, so the browser connection keeps being serviced.
        self.page.wait_for_timeout(int(seconds * 1000))

    def pause(self, low: float, high: float) -> None:
        """A human-sized gap between two page loads, ending early when cancelled."""
        deadline = time.monotonic() + random.uniform(low, high)
        while time.monotonic() < deadline and not self.cancel.is_set():
            self._wait(0.5)

    def _choose(self, group: str, option: str) -> None:
        """Click one choice in Douyin's filter panel, opening the panel first if needed."""
        title = self.page.get_by_text(group, exact=True)
        if not (title.count() and title.first.is_visible()):
            trigger = self.page.get_by_text("筛选", exact=True).first
            trigger.hover(timeout=8000)
            self._wait(0.9)
            if not (title.count() and title.first.is_visible()):
                trigger.click(timeout=8000)
                self._wait(0.9)
        # The smallest block holding both the group's title and the choice.
        block = title.first.locator(f"xpath=ancestor::*[.//*[normalize-space(text())='{option}']][1]")
        block.get_by_text(option, exact=True).first.click(timeout=8000)

    def search(
        self,
        keyword: str,
        *,
        tab: str,
        sort_type: int,
        publish_time: int,
        enough: Callable[[list[Candidate]], bool],
        progress: Callable[[list[Candidate]], None],
        clicks: Sequence[tuple[str, str]] = (),
    ) -> PageResult:
        """Search like a person does: open the page, then keep scrolling for more.

        ``result.candidates`` keeps Douyin's own order, each video once. Scrolling ends when
        ``enough`` says so, Douyin has no more pages, or pages stop arriving. ``progress`` is
        called each time new videos arrive.

        ``clicks`` are (group, choice) pairs of Douyin's filter panel, clicked on the loaded
        page. Only what arrives after the last of them is kept.
        """
        responses: list[Any] = []

        def on_response(response) -> None:
            if any(path in str(response.url or "") for path in SEARCH_PATHS):
                responses.append(response)

        result = PageResult()
        known: set[str] = set()
        handled = 0
        # Until every filter is clicked, what arrives is not what was asked for.
        applied = not clicks

        def drain() -> bool:
            """Read the responses that arrived. True when there was at least one."""
            nonlocal handled
            arrived = False
            added = False
            while handled < len(responses):
                response = responses[handled]
                handled += 1
                try:
                    body = response.text()
                except Exception:
                    continue
                for payload in decode_payloads(body):
                    arrived = result.answered = True
                    result.blocked = result.blocked or block_reason(payload)
                    if "has_more" in payload:
                        result.exhausted = not payload["has_more"]
                    for item in map(to_candidate, iter_awemes(payload)):
                        if item and item.aweme_id not in known:
                            known.add(item.aweme_id)
                            result.candidates.append(item)
                            added = True
            if added and applied:
                progress(result.candidates)
            return arrived

        def wait_for_page(seconds: float) -> bool:
            """Wait for the next page of results, then a little longer for its other parts."""
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and not self.cancel.is_set():
                self._wait(0.3)
                if drain():
                    self._wait(random.uniform(1.2, 2.8))
                    drain()
                    return True
                if result.blocked:
                    break
            return False

        self.page.on("response", on_response)
        try:
            try:
                self.page.goto(
                    search_url(keyword, tab=tab, sort_type=sort_type, publish_time=publish_time),
                    wait_until="commit", timeout=30_000,
                )
            except Exception:
                # A slow page can still deliver the responses we are waiting for.
                pass
            arrived = wait_for_page(25)
            for number, (group, option) in enumerate(clicks, 1):
                if not arrived or result.blocked or self.cancel.is_set():
                    break
                self._wait(random.uniform(1.5, 3.5))
                drain()
                if number == len(clicks):
                    result.candidates.clear()
                    known.clear()
                    result.exhausted = result.answered = False
                    handled = len(responses)
                    applied = True
                try:
                    self._choose(group, option)
                except Exception:
                    result.unapplied = f"{group} {option}"
                    break
                arrived = wait_for_page(25)
            if arrived and applied and not result.unapplied:
                idle = 0
                for _scroll in range(MAX_SCROLLS):
                    if (self.cancel.is_set() or result.blocked or result.exhausted
                            or idle >= MAX_IDLE_SCROLLS or enough(result.candidates)):
                        break
                    self.page.mouse.move(700, 400)
                    self.page.mouse.wheel(0, random.randint(2500, 4000))
                    idle = 0 if wait_for_page(7) else idle + 1
        finally:
            self.page.remove_listener("response", on_response)
        if not applied:
            # Unfiltered videos must not pass for the filtered ones.
            result.candidates.clear()
        return result

    def wait_for_verification(
        self, keyword: str, *, tab: str, sort_type: int, publish_time: int, timeout_seconds: float,
    ) -> bool:
        """Show the refused search and wait while the user answers Douyin's check themselves.

        Nothing here touches the check, and the window stays until the user closes it: a check
        can cover a page that is already showing videos. Ends too when the task is stopped or
        time runs out. True when the page gave videos meanwhile.
        """
        responses: list[Any] = []

        def on_response(response) -> None:
            if any(path in str(response.url or "") for path in SEARCH_PATHS):
                responses.append(response)

        self.page.on("response", on_response)
        try:
            self.page.goto(
                search_url(keyword, tab=tab, sort_type=sort_type, publish_time=publish_time),
                wait_until="commit", timeout=30_000,
            )
        except Exception:
            pass
        handled = 0
        gave_videos = False
        try:
            self.page.bring_to_front()
            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline and not self.cancel.is_set() and not self.page.is_closed():
                self._wait(1)
                while handled < len(responses):
                    response = responses[handled]
                    handled += 1
                    try:
                        body = response.text()
                    except Exception:
                        continue
                    for payload in decode_payloads(body):
                        if not block_reason(payload) and next(iter_awemes(payload), None) is not None:
                            gave_videos = True
        except Exception:
            # The user closed the window.
            pass
        return gave_videos

    def wait_for_login(self, timeout_seconds: float) -> bool:
        """Keep a visible window open until the user has signed in to Douyin themselves."""
        try:
            self.page.goto("https://www.douyin.com/", wait_until="commit", timeout=30_000)
            self.page.bring_to_front()
        except Exception:
            pass
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline and not self.cancel.is_set():
            if self.logged_in():
                # Give the page time to finish writing the session before the browser closes.
                self._wait(8)
                return True
            self._wait(2)
        return False


class BrowserCollector:
    """Opens a DouyinPage in the browser of a Relay profile."""

    @contextmanager
    def session(self, profile_id: str, cancel: threading.Event, *, headed: bool = False) -> Iterator[DouyinPage]:
        import core.config as config
        from core.account_alerts import require_verified_account
        from services.browser.browser_profile_service import connected_browser_profile, create_background_page

        profile = config.load_profile_configs().get(str(profile_id))
        if profile is None:
            raise RuntimeError(f"Không tìm thấy Profile {profile_id}.")
        if not headed:
            require_verified_account(profile_id, "douyin")
        if headed:
            profile = {**profile, "browser": {**(profile.get("browser") or {}), "headless": False, "background": False}}
        browser_id = str((profile.get("douyin") or {}).get("gemlogin_profile_id") or profile_id)
        with connected_browser_profile(
            browser_id,
            config.API_URL,
            profile_config=profile,
            resource_saving=False,
            close_profile_on_exit=True,
        ) as browser:
            context = browser.contexts[0]
            page = create_background_page(browser, context)
            try:
                yield DouyinPage(page, context, cancel)
            finally:
                try:
                    page.close()
                except Exception:
                    pass
