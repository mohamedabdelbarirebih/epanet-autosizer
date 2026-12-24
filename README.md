<div align="center">

# EPANET Auto-Sizer

**Automatically chooses the diameter (DN) and pressure class (PN) of every pipe in an EPANET 2.2 drinking-water network.**

[![Latest release](https://img.shields.io/github/v/release/mohamedabdelbarirebih/epanet-autosizer?label=release)](https://github.com/mohamedabdelbarirebih/epanet-autosizer/releases/latest)
[![Tests](https://github.com/mohamedabdelbarirebih/epanet-autosizer/actions/workflows/tests.yml/badge.svg)](https://github.com/mohamedabdelbarirebih/epanet-autosizer/actions/workflows/tests.yml)
[![Licence](https://img.shields.io/github/license/mohamedabdelbarirebih/epanet-autosizer)](LICENSE)
![Windows 10/11 64-bit](https://img.shields.io/badge/Windows-10%2F11%2064--bit-0078D6)

<h3><a href="https://github.com/mohamedabdelbarirebih/epanet-autosizer/releases/latest/download/EPANET-AutoSizer-Setup.exe">Download for Windows (EPANET-AutoSizer-Setup.exe)</a></h3>

<p>
  <a href="docs/USER_GUIDE.md">English User Guide</a> ·
  <a href="EPANET_AutoSizer_Beginner_Guide.pdf">English Guide (PDF)</a> ·
  <a href="docs/GUIDE_UTILISATEUR.md">Guide utilisateur (FR)</a> ·
  <a href="EPANET_AutoSizer_Guide_Debutant_FR.pdf">Guide FR (PDF)</a>
</p>

<img src="docs/images/map_en.png" alt="Result window showing the map of the sized example network with thicker pipes leaving the reservoir and thinner pipes reaching far junctions" width="700">

</div>

---

## What it does

- Reads `.net` and `.inp` drinking-water networks drawn in **EPANET 2.2** and checks them in plain words before sizing.
- Picks a commercial **DN** (diameter) and **PN** (pressure class) for every pipe from a built-in catalogue of 271 PE100 pipes, or from your own CSV file.
- Checks minimum pressure, maximum velocity, smallest DN, and optional **fire flow** at chosen hydrants.
- Simulates the sized result again with the **EPANET 2.2 engine** to verify every rule at every hour.
- Works in **English and French**, on **Windows 10/11 (64-bit)**, with a floating **Auto-Size** / **Dimensionner** button beside EPANET (`Ctrl+Shift+S`).
- Saves to a new `<name>_sized.inp` file and never changes your original network.

## How it works, in 3 steps

### 1. Network

Open a `.net` or `.inp` file; the tool checks it and explains in plain words anything you must fix in EPANET first.

<img src="docs/images/network_en.png" alt="Network step showing the opened network summary, checks, and Next button" width="700">

### 2. Rules

Choose a ready-made preset (**Town**, **Village**, or **Town + fire**), adjust minimum pressure, maximum velocity, or smallest DN, and see immediately what pressure your source can give.

<img src="docs/images/rules_en.png" alt="Rules step with numbered markers for presets, limits, source pressure check, fire check, and Size the pipes button" width="700">

### 3. Result

Read the clear verdict, key figures, pipe table, lengths by diameter, and interactive map, then save and open `<name>_sized.inp` in EPANET.

<img src="docs/images/result_en.png" alt="Result step showing the verdict, main figures, tabs, and Save and open in EPANET button" width="700">

## Install

1. Download `EPANET-AutoSizer-Setup.exe` **only** from this repository's [Releases page](https://github.com/mohamedabdelbarirebih/epanet-autosizer/releases/latest).
2. Double-click the installer. It does not need an administrator password. Because the program is not digitally signed, Windows may show a blue **"Windows protected your PC"** message: click **More info**, then **Run anyway**.
3. Choose English or French, keep **Start with Windows** ticked to show the button beside EPANET, and click **Next**, **Install**, then **Finish**.
4. Open a network in **EPANET 2.2** (needed to draw networks — download it from the [US EPA EPANET page](https://www.epa.gov/water-research/epanet)), save it, and click **Auto-Size** (or press `Ctrl+Shift+S`).

A portable version without an installer (`EPANET-AutoSizer.zip`) is also available on the Releases page.

## When a rule cannot be met

When no pipe size can meet your limits, the tool shows the nearest solution, explains the reason, and often offers a button to try again with a possible value. Do not build from a red result.

<img src="docs/images/red_result_en.png" alt="Red result explaining that junctions stay below 60 m because the source is too low, with a button to try again with 41 m" width="700">

## Studio in the browser

The same three steps are also available in a local browser interface powered by Streamlit, where you can explore interactive maps and download the built-in catalogue as a CSV model.

<img src="docs/images/studio_en.png" alt="EPANET Auto-Sizer Studio interface running in a web browser" width="700">

## Limits

- It sizes **pipes only**. Pumps, tanks, and valves stay as you drew them.
- It does **not** calculate water hammer (transient pressures).
- It has **no prices**: among designs that respect the rules, it looks for the smallest pipes.
- A **qualified engineer** must review the design before anything is bought or built.

### What it promises, and what it does not

- A design is shown as good only when EPANET itself simulated it and every rule is met at every hour.
- When a rule cannot be met, the nearest solution is shown with the reason and a way out.
- The original file is never changed, and an existing file is kept as `.bak`.
- It sizes pipes only. Pumps, tanks and valves stay as you made them, and it does not calculate water hammer.
- There are no prices: among the designs that respect the rules, it looks for the smallest pipes.

## For developers

### Start from the source code

Install dependencies with [`uv`](https://docs.astral.sh/uv/):

```powershell
uv sync
```

Then run any of the interfaces:

```powershell
# Floating button in EPANET (and Ctrl+Shift+S), started with Windows
.\.venv\Scripts\python.exe install_plugin.py

# Window
.\.venv\Scripts\python.exe plugin_gui.py --input network.inp

# Studio in the browser
.\.venv\Scripts\python.exe -m streamlit run app.py

# Command line
.\.venv\Scripts\python.exe autosize.py --input network.inp --output network_sized.inp --pmin 20 --vmax 1.5
```

### Own catalogue

A CSV file with the columns `dn_mm`, `pn` or `pn_bar`, `inner_diameter_mm`, and optionally `roughness_hw` and
`roughness_dw_mm`. The Studio can download the built-in catalogue as a model.

### Files

| File | Role |
| --- | --- |
| `engine/project.py` | open, check and save files |
| `engine/hydraulics.py`, `engine/probe.py` | direct use of the EPANET 2.2 library, protected by a child process |
| `engine/checks.py`, `engine/messages.py` | findings, in both languages |
| `engine/sizer.py`, `engine/report.py` | search for the pipes, and result |
| `engine/view.py`, `engine/job.py`, `engine/plotter.py`, `engine/i18n.py` | shared by the two interfaces |
| `plugin_gui.py`, `app.py`, `epanet_companion.py`, `autosize.py` | window, Studio, floating button, command line |

### Tests and building the installer

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe build_dist.py --installer   # dist\EPANET-AutoSizer-Setup.exe and the ZIP
```

Give `EPANET-AutoSizer-Setup.exe` to users: it installs without administrator rights, and running a newer one updates
the tool. It is built with Inno Setup 6 (`winget install JRSoftware.InnoSetup`) from `installer/setup.iss`.
For a new version, change `version` in `pyproject.toml` first.

## En français

**EPANET Auto-Sizer** choisit automatiquement le diamètre (DN) et la classe de pression (PN) des conduites d’un réseau d’eau potable dessiné dans EPANET 2.2, puis vérifie le résultat avec le moteur EPANET. Interface complète en français et en anglais pour Windows 10/11 (64 bits).

- [Télécharger EPANET-AutoSizer-Setup.exe](https://github.com/mohamedabdelbarirebih/epanet-autosizer/releases/latest/download/EPANET-AutoSizer-Setup.exe)
- [Guide utilisateur complet (Markdown)](docs/GUIDE_UTILISATEUR.md)
- [Guide du débutant (PDF)](EPANET_AutoSizer_Guide_Debutant_FR.pdf)

## Author

**Mohamed Abdelbari Rebih** · [mohamedabdelbarirebih@gmail.com](mailto:mohamedabdelbarirebih@gmail.com) ·
[LinkedIn](https://www.linkedin.com/in/mohamedabdelbarirebih)

The name and contacts shown in the program are in `engine/about.py`.

## Licence and thanks

Released under the [MIT License](LICENSE). Third-party components and licences are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Thanks to **EPANET** (U.S. EPA) and **WNTR** (Sandia National Laboratories).

This is an independent project. It is not made or approved by the US EPA.
