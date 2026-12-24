"""A dangerous design is never shown as good: pressure class, tanks, fires, dry junctions."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from engine.hydraulics import EpanetSession, Fire
from engine.project import model_to_inp, release_tank_reserve
from engine.sample_network import create_sample_network
from engine.sizer import SizingConfig, SizingError, static_pressures
from networks import codes, empty_network, gravity_line, independent_run, lowest, size, tank_network

BAR = 10.197


# -- pressure class --------------------------------------------------------------------------
def test_pn_covers_the_pressure_without_demand() -> None:
    result = size(create_sample_network())
    static = static_pressures(result.wn)
    assert result.feasible
    for row in result.pipe_report.itertuples():
        assert float(row.new_pn[2:]) >= max(static[row.start_node], static[row.end_node]) / BAR - 1e-6
    assert "pn_static_off" in codes(size(create_sample_network(), check_static_pressure_for_pn=False))


def test_static_pressure_uses_the_highest_sources() -> None:
    wn = gravity_line(50.0, [("A", 0.01, 0.0)])
    wn.add_pattern("H", [1.0, 1.3])
    wn.get_node("R").head_pattern_name = "H"
    assert static_pressures(wn)["A"] == pytest.approx(65.0, abs=0.01)
    wn = empty_network()
    wn.add_tank("T", 50, init_level=1, min_level=0, max_level=6, diameter=10)
    wn.add_junction("A", 0.01, elevation=0)
    wn.add_pipe("P", "T", "A", 300, 0.1, 150)
    assert static_pressures(wn)["A"] == pytest.approx(56.0, abs=0.01)
    assert wn.get_node("T").init_level == 1


def test_pump_known_only_by_its_power_does_not_give_absurd_pn() -> None:
    wn = tank_network(24)
    wn.remove_link("PU")
    wn.add_pump("PU", "S", "D", "POWER", 15000.0)
    assert static_pressures(wn).max() < 100
    assert "pump_power_only" in codes(size(wn))


def test_high_pressure_is_said() -> None:
    result = size(gravity_line(100.0, [("A", 0.01, 20.0)], 3000))
    assert result.max_pressure_m == pytest.approx(80.0, abs=0.01)
    assert result.node_report["pressure_status"].tolist() == ["HIGH_P"]


@pytest.mark.parametrize("tag,ok", [("DN110_PN10", True), ("DN110_PN4", False)])
def test_pn_of_a_kept_pipe_is_read_from_its_tag(tag: str, ok: bool) -> None:
    wn = create_sample_network()
    wn.get_link("P11").tag = tag
    assert size(wn, fixed_pipes={"P11"}).pn_feasible is ok


def test_kept_pipe_counts_in_the_verdict() -> None:
    wn = create_sample_network()
    wn.get_link("P11").diameter = 0.05
    result = size(wn, fixed_pipes={"P11"}, p_min=15)
    assert not result.feasible and not result.velocity_feasible and result.max_velocity_ms > 2
    assert {"high_velocity_fixed", "pn_unknown"} <= codes(result)
    assert result.wn.get_link("P11").diameter == 0.05


# -- junctions -------------------------------------------------------------------------------
def test_summit_above_the_source_is_not_accepted_nor_oversized() -> None:
    result = size(gravity_line(100.0, [("SUMMIT", 0.0, 104.0), ("TOWN", 0.01, 40.0)]))
    assert not result.feasible and "summit_unreachable" in codes(result)
    assert result.node_report.set_index("node_id").loc["SUMMIT", "pressure_status"] == "NEG_P"
    assert result.pipe_report["new_dn_mm"].max() <= 125


def test_summit_that_can_be_supplied_is_supplied() -> None:
    result = size(gravity_line(100.0, [("SUMMIT", 0.0, 95.0), ("TOWN", 0.01, 40.0)]))
    assert result.feasible
    assert result.node_report.set_index("node_id").loc["SUMMIT", "min_pressure_m"] >= 0


def test_pump_suction_does_not_block() -> None:
    result = size(tank_network())
    assert result.feasible
    assert result.node_report.set_index("node_id").loc["S", "enforced"] == False  # noqa: E712


def test_pressure_dependent_demand_cannot_hide_thirsty_users() -> None:
    wn = gravity_line(60.0, [("A", 0.01, 20.0), ("HIGH", 0.005, 62.0)])
    wn.options.hydraulic.demand_model = "PDA"
    wn.options.hydraulic.required_pressure = 20.0
    result = size(wn)
    assert not result.feasible
    assert bool(result.node_report.set_index("node_id").loc["HIGH", "enforced"])


def test_junction_behind_a_closed_pipe_is_reported_dry() -> None:
    wn = gravity_line(80.0, [("A", 0.005, 20.0), ("B", 0.005, 20.0)])
    wn.get_link("P2").initial_status = "CLOSED"
    result = size(wn)
    assert not result.feasible and "no_water" in codes(result)


# -- tanks -----------------------------------------------------------------------------------
def test_tank_is_not_left_to_run_down() -> None:
    result = size(tank_network(96))
    assert result.feasible
    level = independent_run(result.wn).node["pressure"]["T"]
    assert level.loc[72 * 3600 :].min() > 1.05  # above its minimum on the last day too


# -- fire ------------------------------------------------------------------------------------
def test_fire_at_a_hydrant_without_demand() -> None:
    wn = create_sample_network()
    wn.add_junction("HYD", 0.0, elevation=30.0)
    wn.add_pipe("PH", "J8", "HYD", 400, 0.1, 150)
    result = size(wn, fire_flow_nodes={"HYD"}, fire_flow_ls=17, v_max=5)
    assert result.feasible
    check = copy.deepcopy(result.wn)
    check.get_node("HYD").add_demand(0.017, None)
    left = float(lowest(independent_run(check), check.junction_name_list).min())
    assert left >= 10 - 0.02
    assert result.fire_min_pressure_m == pytest.approx(left, abs=0.02)
    normal = result.node_report.loc[result.node_report["enforced"], "min_pressure_m"].min()
    assert result.min_pressure_m == pytest.approx(normal, abs=0.01)


@pytest.mark.parametrize("pattern,multiplier", [(0.5, 1.0), (1.0, 2.0)])
def test_fire_flow_is_not_multiplied_by_the_patterns(pattern: float, multiplier: float) -> None:
    wn = create_sample_network()
    wn.add_pattern("1", [pattern])
    wn.options.hydraulic.pattern = "1"
    wn.options.hydraulic.demand_multiplier = multiplier
    with EpanetSession(model_to_inp(wn)) as session:
        node = session.node_index["J4"]
        base = session.run().demand[0, node]
        assert session.run(Fire("J4", 0.025, 0, 3600)).demand[0, node] - base == pytest.approx(0.025, abs=1e-5)
        assert session.run().demand[0, node] == pytest.approx(base, abs=1e-9)  # and it is removed afterwards


def test_fire_with_the_tank_reserve_matches_an_independent_simulation() -> None:
    """EPANET's own function to change a minimum volume adds the altitude of the tank as water."""
    wn = tank_network(24)
    start = 7 * 3600
    with EpanetSession(release_tank_reserve(model_to_inp(wn))) as session:
        mine = session.run(Fire("C", 0.017, start, 7200))
        tank, node = session.node_index["T"], session.node_index["C"]
    other = copy.deepcopy(wn)
    other.get_node("T").min_level = 0.0
    other.add_pattern("fire", [1.0 if start <= h * 3600 < start + 7200 else 0.0 for h in range(25)])
    other.get_node("C").add_demand(0.017, "fire")
    pressure = independent_run(other).node["pressure"]
    for i, time in enumerate(mine.times):
        if time in pressure.index:
            assert mine.pressure[i, tank] == pytest.approx(pressure.loc[time, "T"], abs=0.03)
            assert mine.pressure[i, node] == pytest.approx(pressure.loc[time, "C"], abs=0.05)


def test_reserve_keeps_the_rest_of_the_file() -> None:
    inp = model_to_inp(tank_network(24))
    released = release_tank_reserve(inp)
    changed = [(a, b) for a, b in zip(inp.decode().splitlines(), released.decode().splitlines()) if a.split() != b.split()]
    assert len(changed) == 1 and changed[0][0].split()[0] == "T"


def test_fires_are_all_judged_even_when_the_search_is_out_of_time(monkeypatch) -> None:
    """A search that stops early may find a worse design, but the verdict must still be true."""
    import engine.sizer as sizer
    from engine.report import _check_fires

    tested = []
    monkeypatch.setattr(sizer, "FIRE_ROUNDS_S", 0.0)
    monkeypatch.setattr("engine.report._check_fires", lambda s: tested.append(s) or _check_fires(s))
    result = size(tank_network(24), fire_flow_nodes={"C"}, fire_flow_ls=17, v_max=5, p_min=15, time_limit_s=0.0)
    assert len(tested) == 1
    assert result.feasible == (not {i.code for i in result.issues if i.severity in ("problem", "blocker")})


def test_fire_that_empties_the_tank_is_refused() -> None:
    result = size(tank_network(24, tank_diameter=5.0), fire_flow_nodes={"C"}, fire_flow_ls=30, v_max=5, p_min=15)
    assert not result.feasible
    assert {"fire_tank_empties", "fire_low_pressure"} & codes(result)


@pytest.mark.parametrize(
    "nodes,flow,code",
    [({"TYPO"}, 17, "fire_unknown_node"), (set(), 17, "fire_no_hydrant"), ({"J4"}, 0, "fire_no_flow")],
)
def test_half_described_fire_is_refused(nodes: set[str], flow: float, code: str) -> None:
    with pytest.raises(SizingError) as caught:
        size(create_sample_network(), fire_flow_nodes=nodes, fire_flow_ls=flow)
    assert code in {i.code for i in caught.value.issues}


def test_every_result_has_real_numbers() -> None:
    for wn in (create_sample_network(), tank_network(24)):
        result = size(wn, optimize=False)
        numbers = result.pipe_report.select_dtypes("number").to_numpy()
        assert np.isfinite(numbers).all()
    assert SizingConfig().fire_flow_ls == 0
