# Changelog

All notable changes to EPANET Auto-Sizer are documented in this file.

## 1.0.0 — 2026-12-24

First public release of EPANET Auto-Sizer for Windows 10/11 (64-bit).

### Highlights

- **Three-step workflow (English & French):** Network check, Rules selection, and verified Result.
- **EPANET 2.2 integration:** Reads `.net` and `.inp` files, checks the network before sizing, and simulates the sized result again with the EPANET 2.2 engine in a protected child process.
- **Floating companion button:** Compact **Auto-Size** / **Dimensionner** button beside EPANET 2.2 (with `Ctrl+Shift+S` shortcut) and optional automatic start with Windows.
- **Built-in presets and fire flow check:** Town, Village, and Town + fire presets, immediate source-pressure check, and hydrant selection.
- **Commercial pipe catalogue:** 271 PE100 pipes included, plus support for custom CSV catalogues (`dn_mm`, `pn`/`pn_bar`, `inner_diameter_mm`, optional roughness columns).
- **Results and exports:** Clear verdict, pipe and node tables, lengths by diameter, interactive network map, CSV downloads, and safe saving to `<name>_sized.inp` (never overwriting the original; existing output backed up as `.bak`).
- **Multiple interfaces:** Desktop window (`CustomTkinter`), browser Studio (`Streamlit`), floating EPANET companion, and command-line tool (`autosize.py`).
- **Windows distribution:** Standalone installer (`EPANET-AutoSizer-Setup.exe`, no administrator rights required) and portable archive (`EPANET-AutoSizer.zip`), plus beginner guides in English and French (Markdown and PDF).
