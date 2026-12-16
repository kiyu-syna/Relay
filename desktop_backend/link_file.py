"""Tells other programs on this computer (DynaCut) where Relay's backend is listening.

The file holds the address and the access token, so it lives in the signed-in user's own
folder and is replaced on every start. Only that Windows account can read it.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import core.config as config


def link_path() -> Path:
    base = os.environ.get("DYNA_LINK_DIR") or os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "Dyna" / "relay-link.json"


def write_link(host: str, port: int, token: str, path: Path | None = None) -> Path:
    target = path or link_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    data_dir = str(config.BASE_DIR)
    record = {"host": host, "port": int(port), "token": token, "pid": os.getpid(), "data_dir": data_dir}
    temporary = target.with_name(target.name + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(record), encoding="utf-8")
    os.replace(temporary, target)
    if getattr(sys, "frozen", False):  # kept after Relay closes, so an agent can start it on the same data
        target.with_name("relay-data.json").write_text(json.dumps({"data_dir": data_dir}), encoding="utf-8")
    return target


def clear_link(path: Path | None = None) -> None:
    """Removes the file, but only when it still describes this process (a newer Relay may have replaced it)."""
    target = path or link_path()
    try:
        record = json.loads(target.read_text(encoding="utf-8"))
        if int(record.get("pid", -1)) == os.getpid():
            target.unlink()
    except (OSError, ValueError, TypeError):
        pass
