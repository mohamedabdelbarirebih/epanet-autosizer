"""Build a standalone Windows distribution of EPANET Auto-Sizer (with Streamlit Studio)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from engine.about import AUTHOR, EMAIL, LINKEDIN


PROJECT_ROOT = Path(__file__).resolve().parent
DIST_NAME = "EPANET-AutoSizer"
VERSION = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def _version_file(folder: Path) -> Path:
    """What Windows shows in the properties of the .exe."""
    numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)
    texts = {"ProductName": "EPANET Auto-Sizer", "FileDescription": "EPANET Auto-Sizer", "ProductVersion": VERSION,
             "CompanyName": AUTHOR, "LegalCopyright": f"Copyright (C) {AUTHOR}",
             "FileVersion": VERSION, "OriginalFilename": f"{DIST_NAME}.exe"}
    entries = ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in texts.items())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "version.txt"
    path.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0, OS=0x40004, "
        f"fileType=1, subtype=0, date=(0, 0)), kids=[StringFileInfo([StringTable('040904B0', [{entries}])]), "
        "VarFileInfo([VarStruct('Translation', [1033, 1200])])])",
        encoding="utf-8",
    )
    return path


def find_inno_setup() -> Path:
    """The Inno Setup compiler (free, https://jrsoftware.org): needed only to build the installer."""
    for folder in (os.environ.get("LOCALAPPDATA", "") + r"\Programs", os.environ.get("ProgramFiles(x86)", ""),
                   os.environ.get("ProgramFiles", "")):
        compiler = Path(folder) / "Inno Setup 6" / "ISCC.exe"
        if compiler.is_file():
            return compiler
    raise SystemExit("Inno Setup 6 is not installed. Run: winget install JRSoftware.InnoSetup")


def build_installer(dist_root: Path) -> Path:
    """One file to give to users: dist/EPANET-AutoSizer-Setup.exe."""
    subprocess.run(
        [str(find_inno_setup()), "/Qp", f"/DAppVersion={VERSION}", f"/DBundleDir={dist_root / DIST_NAME}",
         f"/DOutDir={dist_root}", f"/DAuthor={AUTHOR}", f"/DAuthorEmail={EMAIL}", f"/DAuthorPage={LINKEDIN}",
         str(PROJECT_ROOT / "installer" / "setup.iss")],
        check=True,
    )
    return dist_root / f"{DIST_NAME}-Setup.exe"


def _write_friend_scripts(dist_dir: Path) -> None:
    install_bat = (
        "@echo off\r\n"
        'start "" "%~dp0EPANET-AutoSizer.exe" --install\r\n'
    )
    uninstall_bat = (
        "@echo off\r\n"
        'start "" "%~dp0EPANET-AutoSizer.exe" --uninstall\r\n'
    )
    readme_txt = (
        "EPANET Auto-Sizer (EN / FR)\r\n"
        "===========================\r\n\r\n"
        "ENGLISH\r\n"
        "1. Extract this whole folder where you want (for example C:\\Tools\\EPANET-AutoSizer).\r\n"
        "2. Double-click 'Install_EPANET_AutoSizer.bat'. No Python and no administrator rights needed.\r\n"
        "3. Open your network in EPANET 2.2 and SAVE it.\r\n"
        "4. Click the floating 'Auto-Size' button, or press Ctrl+Shift+S.\r\n"
        "5. Follow the 3 steps: Network, Rules, Result.\r\n"
        "   The sized network is saved in a new file, '<name>_sized.inp'. Your own file is not changed.\r\n"
        "To stop the automatic start: 'Uninstall_EPANET_AutoSizer.bat'.\r\n"
        f"Made by {AUTHOR} - {EMAIL} - {LINKEDIN}\r\n\r\n"
        "FRAN\u00c7AIS\r\n"
        "1. Extrayez tout ce dossier o\u00f9 vous voulez (par exemple C:\\Tools\\EPANET-AutoSizer).\r\n"
        "2. Double-cliquez sur 'Install_EPANET_AutoSizer.bat'. Sans Python ni droits administrateur.\r\n"
        "3. Ouvrez votre r\u00e9seau dans EPANET 2.2 et ENREGISTREZ-le.\r\n"
        "4. Cliquez sur le bouton flottant 'Dimensionner', ou appuyez sur Ctrl+Shift+S.\r\n"
        "5. Suivez les 3 \u00e9tapes : R\u00e9seau, R\u00e8gles, R\u00e9sultat.\r\n"
        "   Le r\u00e9seau dimensionn\u00e9 est enregistr\u00e9 dans un nouveau fichier, '<nom>_sized.inp'.\r\n"
        "   Votre fichier n'est pas modifi\u00e9.\r\n"
        "Pour arr\u00eater le d\u00e9marrage automatique : 'Uninstall_EPANET_AutoSizer.bat'.\r\n"
        f"R\u00e9alis\u00e9 par {AUTHOR} - {EMAIL} - {LINKEDIN}\r\n"
    )
    (dist_dir / "Install_EPANET_AutoSizer.bat").write_text(install_bat, encoding="ascii")
    (dist_dir / "Uninstall_EPANET_AutoSizer.bat").write_text(uninstall_bat, encoding="ascii")
    (dist_dir / "README.txt").write_bytes(readme_txt.encode("utf-8-sig"))


def build_bundle(*, create_zip: bool = True, dist_root: Path = PROJECT_ROOT / "dist") -> Path:
    dist_dir, work_dir = dist_root / DIST_NAME, dist_root.parent / "build"
    sep = ";" if sys.platform == "win32" else ":"
    cmd = [sys.executable, "-m", "PyInstaller", "--onedir", "--windowed", "--noconfirm", "--clean", "--name", DIST_NAME]
    cmd += ["--distpath", str(dist_root), "--workpath", str(work_dir), "--specpath", str(work_dir), "--paths", str(PROJECT_ROOT)]
    for package in ("wntr", "customtkinter", "streamlit", "plotly", "altair"):
        cmd += ["--collect-all", package]
    # `app.py` is run by Streamlit as a file, so PyInstaller cannot see what it imports
    for package in ("engine", "catalogs"):
        cmd += ["--collect-submodules", package]
    icon = PROJECT_ROOT / "assets" / "icon.ico"
    cmd += ["--icon", str(icon), "--add-data", f"{icon}{sep}assets", "--version-file", str(_version_file(work_dir))]
    cmd += ["--copy-metadata", "streamlit", "--hidden-import", "plugin_gui"]
    cmd += ["--add-data", f"{PROJECT_ROOT / 'app.py'}{sep}."]
    cmd += ["--add-data", f"{PROJECT_ROOT / '.streamlit' / 'config.toml'}{sep}.streamlit"]
    cmd.append(str(PROJECT_ROOT / "epanet_companion.py"))
    subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=True)
    _write_friend_scripts(dist_dir)

    if create_zip:
        archive_base = dist_root / DIST_NAME
        zip_path = Path(shutil.make_archive(str(archive_base), "zip", dist_root, DIST_NAME))
        print(f"Shareable ZIP created: {zip_path}")

    return dist_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone Windows bundle for EPANET Auto-Sizer.")
    parser.add_argument("--no-zip", action="store_true", help="Skip creating dist/EPANET-AutoSizer.zip.")
    parser.add_argument("--dist", type=Path, default=PROJECT_ROOT / "dist", help="Folder that receives the application.")
    parser.add_argument("--installer", action="store_true", help="Also build EPANET-AutoSizer-Setup.exe (Inno Setup 6).")
    parser.add_argument("--installer-only", action="store_true", help="Build the installer from the existing application.")
    args = parser.parse_args(argv)
    dist_root = args.dist.resolve()
    if args.installer or args.installer_only:
        find_inno_setup()  # say so now, not after a long build
    if not args.installer_only:
        out = build_bundle(create_zip=not args.no_zip, dist_root=dist_root)
        print(f"Standalone bundle ready at: {out}")
    if args.installer or args.installer_only:
        print(f"Installer ready at: {build_installer(dist_root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
