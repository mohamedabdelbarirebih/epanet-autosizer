"""Helpers for locating EPANET 2.2, launching `.inp` files, and reading MRU state."""

from __future__ import annotations

import configparser
import ctypes
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable


DEFAULT_EPANET_PATHS = (
    Path(r"C:\Program Files (x86)\EPANET 2.2\Epanet2w.exe"),
    Path(r"C:\Program Files\EPANET 2.2\Epanet2w.exe"),
    Path(r"C:\Program Files (x86)\EPANET2\epanet2w.exe"),
)


def find_epanet_exe() -> Path | None:
    """Return the path to the installed EPANET 2.2 GUI executable, if found."""
    env_override = os.environ.get("EPANET2W_EXE")
    if env_override:
        p = Path(env_override)
        if p.exists():
            return p
    for candidate in DEFAULT_EPANET_PATHS:
        if candidate.exists():
            return candidate
    return None


def open_in_epanet(inp_path: str | Path) -> subprocess.Popen | None:
    """Launch EPANET 2.2 GUI with the given `.inp` or `.net` file."""
    exe = find_epanet_exe()
    if exe is None:
        return None
    target = str(Path(inp_path).resolve())
    return subprocess.Popen([str(exe), target], close_fds=True)


def get_epanet_ini_path() -> Path:
    """Return the default `%APPDATA%\\EPANET\\epanet2.ini` path."""
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "EPANET" / "epanet2.ini"


def read_epanet_mru(ini_path: Path | None = None) -> tuple[list[Path], Path | None]:
    """Read `[MRU]` entries and `[Directories] DataDir` from `epanet2.ini`."""
    path = ini_path or get_epanet_ini_path()
    if not path.exists():
        return [], None

    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # preserve case
    try:
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="ignore")
        parser.read_string(text)
    except Exception:
        return [], None

    mru_paths: list[Path] = []
    if parser.has_section("MRU"):
        items = sorted(
            parser.items("MRU"),
            key=lambda kv: int(kv[0]) if kv[0].isdigit() else 999,
        )
        for _, val in items:
            cleaned = val.strip()
            if cleaned:
                mru_paths.append(Path(cleaned))

    data_dir: Path | None = None
    if parser.has_option("Directories", "DataDir"):
        raw_dir = parser.get("Directories", "DataDir").strip()
        if raw_dir:
            data_dir = Path(raw_dir)

    return mru_paths, data_dir


def extract_title_filename(window_title: str) -> str | None:
    """Extract the open project filename from an EPANET 2.2 window title.

    Examples:
      'EPANET 2.2 - My_Network.net'     -> 'My_Network.net'
      'EPANET 2.2 - [Reseau_AEP.inp]'               -> 'Reseau_AEP.inp'
      'EPANET 2.2 - *Reseau_AEP.inp'                -> 'Reseau_AEP.inp'
      'EPANET 2.2'                                  -> None
    """
    if not window_title:
        return None
    match = re.search(r"EPANET(?:\s+[\d.]+)?\s*[-–—]\s*(.+)$", window_title, re.IGNORECASE)
    if not match:
        return None
    tail = match.group(1).strip().strip("[]").lstrip("*").strip()
    if not tail or tail.lower() in {"unnamed", "untitled"}:
        return None
    return tail


def file_epanet_was_started_with(pid: int) -> Path | None:
    """The file in the command line of a running EPANET (double-click, or opened by this tool).

    EPANET adds a file to its recent list only when it closes, so that list does not know it yet.
    """
    if sys.platform != "win32" or not pid:
        return None
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    query = ctypes.WinDLL("ntdll").NtQueryInformationProcess
    query.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    handle = kernel32.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        buffer = ctypes.create_string_buffer(70_000)
        if query(handle, 60, buffer, len(buffer), None) != 0:  # ProcessCommandLineInformation
            return None
        size = ctypes.c_uint16.from_buffer(buffer).value  # UNICODE_STRING: sizes, pointer, then the text
        start = 2 * ctypes.sizeof(ctypes.c_void_p)
        command = buffer.raw[start:start + size].decode("utf-16-le", errors="ignore")
    finally:
        kernel32.CloseHandle(handle)
    return file_in_command(command)


def file_in_command(command: str) -> Path | None:
    """The full path given to EPANET in its command line, with or without quotes."""
    match = re.match(r'\s*"?.*?\.exe"?\s+(.*)$', command, re.IGNORECASE)
    if match is None:
        return None
    path = Path(match.group(1).strip().strip('"'))
    try:
        return path if path.is_absolute() and path.is_file() else None
    except OSError:
        return None


def resolve_active_epanet_file(
    window_title: str,
    mru_paths: Iterable[Path] | None = None,
    data_dir: Path | None = None,
    *,
    ini_path: Path | None = None,
    started_with: Path | None = None,
) -> Path | None:
    """Resolve the full path to the project currently open in EPANET 2.2.

    Matches the filename from EPANET's window title against:
      1. Direct path if the title itself contains a full path.
      2. The file EPANET was started with.
      3. `[MRU]` entries in `epanet2.ini`.
      4. `[Directories] DataDir` joined with the title filename.
      5. If the title names no file at all, the most recent project that still exists.
    """
    if mru_paths is None:
        mru_list, ini_data_dir = read_epanet_mru(ini_path)
        if data_dir is None:
            data_dir = ini_data_dir
    else:
        mru_list = list(mru_paths)

    title_name = extract_title_filename(window_title)
    if title_name:
        direct = Path(title_name)
        if direct.is_absolute() and direct.exists():
            return direct

        target_lower = Path(title_name).name.lower()
        target_stem = Path(title_name).stem.lower()

        if started_with is not None and target_lower in (started_with.name.lower(), started_with.stem.lower()):
            return started_with

        # The file EPANET shows, looked up in its list of recent files, then in its data folder.
        # If it is not found, say so: opening another recent project would size the wrong network.
        for p in mru_list:
            if p.name.lower() == target_lower and p.exists():
                return p
        for p in mru_list:
            if p.stem.lower() == target_stem and p.exists():
                return p
        if data_dir is not None:
            for name in (title_name, f"{title_name}.net", f"{title_name}.inp"):
                candidate = data_dir / name
                if candidate.is_file():
                    return candidate
        return None

    # EPANET shows no file name: propose the last project it opened
    return next((p for p in mru_list if p.exists()), None)
