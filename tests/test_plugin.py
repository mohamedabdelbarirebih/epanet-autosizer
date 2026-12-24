"""What surrounds the calculation: EPANET's open file, texts, rules typed, start-up, command line."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

from engine import view
from engine.epanet_launcher import (
    extract_title_filename,
    file_epanet_was_started_with,
    file_in_command,
    read_epanet_mru,
    resolve_active_epanet_file,
)
from engine.messages import Issue
from engine.project import load_project, project_from_model
from engine.sample_network import create_sample_network
from engine.sizer import SizingConfig, auto_size_network
from networks import CATALOG, size, tank_network

ROOT = Path(__file__).resolve().parents[1]


# -- file open in EPANET ---------------------------------------------------------------------
def test_file_name_in_the_title() -> None:
    assert extract_title_filename("EPANET 2.2 - My_Network.net") == "My_Network.net"
    assert extract_title_filename("EPANET 2.2 - [Reseau_AEP.inp]") == "Reseau_AEP.inp"
    assert extract_title_filename("EPANET 2.2 - *my_net.inp") == "my_net.inp"
    assert extract_title_filename("EPANET 2.2") is None
    assert extract_title_filename("EPANET 2.2 - Unnamed") is None


def test_file_opened_by_double_click_is_found(tmp_path: Path) -> None:
    """EPANET adds a file to its recent list only when it closes."""
    net = tmp_path / "Réseau été.inp"
    net.write_text("")
    none = tmp_path / "no.ini"
    for exe in ('"C:\\Program Files (x86)\\EPANET 2.2\\Epanet2w.exe"', "C:\\Program Files (x86)\\EPANET 2.2\\Epanet2w.EXE"):
        assert file_in_command(f'{exe} "{net}"') == net
        assert file_in_command(f"{exe} {net}") == net
        assert file_in_command(exe) is None
        assert file_in_command(f'{exe} "{tmp_path / "missing.inp"}"') is None
    assert resolve_active_epanet_file("EPANET 2.2 - Réseau été.inp", ini_path=none, started_with=net) == net
    assert resolve_active_epanet_file("EPANET 2.2 - Other.inp", ini_path=none, started_with=net) is None
    assert file_epanet_was_started_with(0) is None


def test_file_open_in_epanet_is_found_and_never_replaced_by_another(tmp_path: Path) -> None:
    a, b, c = tmp_path / "Reseau_A.net", tmp_path / "Reseau_B.inp", tmp_path / "InDataDir.inp"
    for path in (a, b, c):
        path.write_text("", encoding="utf-8")
    ini = tmp_path / "epanet2.ini"
    ini.write_text(f"[Directories]\nDataDir={tmp_path}\n[MRU]\n0={a}\n1={b}\n", encoding="utf-8")
    assert read_epanet_mru(ini) == ([a, b], tmp_path)
    assert resolve_active_epanet_file("EPANET 2.2 - Reseau_B.inp", ini_path=ini) == b
    assert resolve_active_epanet_file("EPANET 2.2 - Reseau_A", ini_path=ini) == a
    assert resolve_active_epanet_file("EPANET 2.2 - InDataDir.inp", ini_path=ini) == c
    assert resolve_active_epanet_file("EPANET 2.2", ini_path=ini) == a
    assert resolve_active_epanet_file("EPANET 2.2 - Unknown.net", ini_path=ini) is None
    assert resolve_active_epanet_file("EPANET 2.2 - Unknown.net", ini_path=tmp_path / "none.ini") is None


# -- texts -----------------------------------------------------------------------------------
def test_every_text_exists_in_both_languages(tmp_path: Path) -> None:
    from engine.i18n import TEXTS, get_language, set_language, t

    for key, (english, french) in TEXTS.items():
        assert english.strip() and french.strip(), key
        fields = [set(re.findall(r"{(\w+)", text)) for text in (english, french)]
        assert fields[0] == fields[1], key
        assert english.count("|") == french.count("|"), key
    settings = tmp_path / "settings.json"
    assert get_language(settings) == "en"
    assert set_language("fr", settings) == "fr" and get_language(settings) == "fr"
    settings.write_text("{broken", encoding="utf-8")
    assert get_language(settings) == "en"
    assert (t("companion_btn", "en"), t("companion_btn", "fr")) == ("Auto-Size", "Dimensionner")


def test_every_text_asked_by_the_code_exists() -> None:
    from engine.i18n import TEXTS

    for path in [*ROOT.glob("*.py"), *(ROOT / "engine").glob("*.py")]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("t", "plural") and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant):
                    assert first.value in TEXTS, f"{path.name}: {first.value}"


def test_there_is_no_price_left() -> None:
    from engine.i18n import TEXTS

    words = re.compile(r"\b(cost|price|budget|coût|prix)\b", re.IGNORECASE)
    assert not [key for key, texts in TEXTS.items() if words.search(" ".join(texts))]
    result = size(create_sample_network(), optimize=False)
    assert not [c for c in [*result.pipe_report, *result.node_report] if "cost" in c]
    for issue in result.issues:
        assert not words.search(issue.text("en") + issue.text("fr"))


# -- rules typed by the user -----------------------------------------------------------------
@pytest.mark.parametrize("typed,number", [("20", 20), (" 1,5 ", 1.5), ("1.5 m/s", 1.5), ("20m", 20), ("", None), ("abc", None), ("nan", None), ("1e999", None), (None, None), (3, 3)])
def test_numbers_as_people_type_them(typed, number) -> None:
    assert view.parse_number(typed) == number


@pytest.mark.parametrize("name", list(view.PRESETS))
def test_presets_can_be_used_as_they_are(name: str) -> None:
    project = project_from_model(tank_network(24))
    rules = view.Rules.preset(name)
    assert rules.matching_preset() == name
    if rules.fire:
        rules.hydrants = set(view.suggest_hydrants(project))
    config, errors, problems = view.read_rules(rules, project, "fr")
    assert config is not None and not errors and not problems
    assert (config.pn_safety_factor, config.pn_margin_bar, config.min_pn_bar) == (1.0, 0.0, 4.0)  # catalogue only


def test_wrong_rules_are_explained_field_by_field() -> None:
    project = project_from_model(create_sample_network())
    rules = view.Rules.preset("standard")
    rules.numbers |= {"p_min": "abc", "v_max": "900"}
    config, errors, _ = view.read_rules(rules, project, "en")
    assert config is None and set(errors) == {"p_min", "v_max"}
    rules = view.Rules.preset("fire")
    config, errors, problems = view.read_rules(rules, project, "en")
    assert config is None and [p.code for p in problems] == ["fire_no_hydrant"]


def test_tables_and_figures_in_both_languages() -> None:
    result = size(tank_network(24), fire_flow_nodes={"C"}, fire_flow_ls=5, optimize=False)
    for lang in ("en", "fr"):
        for table in (view.pipe_table(result, lang), view.node_table(result, lang), view.length_table(result, lang)):
            assert len(table) and table.columns.is_unique
            assert view.csv_bytes(table, lang).startswith(b"\xef\xbb\xbf")
        assert all(tile.value and tile.label for tile in view.tiles(result, SizingConfig(), lang))
    lengths = view.length_table(result, "en")["Length (m)"].sum()
    assert lengths == pytest.approx(result.pipe_report["length_m"].sum(), abs=0.5)


def test_unexpected_error_is_logged_and_explained(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("APPDATA", str(tmp_path))
    issue, = view.explain(RuntimeError("strange"))
    assert issue.code == "unexpected" and str(tmp_path) in issue.text("en")
    assert "strange" in view.log_path().read_text(encoding="utf-8")
    assert view.explain(MemoryError())[0].code == "out_of_memory"


def test_every_message_can_be_written() -> None:
    from engine import messages

    values = {"n": 2, "name": "x", "nodes": "A", "reason": "r"}
    for lang in ("en", "fr"):
        for code in ("no_source", "no_pipes", "file_missing"):
            assert Issue(code, messages.BLOCKER, values).text(lang)


def test_map_in_every_mode() -> None:
    from engine.plotter import CHOICES, network_figure

    project = project_from_model(tank_network(24))
    result = auto_size_network(project.wn, CATALOG, SizingConfig(optimize=False), inp=project.inp)
    for show in CHOICES:
        for dark in (False, True):
            figure = network_figure(project, result, "fr", show=show, names=True, dark=dark)
            assert figure.layout.yaxis.scaleanchor or figure.layout.xaxis.scaleanchor == "y"
            assert len(figure.data) >= 5


# -- start-up, companion, command line -------------------------------------------------------
def test_startup_registry_round_trip() -> None:
    if sys.platform != "win32":
        pytest.skip("Windows only")
    import winreg

    from engine.startup import build_startup_command, get_startup_command, install_startup, is_startup_installed, uninstall_startup

    assert "epanet_companion.py" in build_startup_command()
    place = {"reg_key_path": r"Software\EPANETAutoSizerTestTmp", "value_name": "TestCompanionEntry"}
    try:
        assert not is_startup_installed(**place)
        installed = install_startup('"C:\\test\\pythonw.exe" "C:\\test\\epanet_companion.py"', **place)
        assert get_startup_command(**place) == installed
        assert uninstall_startup(**place) is True
        assert not is_startup_installed(**place)
    finally:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, place["reg_key_path"])
        except OSError:
            pass


def test_only_one_companion_at_a_time() -> None:
    from epanet_companion import acquire_single_instance_mutex, build_cli_parser, release_single_instance_mutex

    args = build_cli_parser().parse_args(["--studio", "--input", "demo.inp"])
    assert args.studio and not args.gui and args.input == "demo.inp"
    first = acquire_single_instance_mutex("Local\\EpanetAutoSizerUnitTestMutex")
    assert first is not None
    try:
        assert acquire_single_instance_mutex("Local\\EpanetAutoSizerUnitTestMutex") is None
    finally:
        release_single_instance_mutex(first)


@pytest.mark.parametrize("script", ["epanet_companion.py", "plugin_gui.py", "engine/probe.py"])
def test_child_process_answers(script: str, tmp_path: Path) -> None:
    from engine.project import model_to_inp

    source, answer = tmp_path / "a.inp", tmp_path / "a.json"
    source.write_bytes(model_to_inp(create_sample_network()))
    subprocess.run([sys.executable, str(ROOT / script), "--probe", str(source), str(answer)], timeout=60, check=True)
    assert '"ok"' in answer.read_text()


def test_command_line(tmp_path: Path, capsys) -> None:
    import autosize

    out = tmp_path / "new folder" / "s.inp"
    assert autosize.main(["--sample", "-o", str(out), "--report", str(tmp_path / "r.csv"), "--lang", "fr"]) == 0
    assert len(load_project(out).wn.pipe_name_list) == 11 and (tmp_path / "r.csv").exists()
    assert autosize.main(["-i", str(out), "-o", str(out), "--pmin", "45", "--time-limit", "1"]) == 2
    assert out.with_name("s.inp.bak").exists()
    for wrong in (["-i", "gone.inp"], ["--sample", "-c", "gone.csv"], ["--sample", "--fixed-pipes", "NOPE"], ["--sample", "--fire-nodes", "NOPE"], ["--sample", "--vmax", "0"]):
        assert autosize.main([*wrong, "-o", str(tmp_path / "never.inp")]) == 1
    assert not (tmp_path / "never.inp").exists()
    assert "Traceback" not in capsys.readouterr().err
