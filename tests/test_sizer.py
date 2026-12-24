"""The result respects the rules (checked with a second simulator), and is not oversized."""

from __future__ import annotations

import copy

import numpy as np
import pytest

from catalogs.presets import PipeSpec, dataframe_to_catalog, catalog_to_dataframe
from engine.hydraulics import EpanetSession
from engine.project import model_to_inp
from engine.sample_network import create_sample_network
from engine.sizer import (
    SizingCancelled, SizingConfig, SizingError, auto_size_network, critical_shares, highest_possible_pressure,
)
from networks import CATALOG, codes, empty_network, gravity_line, independent_run, lowest, size, tank_network


@pytest.mark.parametrize("build,p_min", [(create_sample_network, 25.0), (tank_network, 20.0)])
def test_rules_are_met_in_an_independent_simulation(build, p_min: float) -> None:
    result = size(build(), p_min=p_min, v_max=1.5)
    assert result.feasible, result.message
    again = independent_run(result.wn)
    users = result.node_report.loc[result.node_report["enforced"], "node_id"]
    assert lowest(again, users).min() >= p_min - 0.02
    assert float(again.link["velocity"][result.wn.pipe_name_list].max().max()) <= 1.5 + 0.01


def test_pn_follows_the_elevation() -> None:
    wn = gravity_line(160.0, [("HILL", 0.005, 120.0), ("MID", 0.005, 80.0), ("VALLEY", 0.005, 10.0)], 300)
    result = size(wn)
    pn = result.pipe_report.set_index("pipe_id")["new_pn"].str[2:].astype(float)
    assert result.feasible and result.pn_feasible
    assert pn["P1"] <= 6 and pn["P3"] == 16
    assert (result.pipe_report["pn_status"] == "OK").all()


def test_search_never_makes_the_network_larger() -> None:
    quick = size(create_sample_network(), p_min=30, optimize=False)
    full = size(create_sample_network(), p_min=30)
    assert quick.feasible and full.feasible
    assert full.network_size <= quick.network_size + 1e-6


def test_same_network_gives_the_same_pipes() -> None:
    first, second = (size(create_sample_network(), time_limit_s=30).pipe_report["pipe_spec"].tolist() for _ in range(2))
    assert first == second


def test_two_loop_benchmark_is_near_the_published_optimum() -> None:
    """Alperovits and Shamir: the published best costs 419,000. No price is used to choose, only to compare."""
    wn = empty_network()
    wn.add_reservoir("1", 210)
    nodes = {"2": (100, 150), "3": (100, 160), "4": (120, 155), "5": (270, 150), "6": (330, 165), "7": (200, 160)}
    for name, (demand_m3h, elevation) in nodes.items():
        wn.add_junction(name, demand_m3h / 3600, elevation=elevation)
    for i, (a, b) in enumerate(["12", "23", "24", "45", "46", "67", "35", "57"], 1):
        wn.add_pipe(str(i), a, b, 1000, 0.3, 130)
    published = {1: 2, 2: 5, 3: 8, 4: 11, 6: 16, 8: 23, 10: 32, 12: 50, 14: 60, 16: 90, 18: 130, 20: 170, 22: 300, 24: 550}
    catalog = [PipeSpec("PN100", 100.0, d * 25.4, d * 25.4, 130.0, 0.01) for d in published]
    result = auto_size_network(wn, catalog, SizingConfig(v_max=10, p_min=30, p_max=90, d_min_mm=16))
    assert result.feasible
    cost = sum(1000 * published[round(d / 25.4)] for d in result.pipe_report["new_dn_mm"])
    assert 419_000 <= cost <= 419_000 * 1.10


def test_large_looped_network_is_solved() -> None:
    n = 16  # 481 pipes
    wn = empty_network()
    wn.add_reservoir("R", 62)
    for i in range(n):
        for j in range(n):
            wn.add_junction(f"N{i}_{j}", 0.0004, elevation=10 + (i + j) * 0.3)
    wn.add_pipe("S", "R", "N0_0", 200, 0.1, 150)
    for i in range(n):
        for j in range(n):
            if i + 1 < n:
                wn.add_pipe(f"H{i}_{j}", f"N{i}_{j}", f"N{i + 1}_{j}", 120, 0.1, 150)
            if j + 1 < n:
                wn.add_pipe(f"V{i}_{j}", f"N{i}_{j}", f"N{i}_{j + 1}", 120, 0.1, 150)
    assert size(wn, p_min=25).feasible


def test_pressure_is_not_searched_in_unrelated_branches() -> None:
    wn = empty_network()
    wn.add_reservoir("R", 60)
    for i in range(3):
        wn.add_junction(f"LOW{i}", 0.0037, elevation=12)
        wn.add_pipe(f"OTHER{i}", "R", f"LOW{i}", 600, 0.1, 150)
    wn.add_junction("HI", 0.0015, elevation=38)
    wn.add_pipe("CRITICAL", "R", "HI", 3000, 0.1, 150)
    dn = size(wn).pipe_report.set_index("pipe_id")["new_dn_mm"]
    assert dn["CRITICAL"] > 63
    assert dn[["OTHER0", "OTHER1", "OTHER2"]].max() <= 90


def test_closed_pipe_is_not_enlarged() -> None:
    wn = create_sample_network()
    wn.add_reservoir("R2", 120.0)
    wn.add_pipe("CLOSED", "R2", "J6", 500, 0.1, 150, initial_status="CLOSED")
    result = size(wn, p_min=35)
    assert result.feasible and "idle_pipes" in codes(result)
    assert result.pipe_report.set_index("pipe_id").loc["CLOSED", "new_dn_mm"] == 63


@pytest.mark.parametrize("with_prv", [False, True])
def test_predicted_pressure_gain_matches_epanet(with_prv: bool) -> None:
    wn = size(create_sample_network()).wn
    if with_prv:  # J7 is then fed at a constant head: only P10, after the valve, matters
        wn.remove_link("P10")
        wn.add_junction("X", 0, elevation=15)
        wn.add_pipe("P10", "X", "J7", 260, 0.09, 150)
        wn.add_valve("V", "J3", "X", 0.1, "PRV", 0, 20)
    with EpanetSession(model_to_inp(wn)) as session:
        series = session.run()
        node = session.node_index["J7"]
        shares = critical_shares(wn, session, series, 0, node)
        for name in wn.pipe_name_list:
            link = session.link_index[name]
            a, b = session.link_ends[link]
            predicted = shares[link] * abs(series.head[0, a] - series.head[0, b]) * (1 - 1.02**-4.871)
            pipe = wn.get_link(name)
            session.set_pipe(link, pipe.diameter * 1.02, None)
            actual = session.run().head[0, node] - series.head[0, node]
            session.set_pipe(link, pipe.diameter, None)
            assert predicted == pytest.approx(actual, abs=0.01)


def test_impossible_pressure_gives_the_reason_and_a_way_out() -> None:
    result = size(gravity_line(50.0, [("A", 0.01, 35.0)]), p_min=20)
    assert not result.feasible and result.reliable
    issue = next(i for i in result.issues if i.code == "low_pressure_limit")
    assert issue.fix is not None and issue.fix[0] == "p_min"
    assert size(gravity_line(50.0, [("A", 0.01, 35.0)]), p_min=issue.fix[1]).feasible


def test_announced_limit_is_reachable() -> None:
    wn = gravity_line(50.0, [("A", 0.01, 25.0), ("B", 0.005, 28.0)])
    limit = highest_possible_pressure(wn, CATALOG, SizingConfig())
    assert limit is not None and limit.node == "B" and limit.best_m == pytest.approx(22.0, abs=0.3)
    assert size(wn, p_min=limit.suggest_m).feasible
    assert not size(wn, p_min=limit.best_m + 1).feasible


def test_iteration_limit_is_said() -> None:
    result = size(create_sample_network(), p_min=33, max_iterations=1)
    assert result.feasible or "iteration_limit" in codes(result)


def test_stop_before_a_design_and_during_the_search() -> None:
    with pytest.raises(SizingCancelled):
        auto_size_network(create_sample_network(), CATALOG, SizingConfig(), should_stop=lambda: True)
    phases: list[str] = []
    result = auto_size_network(
        tank_network(96), CATALOG, SizingConfig(), on_progress=lambda phase, *_: phases.append(phase),
        should_stop=lambda: "refine" in phases,
    )
    assert result.feasible and "stopped_early" in codes(result)


def test_the_network_given_is_not_changed() -> None:
    wn = create_sample_network()
    before = model_to_inp(copy.deepcopy(wn))
    size(wn)
    assert model_to_inp(wn) == before


@pytest.mark.parametrize("field,value", [("v_max", 0.0), ("v_max", float("nan")), ("p_min", -5), ("d_min_mm", 1e9), ("v_min", 3.0)])
def test_absurd_rules_are_refused(field: str, value: float) -> None:
    with pytest.raises(SizingError):
        size(create_sample_network(), **{field: value})


def test_smallest_dn_larger_than_the_catalogue() -> None:
    table = catalog_to_dataframe(CATALOG)
    small = dataframe_to_catalog(table[table["dn_mm"] <= 110])
    with pytest.raises(SizingError) as caught:
        auto_size_network(create_sample_network(), small, SizingConfig(d_min_mm=200))
    assert caught.value.issues[0].code == "catalog_no_dn"
    # A catalogue that is too small is a problem to report, not a crash
    result = auto_size_network(create_sample_network(), small, SizingConfig(time_limit_s=2))
    assert not result.feasible and np.isfinite(result.max_velocity_ms)
