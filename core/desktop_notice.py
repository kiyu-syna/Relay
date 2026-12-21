"""A Windows notification (the toast in the corner of the screen), for things a person must act on.

It goes through Windows PowerShell, which every Windows 10/11 has, so Relay needs no extra package. The title and
text travel in environment variables and are XML-escaped there: nothing in them is read as a command. Shown under
Relay's own name when Windows knows the installed app, else under Windows PowerShell's.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from core.utils import logger

APP_ID = "com.dynatool.desktop"
FALLBACK_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
REPEAT_SECONDS = 120  # the same notice is not shown twice within this time

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$app = (Get-StartApps | Where-Object { $_.AppID -eq $env:RELAY_NOTICE_APP } | Select-Object -First 1).AppID
if (-not $app) { $app = $env:RELAY_NOTICE_FALLBACK }
$title = [System.Security.SecurityElement]::Escape($env:RELAY_NOTICE_TITLE)
$text = [System.Security.SecurityElement]::Escape($env:RELAY_NOTICE_TEXT)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast scenario='reminder'><visual><binding template='ToastGeneric'><text>$title</text><text>$text</text></binding></visual><actions><action content='OK' arguments='dismiss' activationType='system'/></actions></toast>")
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""

_recent: dict[str, float] = {}
_lock = threading.Lock()


def desktop_notice(title: str, text: str) -> bool:
    """Show the notice without waiting for it. False when skipped (not Windows, or shown a moment ago)."""
    if sys.platform != "win32":
        return False
    key = f"{title}\n{text}"
    now = time.monotonic()
    with _lock:
        if now - _recent.get(key, -REPEAT_SECONDS) < REPEAT_SECONDS:
            return False
        _recent[key] = now
    env = {
        **os.environ,
        "RELAY_NOTICE_TITLE": str(title)[:120],
        "RELAY_NOTICE_TEXT": str(text)[:400],
        "RELAY_NOTICE_APP": APP_ID,
        "RELAY_NOTICE_FALLBACK": FALLBACK_APP_ID,
    }
    try:
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _SCRIPT],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
    except OSError as exc:
        logger.warning("Không hiện được thông báo Windows: %s", exc)
        return False
