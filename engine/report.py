"""Turn a finished calculation into tables, a verdict and explanations."""

from __future__ import annotations

import copy
import math
import time
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from engine.hydraulics import JUNCTION, TANK, Series
from engine.messages import (
    BLOCKER,
    INFO,
    NO_WATER_M,
    PROBLEM,
    SEVERITY_ORDER,
    WARNING,
    Issue,
    Pressure,
    clock,
)
from engine.project import PipeChange
from engine.sizer import (
    CUT_OFF_M,
    P_TOL,
    V_TOL,
    SizingResult,
    existing_pn_bar,
    pipe_tag,
    power_pumps,
    practical_limit,
)

if TYPE_CHECKING:
    from engine.sizer import _Outcome, _Sizer


def _display_pressure(values: np.ndarray) -> np.ndarray:
    """Impossible pressures become NaN, so no table ever shows -173,034,160 m."""
    return np.where(values < NO_WATER_M, np.nan, values)


def _tank_levels(sizer: "_Sizer", series: Series) -> dict[int, np.ndarray]:
    tanks = np.flatnonzero(sizer.session.node_types == TANK)
    return {int(i): series.pressure[:, i] for i in tanks}


def build_result(sizer: "_Sizer", sizes: np.ndarray, outcome: "_Outcome") -> SizingResult:
    cfg, session, wn = sizer.cfg, sizer.session, sizer.wn
    series = outcome.series
    names = session.node_names
    pressure = series.pressure
    lowest, highest = pressure.min(axis=0), pressure.max(axis=0)
    static = sizer.static
    issues: list[Issue] = []

    # ------------------------------------------------------------------ pipes
    needed = sizer._with_margin(np.maximum(sizer._dynamic_bar(series), 0.0))
    if cfg.check_static_pressure_for_pn:
        needed = np.maximum(needed, sizer._with_margin(sizer.static_bar))
    operating = sizer._dynamic_bar(series)
    if cfg.check_static_pressure_for_pn:
        operating = np.maximum(operating, sizer.static_bar)
    flow = np.abs(series.flow[:, sizer.links])
    velocity = (flow / (math.pi / 4 * sizer.diameter**2)).max(axis=0)
    head_loss = np.abs(series.head[:, sizer.start] - series.head[:, sizer.end]).max(axis=0)
    free = set(int(p) for p in sizer.free)

    changes: dict[str, PipeChange] = {}
    rows, weak, unknown, unknown_bar = [], [], [], 0.0
    for p, name in enumerate(sizer.names):
        link = wn.get_link(name)
        inner_mm = float(sizer.diameter[p]) * 1000
        if p in free:
            spec = sizer.options[p][sizes[p]]
            roughness = None
            if sizer.set_roughness:
                roughness = spec.roughness_hw if sizer.hw else spec.roughness_dw_mm / 1000
            changes[name] = PipeChange(spec.inner_diameter_m, pipe_tag(spec), roughness)
            dn, pn, label, mode = spec.dn_mm, spec.pn, spec.label, "sized"
            pn_ok = spec.pn_bar >= needed[p] - 1e-6
            pn_status = "OK" if pn_ok else "PN_EXCEEDED"
        else:
            dn, pn, label, mode = inner_mm, "", f"{inner_mm:.0f} mm", "fixed"
            known = existing_pn_bar(link.tag)
            required = operating[p] * cfg.pn_safety_factor + cfg.pn_margin_bar
            if known is None:
                pn_status = "UNKNOWN"
                unknown.append(name)
                unknown_bar = max(unknown_bar, float(required))
            else:
                pn_status = "OK" if known >= required - 1e-6 else "PN_EXCEEDED"
                pn = f"PN{known:g}"
        if pn_status == "PN_EXCEEDED":
            weak.append(name)
        status = "OK"
        if outcome.peak_v[p] > cfg.v_max + V_TOL:
            status = "HIGH_V"
        elif outcome.peak_q[p] <= 1e-9:
            status = "NO_FLOW"
        elif velocity[p] < cfg.v_min - V_TOL:
            status = "LOW_V"
        rows.append(
            {
                "pipe_id": name,
                "start_node": link.start_node_name,
                "end_node": link.end_node_name,
                "length_m": round(float(link.length), 2),
                "old_inner_mm": round(float(sizer.original_d[p]) * 1000, 1),
                "pipe_spec": label,
                "new_dn_mm": round(float(dn), 1),
                "new_pn": pn,
                "new_inner_mm": round(inner_mm, 1),
                "max_pressure_bar": round(float(operating[p]), 2),
                "peak_flow_ls": round(float(outcome.peak_q[p]) * 1000, 3),
                "peak_velocity_ms": round(float(outcome.peak_v[p]), 3),
                "peak_headloss_m": round(float(head_loss[p]), 3),
                "mode": mode,
                "velocity_status": status,
                "pn_status": pn_status,
            }
        )
    pipe_report = pd.DataFrame(rows)

    # ------------------------------------------------------------------ junctions
    enforced = sizer.enforced
    peak_demand = series.demand.max(axis=0) * 1000
    shown_low, shown_high = _display_pressure(lowest), _display_pressure(np.maximum(highest, static))
    node_rows = []
    for i in np.flatnonzero(session.node_types == JUNCTION):
        status = "OK"
        if lowest[i] < NO_WATER_M:
            status = "NO_WATER"
        elif enforced[i] and lowest[i] < cfg.p_min - P_TOL:
            status = "LOW_P"
        elif not enforced[i] and lowest[i] < cfg.p_min_no_demand - P_TOL:
            status = "SUCTION" if sizer.suction[i] else "NEG_P"
        elif max(highest[i], static[i]) > cfg.p_max + P_TOL:
            status = "HIGH_P"
        node_rows.append(
            {
                "node_id": names[i],
                "elevation_m": round(float(session.elevation[i]), 2),
                "peak_demand_ls": round(float(peak_demand[i]), 3),
                "min_pressure_m": round(float(shown_low[i]), 2),
                "max_pressure_m": round(float(shown_high[i]), 2),
                "static_pressure_m": round(float(static[i]), 2),
                "enforced": bool(enforced[i]),
                "pressure_status": status,
            }
        )
    node_report = pd.DataFrame(node_rows)

    # ------------------------------------------------------------------ is EPANET sure?
    unbalanced = [t for t, code in series.warnings.items() if code == 1]
    unstable = [t for t, code in series.warnings.items() if code == 2]
    if unbalanced:
        issues.append(Issue("not_converged", BLOCKER, {"time": clock(unbalanced[0])}))
    elif unstable:
        issues.append(Issue("unstable", WARNING, {"time": clock(unstable[0])}))

    # ------------------------------------------------------------------ pressure
    junction = session.node_types == JUNCTION
    cut = (pressure < CUT_OFF_M) & junction
    cut_nodes = np.flatnonzero(cut.any(axis=0))
    emptied = _emptied_tanks(sizer, series)
    if cut_nodes.size:
        first = series.times[np.flatnonzero(cut.any(axis=1))[0]]
        for tank, when in emptied:
            issues.append(Issue("tank_empties", PROBLEM, {"node": names[tank], "time": clock(when)}, [names[tank]]))
        issues.append(
            Issue("no_water", PROBLEM, {"time": clock(first)}, nodes=[names[i] for i in cut_nodes])
        )
    is_cut = np.zeros(session.n_nodes, dtype=bool)
    is_cut[cut_nodes] = True
    low = enforced & ~is_cut & (lowest < cfg.p_min - P_TOL)
    best = sizer.best_pressure[0]
    if low.any():
        issues.append(_low_pressure_issue(sizer, low, lowest, best))
    negative = sizer.floor & ~is_cut & (lowest < cfg.p_min_no_demand - P_TOL)
    if negative.any():
        hopeless = negative & (best < cfg.p_min_no_demand)
        for mask, code in ((hopeless, "summit_unreachable"), (negative & ~hopeless, "negative_pressure")):
            if mask.any():
                issues.append(Issue(code, PROBLEM, nodes=[names[i] for i in np.flatnonzero(mask)]))
    pressure_ok = not (low.any() or negative.any() or cut_nodes.size)

    # ------------------------------------------------------------------ fires
    fire_lowest: float | None = None
    if cfg.fire_flow_nodes:
        fire_lowest, fire_issues = _check_fires(sizer)
        issues += fire_issues
        pressure_ok = pressure_ok and not fire_issues

    # ------------------------------------------------------------------ velocity
    fast = np.flatnonzero(outcome.peak_v > cfg.v_max + V_TOL)
    if fast.size:
        issues += _velocity_issues(sizer, sizes, outcome, fast, free)
    if weak:
        issues.append(Issue("pn_exceeded", PROBLEM, links=weak))
    velocity_ok = fast.size == 0
    limit_reached = not (velocity_ok and pressure_ok) and sizer.limit_hit
    physical = {"low_pressure_limit", "low_pressure_likely", "no_water", "summit_unreachable"}
    if limit_reached and not physical & {i.code for i in issues}:
        issues.append(Issue("iteration_limit", PROBLEM, {"limit": sizer.round_limit}))

    # ------------------------------------------------------------------ worth knowing
    if pressure_ok and velocity_ok:
        oversized = _oversized_issue(sizer, sizes, outcome, best)
        if oversized:
            issues.append(oversized)
    for tank, drop in _draining_tanks(sizer, series, {t for t, _ in emptied}):
        issues.append(Issue("tank_drains", WARNING, {"node": names[tank], "drop": drop}, [names[tank]]))
    by_status = pipe_report.groupby("velocity_status")["pipe_id"].apply(list)
    if "LOW_V" in by_status:
        issues.append(Issue("low_velocity", INFO, {"limit": cfg.v_min}, links=by_status["LOW_V"]))
    idle = [n for n in by_status.get("NO_FLOW", []) if n in changes]
    if idle:
        issues.append(Issue("idle_pipes", WARNING, links=idle))
    high = node_report[node_report["pressure_status"] == "HIGH_P"]
    if len(high):
        issues.append(
            Issue("high_pressure", INFO, {"limit": cfg.p_max, "value": float(high["max_pressure_m"].max())},
                  nodes=high["node_id"].tolist())
        )
    suction = np.flatnonzero(sizer.suction & (lowest < -P_TOL) & ~is_cut)
    if suction.size:
        issues.append(Issue("pump_suction", WARNING, nodes=[names[i] for i in suction]))
    if power_pumps(wn):
        issues.append(Issue("pump_power_only", WARNING, links=power_pumps(wn)))
    if unknown:
        issues.append(Issue("pn_unknown", WARNING, {"bar": unknown_bar}, links=unknown))
    if not cfg.check_static_pressure_for_pn:
        required = sizer._with_margin(sizer.static_bar)
        short = [sizer.names[p] for p in sizer.free
                 if sizer.options[p][sizes[p]].pn_bar < required[p] - 1e-6]
        if short:
            issues.append(Issue("pn_static_off", WARNING, links=short))
    if sizer.stopped:
        issues.append(Issue("stopped_early", INFO))
    elif sizer.out_of_time:
        issues.append(Issue("time_budget", INFO))
    issues.sort(key=lambda i: SEVERITY_ORDER[i.severity])

    # ------------------------------------------------------------------ sized model
    sized = copy.deepcopy(wn)
    for name, change in changes.items():
        pipe = sized.get_link(name)
        pipe.diameter = change.diameter_m
        pipe.tag = change.tag
        if change.roughness is not None:
            pipe.roughness = change.roughness

    return SizingResult(
        wn=sized,
        pipe_report=pipe_report,
        node_report=node_report,
        history=sizer.history,
        issues=issues,
        changes=changes,
        series=series,
        network_size=sizer.size_of(sizes),
        max_velocity_ms=float(outcome.peak_v.max()),
        min_pressure_m=float(lowest[enforced].min()),
        max_pressure_m=float(np.nanmax(shown_high[junction])) if np.isfinite(shown_high[junction]).any() else 0.0,
        velocity_feasible=velocity_ok,
        pressure_feasible=pressure_ok,
        pn_feasible=not weak,
        reliable=not unbalanced,
        simulations=sizer.simulations,
        elapsed_s=time.monotonic() - sizer.started,
        fire_min_pressure_m=fire_lowest,
        iteration_limit_reached=limit_reached,
    )


def _emptied_tanks(sizer: "_Sizer", series: Series) -> list[tuple[int, float]]:
    """(tank, first time) for tanks that reach their minimum level after having had water."""
    out = []
    for tank, levels in _tank_levels(sizer, series).items():
        minimum = sizer.session.tank_levels(tank)[1]
        empty = np.flatnonzero(levels <= minimum + 0.01)
        if empty.size:
            out.append((tank, float(series.times[empty[0]])))
    return out


def _draining_tanks(sizer: "_Sizer", series: Series, emptied: set[int]) -> list[tuple[int, float]]:
    if series.times[-1] < 86400:
        return []
    out = []
    for tank, levels in _tank_levels(sizer, series).items():
        _, minimum, maximum = sizer.session.tank_levels(tank)
        at_day = levels[np.flatnonzero(series.times >= 86400)[0]]
        drop = float(levels[0] - at_day)
        still_falling = levels[-1] <= levels.min() + 0.02
        if tank not in emptied and still_falling and drop > max(0.5, 0.15 * (maximum - minimum)):
            out.append((tank, drop))
    return out


def _low_pressure_issue(sizer: "_Sizer", low: np.ndarray, lowest: np.ndarray, best: np.ndarray) -> Issue:
    names, cfg = sizer.session.node_names, sizer.cfg
    order = sorted(np.flatnonzero(low), key=lambda i: lowest[i])
    worst = order[0]
    params = {"limit": cfg.p_min, "node": names[worst], "value": Pressure(float(lowest[worst]))}
    nodes = [names[i] for i in order]
    limited = [i for i in order if best[i] < cfg.p_min]
    if not limited:
        return Issue("low_pressure", PROBLEM, params, nodes)
    node = min(limited, key=lambda i: best[i])
    if best[node] < NO_WATER_M:
        return Issue("low_pressure", PROBLEM, params, nodes)
    suggest = practical_limit(float(best[node]))
    params |= {"hard": names[node], "best": float(best[node]),
               "suggest": suggest, "raise_m": cfg.p_min - suggest}
    fix = ("p_min", suggest) if suggest >= 1 else None
    code = "low_pressure_limit" if sizer.single_source else "low_pressure_likely"
    return Issue(code, PROBLEM, params, nodes, fix=fix)


def _velocity_issues(
    sizer: "_Sizer", sizes: np.ndarray, outcome: "_Outcome", fast: np.ndarray, free: set[int]
) -> list[Issue]:
    issues = []
    groups: dict[str, list[int]] = {}
    for p in fast:
        if int(p) not in free:
            code = "high_velocity_fixed"
        elif sizes[p] >= len(sizer.options[p]) - 1:
            code = "high_velocity"
        else:
            code = "high_velocity_link"
        groups.setdefault(code, []).append(int(p))
    for code, pipes in groups.items():
        pipes.sort(key=lambda p: -outcome.peak_v[p])
        params = {"limit": sizer.cfg.v_max, "link": sizer.names[pipes[0]],
                  "value": float(outcome.peak_v[pipes[0]])}
        issues.append(Issue(code, PROBLEM, params, links=[sizer.names[p] for p in pipes]))
    return issues


def _oversized_issue(
    sizer: "_Sizer", sizes: np.ndarray, outcome: "_Outcome", best: np.ndarray
) -> Issue | None:
    """Very wide, slow pipes are a sign that the pressure limit is close to what is possible."""
    cfg = sizer.cfg
    nodes = np.flatnonzero(sizer.enforced)
    node = nodes[int(np.argmin(best[nodes]))]
    suggest = practical_limit(float(best[node]))
    if suggest >= cfg.p_min or sizer.beaten:
        return None
    wide = [
        sizer.names[p] for p in sizer.free
        if sizes[p] > 0 and sizer.options[p][sizes[p]].dn_mm >= 200 and 1e-9 < outcome.peak_v[p] < 0.3
    ]
    if not wide:
        return None
    return Issue(
        "oversized", WARNING,
        {"node": sizer.session.node_names[node], "suggest": suggest, "raise_m": cfg.p_min - suggest},
        links=wide, fix=("p_min", suggest) if suggest >= 1 else None,
    )


def _check_fires(sizer: "_Sizer") -> tuple[float, list[Issue]]:
    """Test the final design with a fire at every hydrant and every hour."""
    cfg, session = sizer.cfg, sizer.session
    lowest_of_all = math.inf
    issues = []
    for hydrant in sorted(cfg.fire_flow_nodes):
        worst: tuple[float, int, int, float, Series] | None = None
        for start in sizer.fire_starts():
            scenario = sizer._scenario(sizer._fire(hydrant, start))
            series = sizer._run(scenario.fire)
            rows = scenario.rows(series)
            pressure = series.pressure[np.ix_(rows, scenario.nodes)]
            asked = sizer.enforced[scenario.nodes] | (scenario.nodes == session.node_index[hydrant])
            lowest_of_all = min(lowest_of_all, float(pressure[:, asked].min()))
            missing = scenario.required - pressure
            row, column = np.unravel_index(int(np.argmax(missing)), missing.shape)
            if missing[row, column] > P_TOL and (worst is None or missing[row, column] > worst[0]):
                worst = (float(missing[row, column]), start, int(scenario.nodes[column]),
                         float(scenario.required[column]), series)
        if worst is None:
            continue
        missing_m, start, node, limit, series = worst
        params = {"hydrant": hydrant, "start": clock(start)}
        end = start + cfg.fire_duration_h * 3600
        dry = []
        for tank, levels in _tank_levels(sizer, series).items():
            minimum = 0.0 if cfg.fire_use_reserve else session.tank_levels(tank)[1]
            rows = np.flatnonzero((series.times > start) & (series.times <= end) & (levels <= minimum + 0.02))
            if rows.size:
                dry.append((tank, float(series.times[rows[0]] - start)))
        value = limit - missing_m
        if dry and value < NO_WATER_M:
            volume = cfg.fire_flow_ls / 1000 * cfg.fire_duration_h * 3600
            issues.append(
                Issue("fire_tank_empties", PROBLEM,
                      params | {"node": session.node_names[dry[0][0]], "time": clock(dry[0][1]), "needed": volume},
                      [session.node_names[dry[0][0]]])
            )
            continue
        issues.append(
            Issue("fire_low_pressure", PROBLEM,
                  params | {"node": session.node_names[node], "value": Pressure(value), "limit": limit, "more": ""},
                  [session.node_names[node]])
        )
    return lowest_of_all, issues
