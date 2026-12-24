"""Windows Startup registration helpers using HKCU Run (no admin privileges required)."""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "EPANETAutoSizer"


def build_startup_command(
    *,
    executable: Path | None = None,
    companion_script: Path | None = None,
) -> str:
    """Build the command string registered in Windows Startup for the companion."""
    if executable is not None:
        exe = Path(executable).resolve()
        if companion_script is not None:
            return f'"{exe}" "{Path(companion_script).resolve()}"'
        return f'"{exe}"'

    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'

    current = Path(sys.executable).resolve()
    if current.name.lower() == "python.exe":
        pythonw = current.with_name("pythonw.exe")
        if pythonw.exists():
            current = pythonw
    script = (
        Path(companion_script).resolve()
        if companion_script is not None
        else Path(__file__).resolve().parent.parent / "epanet_companion.py"
    )
    return f'"{current}" "{script}"'


def install_startup(
    command: str | None = None,
    *,
    reg_key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
) -> str:
    """Register `command` under HKCU Run so the companion starts automatically on login."""
    if sys.platform != "win32":
        raise RuntimeError("Windows Startup registration is only supported on Windows.")
    import winreg

    cmd = command or build_startup_command()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, cmd)
    return cmd


def get_startup_command(
    *,
    reg_key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
) -> str | None:
    """Return the currently registered startup command, or None if not registered."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return str(val)
    except FileNotFoundError:
        return None
    except OSError:
        return None


def is_startup_installed(
    *,
    reg_key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
) -> bool:
    """Return True if EPANET Auto-Sizer is registered to auto-start on Windows login."""
    return get_startup_command(reg_key_path=reg_key_path, value_name=value_name) is not None


def uninstall_startup(
    *,
    reg_key_path: str = RUN_KEY_PATH,
    value_name: str = APP_VALUE_NAME,
) -> bool:
    """Remove the EPANET Auto-Sizer entry from HKCU Run. Returns True if it existed."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, value_name)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False
