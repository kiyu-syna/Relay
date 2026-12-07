"""Free translation of video descriptions into Vietnamese.

Uses the public endpoint Google Translate's own web widgets call. It needs no key and costs nothing,
but it is not a promised service: it can refuse when asked too much, so the caller must live without it.
The widgets' endpoint is rate limited first (429); the one the Chrome extension calls is then tried.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import requests

ENDPOINT = "https://translate.googleapis.com/translate_a/single"
SPARE_ENDPOINT = "https://clients5.google.com/translate_a/t"
TIMEOUT_SECONDS = 15
# The endpoint takes text in the body, but very long text is cut: a description is never longer in practice.
MAX_CHARS = 1500
WORKERS = 4
# No letter at all (only symbols, numbers, emoji): nothing to translate. A hashtag has words, so it is translated.
_NOTHING_TO_SAY = re.compile(r"^[\W_\d]*$")


class TranslationRefused(RuntimeError):
    """The service answered with an error (too many requests, blocked): stop and try again later."""


def worth_translating(text: str) -> bool:
    return bool(text and not _NOTHING_TO_SAY.match(text))


def translate_one(text: str, language: str = "vi", session: requests.Session | None = None) -> str:
    """One description in, its translation out. Raises TranslationRefused when the service says no."""
    post = (session or requests).post
    try:
        response = _ask(post, ENDPOINT, {"client": "gtx", "sl": "auto", "tl": language, "dt": "t"}, text)
        parts = response[0]
        if not isinstance(parts, list):
            raise TypeError("unexpected answer")
        return "".join(str(part[0]) for part in parts if isinstance(part, list) and part and part[0]).strip()
    except TranslationRefused:
        pass
    except (ValueError, IndexError, TypeError, KeyError):
        pass
    try:
        # Answers [["translation", "detected language"]].
        answer = _ask(post, SPARE_ENDPOINT, {"client": "dict-chrome-ex", "sl": "auto", "tl": language}, text)
        if not isinstance(answer, list):
            raise TypeError("unexpected answer")
        first = answer[0]
        done = first[0] if isinstance(first, list) else first
        if not isinstance(done, str):
            raise TypeError("unexpected answer")
        return done.strip()
    except (ValueError, IndexError, TypeError, KeyError) as exc:
        raise TranslationRefused("Dịch vụ dịch trả về dữ liệu lạ") from exc


def _ask(post, endpoint: str, params: dict, text: str):
    try:
        response = post(endpoint, params=params, data={"q": text[:MAX_CHARS]}, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise TranslationRefused(f"Không kết nối được dịch vụ dịch: {exc.__class__.__name__}") from exc
    if response.status_code != 200:
        raise TranslationRefused(f"Dịch vụ dịch trả lỗi {response.status_code}")
    return response.json()


def translate_many(texts: list[str], language: str = "vi") -> dict[str, str]:
    """Translate each distinct text; returns what could be translated.

    A refusal ends the batch early, keeping what was already done.
    """
    wanted = list(dict.fromkeys(text for text in texts if worth_translating(text)))
    done: dict[str, str] = {}
    if not wanted:
        return done
    with requests.Session() as session, ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [(text, pool.submit(translate_one, text, language, session)) for text in wanted]
        refused = False
        for text, future in futures:
            if refused:
                future.cancel()
                continue
            try:
                result = future.result()
            except TranslationRefused:
                refused = True
                continue
            if result:
                done[text] = result
    return done
