"""Opening any file gives a network or a clear reason; saving never loses the user's work."""

from __future__ import annotations

import random
import struct
from pathlib import Path

import pytest

from engine import view
from engine.checks import check_project, is_blocked
from engine.probe import ProbeResult
from engine.project import ProjectError, load_project, model_to_inp, open_network, project_from_model, save_result
from engine.sample_network import create_sample_network
from engine.sizer import SizingConfig, auto_size_network
from networks import CATALOG, tank_network

SAMPLE = model_to_inp(create_sample_network())


def refused(raw: bytes, name: str = "x.inp") -> str:
    with pytest.raises(ProjectError) as caught:
        open_network(raw, name)
    issue = caught.value.issue
    for lang in ("en", "fr"):
        assert issue.title(lang).strip() and issue.advice(lang).strip() and "{" not in issue.text(lang)
    return issue.code


def sized(project):
    return auto_size_network(project.wn, CATALOG, SizingConfig(time_limit_s=2), inp=project.inp)


# -- opening ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw,code",
    [
        (b"", "file_empty"), (b"\0\0\r\n", "file_empty"), (b"hello", "file_not_epanet"), (bytes(range(256)) * 20, "file_not_epanet"),
        (b"[TITLE]\n[SUBCATCHMENTS]\n[JUNCTIONS]\n", "file_swmm"), (b"\x06\x09<EPANET2>\x04\x01", "file_net_damaged"),
    ],
)
def test_unusable_files_are_explained(raw: bytes, code: str) -> None:
    assert refused(raw) == code


def test_missing_file_and_folder(tmp_path: Path) -> None:
    for path in (tmp_path / "gone.inp", tmp_path):
        with pytest.raises(ProjectError) as caught:
            load_project(path)
        assert caught.value.issue.code in ("file_missing", "file_unreadable")


def test_wrong_line_is_quoted() -> None:
    raw = SAMPLE.replace(b"[PIPES]", b"[PIPES]\n BAD J1 NOWHERE 100 100 100 0 Open", 1)
    with pytest.raises(ProjectError) as caught:
        open_network(raw, "x.inp")
    assert "NOWHERE" in caught.value.issue.text("en")


@pytest.mark.parametrize("encoding,newline", [("utf-8", "\n"), ("utf-8-sig", "\r\n"), ("cp1252", "\r\n"), ("cp1252", "\r")])
def test_accents_and_line_ends(tmp_path: Path, encoding: str, newline: str) -> None:
    text = SAMPLE.decode().replace("[JUNCTIONS]", "; réseau été\n[JUNCTIONS]", 1)
    path = tmp_path / "Réseau n°1 été.inp"
    path.write_bytes("\n".join(text.splitlines()).replace("\n", newline).encode(encoding))
    project = load_project(path)
    assert len(project.wn.pipe_name_list) == 11
    saved = save_result(project, sized(project), tmp_path / project.default_save_name())
    assert saved.verified and "été".encode(encoding.replace("-sig", "")) in saved.path.read_bytes()


def test_library_crash_ends_the_child_only(monkeypatch) -> None:
    for status, code in (("crashed", "epanet_crash"), ("timeout", "epanet_timeout")):
        monkeypatch.setattr("engine.project.probe_network", lambda _inp, s=status: ProbeResult(s))
        assert refused(SAMPLE) == code


def test_blocked_networks_say_why() -> None:
    wn = create_sample_network()
    wn.add_junction("ALONE", 0.001, elevation=5)
    checks = check_project(project_from_model(wn))
    assert is_blocked(checks) and any(i.code == "island" and "ALONE" in i.text("fr") for i in checks)
    wn = create_sample_network()
    for name in wn.junction_name_list:
        wn.get_node(name).demand_timeseries_list[0].base_value = 0
    assert "no_demand" in {i.code for i in check_project(project_from_model(wn))}


@pytest.mark.parametrize("seed", range(6))
def test_damaged_files_never_stop_the_tool(seed: int) -> None:
    """Random damage to a real file: either it still opens and can be sized, or the reason is given."""
    rng = random.Random(seed)
    lines = model_to_inp(tank_network(6)).decode().splitlines()
    for _ in range(4):
        changed = list(lines)
        for _ in range(rng.randint(1, 3)):
            i = rng.randrange(len(changed))
            fields = changed[i].split()
            action = rng.randrange(5)
            if action == 0:
                del changed[i]
            elif action == 1:
                changed.insert(i, changed[rng.randrange(len(changed))])
            elif action == 2 and fields:
                fields[rng.randrange(len(fields))] = rng.choice(["-1", "0", "1e30", "abc", "nan", ";", "*", "A"])
                changed[i] = " ".join(fields)
            elif action == 3:
                changed = changed[: i + 1]
            else:
                changed[i] = "".join(rng.sample(changed[i], len(changed[i])))
        try:
            project = open_network("\n".join(changed).encode(), "damaged.inp")
            if not is_blocked(check_project(project)):
                result = auto_size_network(project.wn, CATALOG, SizingConfig(time_limit_s=0.5), inp=project.inp)
                view.verdict(result, "fr"), view.tiles(result, SizingConfig(), "fr"), view.pipe_table(result, "fr")
        except Exception as exc:
            assert "unexpected" not in {i.code for i in view.explain(exc)}, "\n".join(changed)


def test_trial_that_epanet_cannot_finish_is_only_a_bad_trial(monkeypatch) -> None:
    """Some sizes make a tank or a pump oscillate without end; other sizes are still good."""
    from engine.hydraulics import TOO_MANY_STEPS, EpanetError, EpanetSession

    project = project_from_model(create_sample_network())
    run, sizes = EpanetSession.run, {}
    set_pipe = EpanetSession.set_pipe

    def spy(self, link, diameter, roughness):
        sizes[link] = diameter
        set_pipe(self, link, diameter, roughness)

    def fragile(self, fire=None):
        if any(d > 0.25 for d in sizes.values()):
            raise EpanetError(0, [TOO_MANY_STEPS])
        return run(self, fire)

    monkeypatch.setattr(EpanetSession, "set_pipe", spy)
    monkeypatch.setattr(EpanetSession, "run", fragile)
    result = sized(project)
    assert result.feasible and result.pipe_report["new_inner_mm"].max() <= 250
    assert view.explain(EpanetError(0, [TOO_MANY_STEPS]))[0].code == "epanet_timeout"


def test_two_calculations_at_the_same_time() -> None:
    from concurrent.futures import ThreadPoolExecutor

    networks = [create_sample_network(), tank_network(24)] * 2
    alone = [auto_size_network(wn, CATALOG, SizingConfig(optimize=False)).pipe_report["pipe_spec"].tolist() for wn in networks]
    with ThreadPoolExecutor(4) as pool:
        together = list(pool.map(lambda wn: auto_size_network(wn, CATALOG, SizingConfig(optimize=False)), networks))
    assert [r.pipe_report["pipe_spec"].tolist() for r in together] == alone


# -- saving ----------------------------------------------------------------------------------
def test_original_is_kept_and_backups_are_never_overwritten(tmp_path: Path) -> None:
    source = tmp_path / "network.inp"
    source.write_bytes(SAMPLE)
    project = load_project(source)
    result = sized(project)
    target = tmp_path / project.default_save_name()
    assert target.name == "network_sized.inp"
    target.write_bytes(b"EARLIER WORK")
    reports = [save_result(project, result, target) for _ in range(3)]
    assert [r.backup.name for r in reports] == [f"network_sized.inp.bak{n}" for n in ("", ".1", ".2")]
    assert reports[0].backup.read_bytes() == b"EARLIER WORK"
    assert source.read_bytes() == SAMPLE
    assert all(r.verified for r in reports)


def test_only_the_pipes_change_in_the_saved_file(tmp_path: Path) -> None:
    raw = model_to_inp(tank_network(24)).replace(b"[PIPES]", b"; my own remark\n[PIPES]", 1)
    project = open_network(raw, "x.inp")
    saved = save_result(project, sized(project), tmp_path / "y.inp").path.read_text()
    assert "; my own remark" in saved

    def rest(text: str) -> list[str]:
        out, section = [], ""
        for line in text.splitlines():
            section = line.strip().upper() if line.strip().startswith("[") else section
            if section not in ("[PIPES]", "[TAGS]") and line.strip():
                out.append(line.strip())
        return out

    assert rest(saved) == rest(raw.decode())


def test_saved_file_that_differs_is_not_called_good(tmp_path: Path, monkeypatch) -> None:
    project = project_from_model(create_sample_network())
    result = sized(project)
    monkeypatch.setattr("engine.project.sized_inp", lambda *_: SAMPLE)
    saved = save_result(project, result, tmp_path / "z.inp")
    assert not saved.verified and saved.issue is not None and saved.issue.code == "save_mismatch"


def test_saving_where_it_is_forbidden_is_explained(tmp_path: Path) -> None:
    project = project_from_model(create_sample_network())
    result = sized(project)
    (tmp_path / "busy.inp").mkdir()
    with pytest.raises(Exception) as caught:
        save_result(project, result, tmp_path / "busy.inp")
    assert view.explain(caught.value)[0].code == "save_denied"
    assert save_result(project, result, tmp_path / "new folder" / "a.inp").verified


# -- .net files ------------------------------------------------------------------------------
def _net_file() -> bytes:
    buf = bytearray()

    def text(value: str) -> None:
        raw = value.encode("cp1252")
        buf.extend(bytes([6, len(raw)]) + raw)

    def whole(value: int) -> None:
        buf.extend(b"\x04" + struct.pack("<i", value))

    def real(value: float) -> None:
        buf.extend(b"\x0f" + struct.pack("<d", value))

    def array(items: list[str]) -> None:
        whole(len(items))
        for item in items:
            text(item)

    def no_lines() -> None:
        buf.extend(b"\x01\x00")

    text("<EPANET2>")
    for value in (20201, 2, 1, 0, 2, 0, 0, 0, 0, 0, 0):
        whole(value)
    text("Test")
    no_lines()
    options = [""] * 45
    options[0], options[1], options[23] = "LPS", "H-W", "0:00"
    array(options)
    buf.append(8)
    whole(0), whole(0)
    whole(2)
    for name, x, elevation, demand in (("J1", 200.0, "20", "5"), ("J2", 500.0, "15", "6")):
        text(name), real(x), real(100.0)
        array(["", "", elevation, demand, *[""] * 7])
        no_lines()
    whole(1)
    text("R1"), real(0.0), real(100.0), array(["", "", "60", *[""] * 5])
    whole(0)
    whole(2)
    text("P1"), text("R1"), text("J1"), whole(2)
    for value in (60.0, 140.0, 140.0, 140.0):
        real(value)
    array(["", "", "250", "100", "150", "0", "Open", "", ""])
    text("P2"), text("J1"), text("J2"), whole(0)
    array(["", "", "300", "100", "150", "0", "Open", "", ""])
    whole(0), whole(0), no_lines(), no_lines()
    return bytes(buf)


def test_net_file_opens_sizes_and_saves_as_inp(tmp_path: Path) -> None:
    source = tmp_path / "project.net"
    source.write_bytes(_net_file())
    project = load_project(source)
    assert project.was_net and set(project.wn.pipe_name_list) == {"P1", "P2"}
    assert len(project.wn.get_link("P1").vertices) == 2
    result = sized(project)
    assert result.feasible
    assert save_result(project, result, tmp_path / project.default_save_name()).verified
    assert source.read_bytes() == _net_file()


def test_cut_net_file_is_explained() -> None:
    raw = _net_file()
    for end in range(20, len(raw), 60):
        assert refused(raw[:end], "x.net") in ("file_net_damaged", "file_not_epanet", "epanet_line_error", "epanet_refused", "no_nodes", "no_source")
