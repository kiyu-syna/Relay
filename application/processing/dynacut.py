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
    """There is no switch: DynaCut is used whenever it is on this computer."""
    installed = is_installed()
    return {"installed": installed, "enabled": installed}
