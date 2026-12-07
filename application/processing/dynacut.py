"""DynaCut is a separate, optional program. Relay offers its features only when integrated."""
from __future__ import annotations

SETTING_KEY = "DYNACUT_ENABLED"


def is_installed() -> bool:
    """DynaCut registers the dynacut:// address that Relay opens it with."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"dynacut\shell\open\command"):
            return True
    except (ImportError, OSError):
        return False


def status(settings: dict) -> dict:
    """On when the person switched it on; until they choose, on if DynaCut is on this computer."""
    installed = is_installed()
    chosen = settings.get(SETTING_KEY)
    return {"installed": installed, "enabled": chosen if isinstance(chosen, bool) else installed}
