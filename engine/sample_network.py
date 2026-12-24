"""Built-in looped water distribution network generator for testing and demos."""

from __future__ import annotations

import wntr


def create_sample_network() -> wntr.network.WaterNetworkModel:
    """Create a realistic 2-loop gravity-fed water distribution network (SI units)."""
    wn = wntr.network.WaterNetworkModel()
    wn.options.hydraulic.inpfile_units = "LPS"
    wn.options.hydraulic.headloss = "H-W"
    wn.options.time.duration = 0  # Single peak-demand snapshot

    # Reservoir at 65 m elevation
    wn.add_reservoir("R1", base_head=65.0, coordinates=(0.0, 200.0))

    # 8 junctions forming a two-loop distribution grid (demands in m3/s)
    junctions = [
        ("J1", 0.002, 20.0, (200.0, 200.0)),   # 2 L/s
        ("J2", 0.005, 18.0, (400.0, 300.0)),   # 5 L/s
        ("J3", 0.006, 15.0, (600.0, 300.0)),   # 6 L/s
        ("J4", 0.004, 17.0, (400.0, 100.0)),   # 4 L/s
        ("J5", 0.007, 14.0, (600.0, 100.0)),   # 7 L/s
        ("J6", 0.008, 12.0, (800.0, 200.0)),   # 8 L/s
        ("J7", 0.005, 16.0, (800.0, 350.0)),   # 5 L/s
        ("J8", 0.004, 13.0, (1000.0, 200.0)),  # 4 L/s
    ]
    for name, demand, elev, coords in junctions:
        wn.add_junction(name, base_demand=demand, elevation=elev, coordinates=coords)

    # 11 pipes (initial undersized diameter = 100 mm; auto-sizer will size them)
    pipes = [
        ("P1", "R1", "J1", 300.0),
        ("P2", "J1", "J2", 250.0),
        ("P3", "J2", "J3", 220.0),
        ("P4", "J1", "J4", 250.0),
        ("P5", "J4", "J5", 220.0),
        ("P6", "J2", "J4", 200.0),
        ("P7", "J3", "J5", 200.0),
        ("P8", "J3", "J6", 240.0),
        ("P9", "J5", "J6", 240.0),
        ("P10", "J3", "J7", 260.0),
        ("P11", "J6", "J8", 280.0),
    ]
    for name, n1, n2, length in pipes:
        wn.add_pipe(name, n1, n2, length=length, diameter=0.100, roughness=150.0)

    return wn
