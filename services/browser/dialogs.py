"""Answering a page's dialog when several Playwright clients share one Chromium.

Without a listener each client's driver closes the dialog by itself. The ones that come second get
"No dialog is showing", which Playwright's driver does not catch: the driver process exits and the
upload it was running dies with it. With a listener the driver leaves the dialog to Python, where
losing the race is an ordinary exception.
"""
from __future__ import annotations


def _answer(dialog) -> None:
    try:
        # The same choice Playwright makes on its own: leave the page, say no to the rest.
        if dialog.type == "beforeunload":
            dialog.accept()
        else:
            dialog.dismiss()
    except Exception:
        # Another client answered first.
        pass


def answer_dialogs(*contexts) -> None:
    """Call for every context of every client, launched or attached."""
    for context in contexts:
        listen = getattr(context, "on", None)
        if callable(listen):
            listen("dialog", _answer)


def answer_browser_dialogs(browser) -> None:
    """The same for every context a connected browser already has."""
    contexts = getattr(browser, "contexts", None)
    if isinstance(contexts, (list, tuple)):
        answer_dialogs(*contexts)
