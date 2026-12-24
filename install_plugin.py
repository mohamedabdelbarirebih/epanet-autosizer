"""One-shot installer/uninstaller for local Windows Startup auto-launch."""

from __future__ import annotations

import argparse

from epanet_companion import launch_companion_background
from engine.startup import install_startup, is_startup_installed, uninstall_startup


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Register or unregister EPANET Auto-Sizer Companion in Windows Startup."
    )
    parser.add_argument("--uninstall", action="store_true", help="Remove from Windows Startup.")
    parser.add_argument("--status", action="store_true", help="Check current Windows Startup status.")
    parser.add_argument("--no-launch", action="store_true", help="Register Startup without starting now.")
    args = parser.parse_args(argv)

    if args.status:
        print("Installed" if is_startup_installed() else "Not installed")
        return 0

    if args.uninstall:
        removed = uninstall_startup()
        print("Removed from Windows Startup." if removed else "Entry was not registered.")
        return 0

    cmd = install_startup()
    print(f"Registered in Windows Startup:\n  {cmd}")
    if not args.no_launch:
        launch_companion_background()
        print("EPANET Auto-Sizer Companion started in background.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
