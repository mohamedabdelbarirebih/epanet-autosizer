"""EPANET 2.2 Companion Watcher & Unified Entry Point.

Runs quietly in the background on Windows. Whenever EPANET 2.2 (`Epanet2w.exe`)
is the active foreground window, a compact floating "Auto-Size" / "Dimensionner"
button appears near the top-right of the EPANET window. Clicking it—or pressing
Ctrl+Shift+S—detects the currently open `.inp` / `.net` project and opens the
native Auto-Sizer plugin dialog.

Also acts as the single unified entry point for the PyInstaller `.exe` bundle:
  - (no args)             : run the background EPANET companion watcher
  - --gui [--input FILE]  : launch the native CustomTkinter plugin dialog
  - --studio [--input F]  : launch the full Streamlit Web Studio in browser
  - --install [--silent]  : register Windows Startup and start companion
  - --uninstall [--silent]: remove Windows Startup registration
"""

from __future__ import annotations

import sys

if __name__ == "__main__" and sys.argv[1:2] == ["--probe"]:
    # Child process that tries a network first (see `engine.probe`): no window, so nothing else to load
    from engine.probe import run_probe

    raise SystemExit(run_probe(sys.argv[2:]))

import argparse
import ctypes
import ctypes.wintypes as wintypes
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import customtkinter as ctk

from engine.epanet_launcher import file_epanet_was_started_with, resolve_active_epanet_file
from engine.i18n import get_language, get_settings_path, resource_root, t
from engine.startup import install_startup, uninstall_startup


PROJECT_ROOT = resource_root()
PLUGIN_GUI_SCRIPT = PROJECT_ROOT / "plugin_gui.py"

# Win32 constants
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_NOREPEAT = 0x4000
_VK_S = 0x53
_WM_HOTKEY = 0x0312
_HOTKEY_ID = 0xEA51
_ERROR_ALREADY_EXISTS = 183
_MB_OK = 0x00000000
_MB_ICONINFORMATION = 0x00000040
_MB_ICONERROR = 0x00000010

_MUTEX_NAME = "Local\\EpanetAutoSizerCompanionMutex"
_EPANET_EXE_NAMES = {"epanet2w.exe", "epanet2.exe"}


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    exe_name: str
    rect: tuple[int, int, int, int]  # (left, top, right, bottom)
    pid: int = 0


def acquire_single_instance_mutex(name: str = _MUTEX_NAME) -> int | None:
    """Acquire a Windows named mutex. Returns handle if unique, or None if already running."""
    if sys.platform != "win32":
        return 1
    kernel32 = ctypes.windll.kernel32
    kernel32.SetLastError(0)
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def release_single_instance_mutex(handle: int | None) -> None:
    """Close a previously acquired Windows mutex handle."""
    if sys.platform == "win32" and handle:
        ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))


def _show_message_box(title: str, body: str, *, error: bool = False) -> None:
    if sys.platform == "win32":
        flags = _MB_OK | (_MB_ICONERROR if error else _MB_ICONINFORMATION)
        ctypes.windll.user32.MessageBoxW(None, body, title, flags)
    else:
        print(f"{title}: {body}")


def _get_process_exe_name(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name.lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def get_foreground_window_info() -> WindowInfo | None:
    """Return process/title/rect info for the current Windows foreground window."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None

    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    title = buf.value

    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe_name = _get_process_exe_name(pid.value)

    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return WindowInfo(
        hwnd=int(hwnd),
        title=title,
        exe_name=exe_name,
        rect=(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
        pid=int(pid.value),
    )


def _find_epanet_window_anywhere() -> WindowInfo | None:
    """Search top-level visible windows for an open EPANET 2.2 instance."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    found: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum_cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe_name = _get_process_exe_name(pid.value)
        if exe_name in _EPANET_EXE_NAMES:
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            found.append(
                WindowInfo(
                    hwnd=int(hwnd),
                    title=buf.value,
                    exe_name=exe_name,
                    rect=(int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
                    pid=int(pid.value),
                )
            )
            return False
        return True

    user32.EnumWindows(_enum_cb, 0)
    return found[0] if found else None


def _python_gui_executable() -> str:
    """Prefer pythonw.exe on Windows to avoid flashing a console window."""
    current = Path(sys.executable)
    if current.name.lower() == "python.exe":
        pythonw = current.with_name("pythonw.exe")
        if pythonw.exists():
            return str(pythonw)
    return str(current)


def launch_plugin_gui(active_file: Path | None) -> subprocess.Popen:
    """Spawn the native plugin dialog, pre-loaded with `active_file` if resolved."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--gui"]
        cwd = str(Path(sys.executable).resolve().parent)
    else:
        cmd = [_python_gui_executable(), str(PLUGIN_GUI_SCRIPT)]
        cwd = str(PROJECT_ROOT)
    if active_file is not None:
        cmd.extend(["--input", str(active_file)])
    return subprocess.Popen(cmd, cwd=cwd, close_fds=True)


def launch_companion_background() -> subprocess.Popen:
    """Spawn the background companion process detached from any console."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
        cwd = str(Path(sys.executable).resolve().parent)
    else:
        cmd = [_python_gui_executable(), str(Path(__file__).resolve())]
        cwd = str(PROJECT_ROOT)
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    return subprocess.Popen(cmd, cwd=cwd, close_fds=True, creationflags=creationflags)


def _close_when_unused(grace_s: float = 600.0) -> None:
    """End the Studio some minutes after its last page is closed, instead of leaving it running."""
    from streamlit import runtime

    last_seen = time.monotonic()
    while time.monotonic() - last_seen < grace_s:
        time.sleep(15)
        try:
            in_use = runtime.exists() and runtime.get_instance()._session_mgr.num_active_sessions() > 0
        except Exception:
            return  # unknown version of Streamlit: leave it open
        if in_use:
            last_seen = time.monotonic()
    os._exit(0)


def run_streamlit_studio(input_file: str | None = None) -> int:
    """Run the Streamlit web studio in-process (supports PyInstaller `--windowed` mode)."""
    root = resource_root()
    app_py = root / "app.py"
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    # In `--windowed` / `pythonw.exe` mode stdout/stderr can be None, which breaks Click/Streamlit.
    if sys.stdout is None or sys.stderr is None:
        log_path = get_settings_path().parent / "studio.log"
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_fh = open(log_path, "a", encoding="utf-8", buffering=1)
        except OSError:
            log_fh = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = log_fh
        if sys.stderr is None:
            sys.stderr = log_fh

    from streamlit.web import cli as stcli

    st_args = [
        "streamlit",
        "run",
        str(app_py),
        "--global.developmentMode=false",
        "--server.headless=false",
        "--server.address=127.0.0.1",
        "--server.showEmailPrompt=false",
        "--browser.gatherUsageStats=false",
    ]
    if input_file:
        st_args.extend(["--", "--input", str(input_file)])

    threading.Thread(target=_close_when_unused, daemon=True).start()
    sys.argv = st_args
    try:
        stcli.main()
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0
    return 0


class EpanetCompanionApp(ctk.CTk):
    """Floating 'Auto-Size' / 'Dimensionner' pill docked to EPANET 2.2 + Ctrl+Shift+S hotkey."""

    PILL_WIDTH = 160
    PILL_HEIGHT = 34

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{self.PILL_WIDTH}x{self.PILL_HEIGHT}+40+40")

        self._lang: str = get_language()
        self._last_epanet_title: str = ""
        self._own_hwnd: int = 0
        self._visible: bool = False
        self._stop_hotkey = threading.Event()
        self._hotkey_thread_id: int | None = None

        self._build_pill()
        self.withdraw()

        self.update_idletasks()
        self._own_hwnd = int(self.winfo_id())

        self._start_hotkey_listener()
        self.after(200, self._poll_epanet_window)

    def _build_pill(self) -> None:
        frame = ctk.CTkFrame(self, corner_radius=8, border_width=1, border_color="#3B8ED0")
        frame.pack(fill="both", expand=True)

        self._action_btn = ctk.CTkButton(
            frame,
            text=t("companion_btn", self._lang),
            width=120,
            height=26,
            corner_radius=6,
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self._trigger_autosizer,
        )
        self._action_btn.pack(side="left", padx=(4, 2), pady=3)

        ctk.CTkButton(
            frame,
            text="×",
            width=26,
            height=26,
            corner_radius=6,
            fg_color="transparent",
            hover_color="#B71C1C",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._quit,
        ).pack(side="right", padx=(0, 4), pady=3)

    def _sync_language(self) -> None:
        current = get_language()
        if current != self._lang:
            self._lang = current
            self._action_btn.configure(text=t("companion_btn", self._lang))

    def _start_hotkey_listener(self) -> None:
        if sys.platform != "win32":
            return

        def _hotkey_loop() -> None:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            self._hotkey_thread_id = int(kernel32.GetCurrentThreadId())
            registered = user32.RegisterHotKey(
                None,
                _HOTKEY_ID,
                _MOD_CONTROL | _MOD_SHIFT | _MOD_NOREPEAT,
                _VK_S,
            )
            if not registered:
                return
            msg = wintypes.MSG()
            try:
                while not self._stop_hotkey.is_set():
                    res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if res <= 0:
                        break
                    if msg.message == _WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                        self.after(0, self._trigger_autosizer)
            finally:
                user32.UnregisterHotKey(None, _HOTKEY_ID)

        threading.Thread(target=_hotkey_loop, daemon=True).start()

    def _poll_epanet_window(self) -> None:
        info = get_foreground_window_info()
        if info is not None and info.exe_name in _EPANET_EXE_NAMES:
            self._sync_language()
            self._last_epanet_title = info.title
            left, top, right, _bottom = info.rect
            x = max(0, right - self.PILL_WIDTH - 18)
            y = max(0, top + 56)
            self.geometry(f"{self.PILL_WIDTH}x{self.PILL_HEIGHT}+{x}+{y}")
            if not self._visible:
                self.deiconify()
                self.attributes("-topmost", True)
                self._visible = True
        elif info is not None and info.hwnd == self._own_hwnd:
            pass
        else:
            if self._visible:
                self.withdraw()
                self._visible = False

        self.after(250, self._poll_epanet_window)

    def _trigger_autosizer(self) -> None:
        title = self._last_epanet_title
        epanet_win = _find_epanet_window_anywhere()
        if epanet_win is not None and epanet_win.title:
            title = epanet_win.title
        started_with = file_epanet_was_started_with(epanet_win.pid) if epanet_win is not None else None
        active_file = resolve_active_epanet_file(title, started_with=started_with)
        launch_plugin_gui(active_file)

    def _quit(self) -> None:
        self._stop_hotkey.set()
        if sys.platform == "win32" and self._hotkey_thread_id is not None:
            ctypes.windll.user32.PostThreadMessageW(self._hotkey_thread_id, 0x0012, 0, 0)
        self.destroy()


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="EPANET 2.2 Auto-Sizer Companion & Unified Launcher."
    )
    parser.add_argument("--gui", action="store_true", help="Launch the native plugin dialog directly.")
    parser.add_argument("--studio", action="store_true", help="Launch the Streamlit Web Studio directly.")
    parser.add_argument("--input", "-i", type=str, default=None, help="Path to EPANET .inp or .net file.")
    parser.add_argument("--install", action="store_true", help="Register Windows Startup and start companion.")
    parser.add_argument("--uninstall", action="store_true", help="Remove Windows Startup registration.")
    parser.add_argument("--silent", action="store_true", help="Suppress confirmation dialog on install/uninstall.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_cli_parser().parse_args(argv)

    if args.install:
        try:
            install_startup()
            launch_companion_background()
            if not args.silent:
                _show_message_box(t("install_title"), t("install_ok"))
            return 0
        except Exception as exc:
            if not args.silent:
                _show_message_box(t("install_title"), t("install_fail", error=exc), error=True)
            return 1

    if args.uninstall:
        removed = uninstall_startup()
        if not args.silent:
            msg = t("uninstall_ok") if removed else t("uninstall_not_found")
            _show_message_box(t("uninstall_title"), msg)
        return 0

    if args.gui:
        import plugin_gui

        gui_argv = ["--input", args.input] if args.input else []
        return plugin_gui.main(gui_argv)

    if args.studio:
        return run_streamlit_studio(args.input)

    mutex_handle = acquire_single_instance_mutex()
    if mutex_handle is None:
        return 0

    try:
        app = EpanetCompanionApp()
        app.mainloop()
        return 0
    finally:
        release_single_instance_mutex(mutex_handle)


if __name__ == "__main__":
    raise SystemExit(main())
