"""Small networks used by the tests, and an independent simulation of them."""

from __future__ import annotations

import os
import tempfile
from contextlib import chdir

import pandas as pd
import wntr

from catalogs.presets import get_full_catalog
from engine.sizer import SizingConfig, auto_size_network

CATALOG = get_full_catalog()
os.environ.setdefault("PYTHONUTF8", "1")


def codes(result) -> set[str]:
    return {i.code for i in result.issues}


def size(wn, **rules):
    """Size with a short search, enough for these small networks."""
    return auto_size_network(wn, CATALOG, SizingConfig(**{"time_limit_s": 3.0} | rules))


def empty_network() -> wntr.network.WaterNetworkModel:
    wn = wntr.network.WaterNetworkModel()
    wn.options.hydraulic.inpfile_units = "LPS"
    wn.options.hydraulic.headloss = "H-W"
    wn.options.time.duration = 0
    return wn


def gravity_line(head: float, nodes: list[tuple[str, float, float]], length: float = 500.0):
    """Reservoir R followed by junctions (name, demand m3/s, elevation) in series."""
    wn = empty_network()
    wn.add_reservoir("R", head)
    before = "R"
    for i, (name, demand, elevation) in enumerate(nodes, 1):
        wn.add_junction(name, demand, elevation=elevation, coordinates=(100.0 * i, 0.0))
        wn.add_pipe(f"P{i}", before, name, length, 0.2, 150)
        before = name
    return wn


def tank_network(hours: int = 48, tank_diameter: float = 15.0) -> wntr.network.WaterNetworkModel:
    """Pump filling a tank that feeds a town with a daily demand pattern."""
    wn = empty_network()
    wn.options.time.duration = hours * 3600
    wn.options.time.hydraulic_timestep = wn.options.time.pattern_timestep = wn.options.time.report_timestep = 3600
    wn.add_pattern("day", [0.4] * 6 + [1.4] * 6 + [1.0] * 6 + [1.2] * 6)
    wn.add_reservoir("R", 10.0)
    wn.add_junction("S", 0.0, elevation=8.0)
    wn.add_junction("D", 0.0, elevation=8.0)
    wn.add_tank("T", 60.0, init_level=3.0, min_level=1.0, max_level=5.0, diameter=tank_diameter)
    wn.add_junction("A", 0.008, demand_pattern="day", elevation=30.0)
    wn.add_junction("B", 0.006, demand_pattern="day", elevation=28.0)
    wn.add_junction("C", 0.004, demand_pattern="day", elevation=33.0)
    wn.add_curve("pump", "HEAD", [(0.022, 62.0)])
    wn.add_pipe("suction", "R", "S", 20, 0.25, 150)
    wn.add_pump("PU", "S", "D", "HEAD", "pump")
    wn.add_pipe("main", "D", "T", 1500, 0.2, 150)
    wn.add_pipe("P1", "T", "A", 600, 0.2, 150)
    wn.add_pipe("P2", "A", "B", 400, 0.15, 150)
    wn.add_pipe("P3", "A", "C", 400, 0.15, 150)
    wn.add_pipe("P4", "B", "C", 400, 0.1, 150)
    return wn


def independent_run(wn):
    """Simulate with WNTR's own driver of EPANET, which shares no code with `engine.hydraulics`."""
    with tempfile.TemporaryDirectory() as folder, chdir(folder):
        return wntr.sim.EpanetSimulator(wn).run_sim(file_prefix="check")


def lowest(results, nodes) -> pd.Series:
    return results.node["pressure"][list(nodes)].min()
