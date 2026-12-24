"""Look at the network before sizing, and explain anything that would spoil the result."""

from __future__ import annotations

from collections import Counter

import numpy as np

from engine.messages import BLOCKER, INFO, OK, SEVERITY_ORDER, WARNING, Issue, clock
from engine.project import Project


def unsupplied_junctions(wn) -> list[str]:
    """Junctions with no path at all (open or closed) to a reservoir or tank."""
    neighbours: dict[str, list[str]] = {name: [] for name in wn.node_name_list}
    for _, link in wn.links():
        neighbours[link.start_node_name].append(link.end_node_name)
        neighbours[link.end_node_name].append(link.start_node_name)
    reached = {*wn.reservoir_name_list, *wn.tank_name_list}
    stack = list(reached)
    while stack:
        for other in neighbours[stack.pop()]:
            if other not in reached:
                reached.add(other)
                stack.append(other)
    return [j for j in wn.junction_name_list if j not in reached]


def _has_demand(wn) -> bool:
    multiplier = wn.options.hydraulic.demand_multiplier
    if multiplier is not None and float(multiplier) == 0:
        return False
    for name in wn.junction_name_list:
        for demand in wn.get_node(name).demand_timeseries_list:
            pattern = demand.pattern
            highest = max(pattern.multipliers, default=1.0) if pattern is not None else 1.0
            if demand.base_value > 0 and highest > 0:
                return True
    return False


def check_project(project: Project) -> list[Issue]:
    """All findings about the file itself, the most important first."""
    wn = project.wn
    issues = list(project.issues)
    islands = unsupplied_junctions(wn)
    if islands:
        # This is the reason behind EPANET's "cannot solve", so it replaces that message
        issues = [i for i in issues if i.code != "epanet_no_solution"]
        issues.append(Issue("island", BLOCKER, nodes=islands))
    if not wn.pipe_name_list:
        issues.append(Issue("no_pipes", BLOCKER))
    elif not _has_demand(wn):
        issues.append(Issue("no_demand", BLOCKER))

    series = project.baseline
    if series is not None:
        issues.append(Issue("ok_opens", OK))
        if not islands:
            issues.append(Issue("ok_connected", OK))
        junctions = [i for i, n in enumerate(_node_order(project)) if n in set(wn.junction_name_list)]
        demand = np.clip(series.demand[:, junctions], 0, None).sum(axis=1)
        if demand.size and demand.max() > 0:
            issues.append(Issue("ok_demand", OK, {"demand": float(demand.max()) * 1000}))
        pressure = series.pressure[:, junctions]
        # Undersized pipes give low pressures too; only an impossible value means "cut off"
        cut = pressure < -1e4
        if cut.any():
            names = [_node_order(project)[junctions[k]] for k in np.flatnonzero(cut.any(axis=0))]
            first = series.times[np.flatnonzero(cut.any(axis=1))[0]]
            issues.append(Issue("closed_supply", WARNING, {"time": clock(first)}, nodes=names))

    pipes = [wn.get_link(p) for p in wn.pipe_name_list]
    if len(wn.junction_name_list) > 2 and all(
        wn.get_node(j).elevation == 0 for j in wn.junction_name_list
    ):
        issues.append(Issue("flat_elevations", WARNING))
    if len(pipes) >= 6:
        length, count = Counter(round(float(p.length), 2) for p in pipes).most_common(1)[0]
        if count >= 0.8 * len(pipes):
            issues.append(
                Issue("same_lengths", WARNING, {"count": count, "total": len(pipes), "length": length})
            )
    tiny = [p.name for p in pipes if float(p.length) < 1.0]
    if tiny:
        issues.append(Issue("tiny_lengths", WARNING, links=tiny))

    formula = str(wn.options.hydraulic.headloss).upper()
    if pipes:
        roughness = np.array([float(p.roughness) for p in pipes])
        if formula == "C-M":
            issues.append(Issue("manning_roughness", INFO))
        elif (formula == "H-W" and np.median(roughness) < 30) or (
            formula == "D-W" and np.median(roughness) > 0.02
        ):
            name = "Hazen-Williams" if formula == "H-W" else "Darcy-Weisbach"
            issues.append(Issue("roughness_formula", INFO, {"formula": name}))
    if wn.pump_name_list or wn.valve_name_list:
        counts = {"pumps": len(wn.pump_name_list), "valves": len(wn.valve_name_list)}
        issues.append(Issue("pumps_valves", INFO, counts))
    if wn.tank_name_list and float(wn.options.time.duration) <= 0:
        issues.append(Issue("snapshot_tanks", INFO))
    return sorted(issues, key=lambda i: SEVERITY_ORDER[i.severity])


def _node_order(project: Project) -> list[str]:
    """Node names in EPANET's own order: junctions, then reservoirs and tanks as written."""
    cached = getattr(project, "_order", None)
    if cached is None:
        from engine.hydraulics import EpanetSession

        with EpanetSession(project.inp) as session:
            cached = session.node_names
        project._order = cached  # type: ignore[attr-defined]
    return cached


def is_blocked(issues: list[Issue]) -> bool:
    return any(i.severity == BLOCKER for i in issues)
