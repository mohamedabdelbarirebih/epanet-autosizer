"""Automatic choice of a commercial diameter (DN) and pressure class (PN) for every pipe.

Method: start small, enlarge the pipes that are too fast, then enlarge the pipes that help the most
where pressure is short. Once every rule is met, shrink each pipe as far as the rules allow, and try
exchanges (one pipe smaller, others larger) that reduce the overall size of the network.
"""

from __future__ import annotations

import copy
import math
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

import numpy as np
import pandas as pd
import wntr
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

from catalogs.presets import PipeSpec
from engine.hydraulics import (
    JUNCTION,
    MAX_TIME_STEPS,
    METERS_PER_BAR,
    PUMP,
    TANK,
    EpanetError,
    EpanetSession,
    Fire,
    Series,
)
from engine.messages import BLOCKER, NO_WATER_M, Issue, pressure_text
from engine.project import PipeChange, model_to_inp, release_tank_reserve

# Relative size of a metre of pipe, only used to compare designs with each other: larger diameters
# count more than proportionally, and a higher PN means a thicker wall.
SIZE_EXPONENT = 1.5
WALL_PER_BAR = 0.15

# Above this duration of one simulation, only the most direct search is made
SLOW_SIMULATION_S = 0.4
FIRE_ROUNDS_S = 40.0  # after this time, no new search for the fires that are not resisted yet
V_TOL = 1e-5
P_TOL = 1e-4
CUT_OFF_M = -1e4  # EPANET gives such pressures to nodes that no source can reach


@dataclass
class SizingConfig:
    """Design rules and options."""

    v_max: float = 1.5  # m/s
    v_min: float = 0.3  # m/s, advisory
    p_min: float = 20.0  # m
    p_max: float = 60.0  # m, advisory
    d_min_mm: float = 63.0  # smallest DN allowed
    min_pn_bar: float = 4.0  # smallest PN allowed
    pn_safety_factor: float = 1.0
    pn_margin_bar: float = 0.0
    check_static_pressure_for_pn: bool = True  # pipes must also resist the pressure at zero demand
    demand_nodes_only: bool = True  # p_min applies to junctions that use water
    p_min_no_demand: float = 0.0  # m, for the other junctions
    update_roughness: bool = True  # sized pipes take the roughness of the catalogue
    fixed_pipes: set[str] = field(default_factory=set)
    fire_flow_nodes: set[str] = field(default_factory=set)
    fire_flow_ls: float = 0.0
    fire_flow_p_min: float = 10.0  # m
    fire_duration_h: float = 2.0
    fire_use_reserve: bool = True  # a fire may use the water below the tanks' minimum level
    optimize: bool = True  # search for smaller pipes once every rule is met
    max_iterations: int | None = None  # None = scaled to the network
    time_limit_s: float = 20.0  # for the search only; reaching a valid design is never cut short


@dataclass
class IterationRecord:
    """One accepted step of the calculation."""

    iteration: int
    phase: str  # init, velocity, pressure, pn, refine
    action: str
    max_velocity_ms: float
    min_pressure_m: float


@dataclass
class SizingResult:
    wn: wntr.network.WaterNetworkModel
    pipe_report: pd.DataFrame
    node_report: pd.DataFrame
    history: list[IterationRecord]
    issues: list[Issue]
    changes: dict[str, PipeChange]
    series: Series  # simulation of the final design
    network_size: float  # comparison value between designs of the same network (no unit)
    max_velocity_ms: float
    min_pressure_m: float
    max_pressure_m: float
    velocity_feasible: bool
    pressure_feasible: bool
    pn_feasible: bool
    reliable: bool  # EPANET balanced the network at every step
    simulations: int = 0
    elapsed_s: float = 0.0
    fire_min_pressure_m: float | None = None
    iteration_limit_reached: bool = False

    @property
    def feasible(self) -> bool:
        return (
            self.velocity_feasible and self.pressure_feasible and self.pn_feasible and self.reliable
        )

    @property
    def warnings(self) -> list[str]:
        return [i.text("en") for i in self.issues]

    @property
    def message(self) -> str:
        """One-line English summary, for the command line."""
        numbers = f"highest V = {self.max_velocity_ms:.2f} m/s, lowest P = {pressure_text(self.min_pressure_m)}"
        if self.fire_min_pressure_m is not None:
            numbers += f", lowest P during a fire = {pressure_text(self.fire_min_pressure_m)}"
        verdict = "All rules are met" if self.feasible else "Some rules are not met"
        return f"{verdict}: {numbers}."


class SizingError(ValueError):
    """Sizing cannot start. `issues` explains why."""

    def __init__(self, issues: list[Issue]) -> None:
        self.issues = issues
        super().__init__(" ".join(i.text("en") for i in issues))


class SizingCancelled(Exception):
    """The user stopped the calculation before a valid design existed."""


# ----------------------------------------------------------------------
# Pressure class
# ----------------------------------------------------------------------
def existing_pn_bar(tag: object) -> float | None:
    """PN of an already-sized pipe, read from its `DN110_PN10` tag."""
    match = re.search(r"PN\s*(\d+(?:\.\d+)?)", str(tag or ""), flags=re.IGNORECASE)
    return float(match.group(1)) if match else None


def pipe_tag(spec: PipeSpec) -> str:
    """EPANET tag such as `DN110_PN10` (no spaces); always states the PN, even for SDR labels."""
    label = re.sub(r"[\s;]+", "_", spec.pn.strip())
    if existing_pn_bar(label) != spec.pn_bar:
        label = f"PN{spec.pn_bar:g}_{label}"
    return f"DN{spec.dn_mm:g}_{label}"[:31]


def pipe_options(
    specs_by_dn: dict[float, list[PipeSpec]], required_bar: float
) -> tuple[list[PipeSpec], bool]:
    """One pipe per DN: the lowest PN that resists `required_bar`.

    When no DN of the catalogue is strong enough, the strongest pipe of each DN is returned with
    False, so the design can still be computed and the problem reported.
    """
    strong = []
    for specs in specs_by_dn.values():
        spec = next((s for s in specs if s.pn_bar >= required_bar - 1e-6), None)
        if spec is not None:
            strong.append(spec)
    if strong:
        return strong, True
    return [specs[-1] for specs in specs_by_dn.values()], False


# ----------------------------------------------------------------------
# Hydraulic helpers
# ----------------------------------------------------------------------
def _reservoir_max_head(wn: wntr.network.WaterNetworkModel, name: str) -> float:
    reservoir = wn.get_node(name)
    base = float(reservoir.base_head)
    if reservoir.head_pattern_name is None:
        return base
    pattern = wn.get_pattern(reservoir.head_pattern_name)
    multipliers = [] if pattern is None else pattern.multipliers  # EPANET ignores an unknown name here
    return max((base * float(m) for m in multipliers), default=base)


def power_pumps(wn: wntr.network.WaterNetworkModel) -> list[str]:
    """Pumps that have a constant power instead of a head curve."""
    return [name for name, pump in wn.pumps() if pump.pump_type == "POWER"]


def static_pressures(wn: wntr.network.WaterNetworkModel, inp: bytes | None = None) -> pd.Series:
    """Highest pressure (m) at every node when nobody uses water.

    Two cases are combined: the sources as they start, then full tanks and reservoirs at their
    highest level. Both matter, because level controls may stop the pumps once tanks are full.
    Pumps described only by a power are left out: at zero flow their head has no limit in EPANET.
    """
    with EpanetSession(inp or model_to_inp(wn)) as session:
        session.set_duration(0)
        session.set_demand_multiplier(0.0)
        for name in power_pumps(wn):
            session.switch_off(session.link_index[name])
        cases = [session.run().pressure.max(axis=0)]
        for i in np.flatnonzero(session.node_types == TANK):
            session.set_tank_level(int(i), session.tank_levels(int(i))[2])
        for name in wn.reservoir_name_list:
            if wn.get_node(name).head_pattern_name is not None:
                session.set_reservoir_head(session.node_index[name], _reservoir_max_head(wn, name))
        cases.append(session.run().pressure.max(axis=0))
        highest = np.nan_to_num(np.max(cases, axis=0), nan=0.0, posinf=0.0, neginf=0.0)
        return pd.Series(highest, index=session.node_names)


def critical_shares(
    wn: wntr.network.WaterNetworkModel,
    session: EpanetSession,
    series: Series,
    row: int,
    node: int,
) -> np.ndarray:
    """Influence of each link's head loss on the pressure at `node`, at one time step.

    Removing `x` metres of head loss from a pipe raises the pressure by about `share * x`: 1 on the
    only supply path, 0 on an unrelated branch, in between inside loops, negative if the pipe
    diverts water. It is the adjoint of the linearised network equations (A g A^T) y = e_node with
    g = |Q| / |dH| (the head-loss exponent cancels out).
    """
    head, flow, is_open = series.head[row], series.flow[row], series.is_open[row]
    start, end = session.link_ends[:, 0], session.link_ends[:, 1]
    known = session.node_types != JUNCTION
    active = is_open & (np.abs(flow) > 1e-9)
    conductance = np.abs(flow) / np.maximum(np.abs(head[start] - head[end]), 1e-5)
    conductance[session.link_types == PUMP] = np.abs(flow[session.link_types == PUMP]) / 1e-3

    known = known.copy()
    for name in wn.valve_name_list:  # a working control valve separates its two sides
        i = session.link_index[name]
        if not active[i]:
            continue
        valve = wn.get_link(name)
        a, b, setting = start[i], end[i], valve.initial_setting
        if setting is None or abs(head[a] - head[b]) < 0.01:
            continue
        kind = valve.valve_type
        if kind == "PRV" and abs(head[b] - session.elevation[b] - setting) < 0.05:
            known[b], active[i] = True, False
        elif kind == "PSV" and abs(head[a] - session.elevation[a] - setting) < 0.05:
            known[a], active[i] = True, False
        elif kind == "FCV" and abs(abs(flow[i]) - setting) < 1e-3 * abs(setting) + 1e-9:
            active[i] = False

    shares = np.zeros(session.n_links)
    if known[node] or not active.any():
        return shares
    free = np.full(session.n_nodes, -1)
    free[~known] = np.arange(int((~known).sum()))
    size = int((~known).sum())
    links = np.flatnonzero(active)
    g, i, j = conductance[links], free[start[links]], free[end[links]]
    # A tiny leak keeps the matrix regular when closed links isolate some nodes
    rows, cols = [np.arange(size)], [np.arange(size)]
    values = [np.full(size, 1e-9 * float(g.min()))]
    for a, b in ((i, i), (j, j)):
        mask = a >= 0
        rows.append(a[mask]), cols.append(b[mask]), values.append(g[mask])
    both = (i >= 0) & (j >= 0)
    rows += [i[both], j[both]]
    cols += [j[both], i[both]]
    values += [-g[both], -g[both]]
    matrix = coo_matrix(
        (np.concatenate(values), (np.concatenate(rows), np.concatenate(cols))), shape=(size, size)
    ).tocsc()
    rhs = np.zeros(size)
    rhs[free[node]] = 1.0
    y = np.append(np.atleast_1d(spsolve(matrix, rhs)), 0.0)  # index -1 = known head
    shares[links] = np.where(flow[links] >= 0, 1.0, -1.0) * g * (y[j] - y[i])
    return np.nan_to_num(shares)


# ----------------------------------------------------------------------
# Sizing
# ----------------------------------------------------------------------
@dataclass
class _Scenario:
    """Normal operation (fire is None) or one fire, with the pressure asked at each node."""

    fire: Fire | None
    nodes: np.ndarray  # node indices with a requirement
    required: np.ndarray  # m, what the rules ask
    target: np.ndarray  # m, what sizing aims for (lower where the rule is out of reach)

    def rows(self, series: Series) -> np.ndarray:
        if self.fire is None:
            return np.arange(len(series.times))
        end = self.fire.start + max(self.fire.duration, 1)
        rows = np.flatnonzero((series.times >= self.fire.start) & (series.times < end))
        return rows if rows.size else np.array([len(series.times) - 1])


@dataclass
class _Outcome:
    """Everything needed to judge one set of diameters."""

    series: Series  # normal operation
    peak_v: np.ndarray  # per pipe, all scenarios
    peak_q: np.ndarray
    v_excess: float  # sum of what exceeds v_max on pipes that can be changed
    deficit: float  # worst missing pressure (m); <= 0 when all targets are met
    critical: tuple[_Scenario, Series, int, int] | None  # scenario, series, row, node
    weak: int  # pipes whose PN is too low for the pressure of this run
    complete: bool = True

    def met(self) -> bool:
        return self.complete and self.v_excess <= 0 and self.deficit <= P_TOL and self.weak == 0

    def penalty(self) -> tuple[float, float]:
        return (round(self.v_excess * 10 + max(self.deficit, 0.0), 6), self.weak)


class _Sizer:
    def __init__(
        self,
        wn: wntr.network.WaterNetworkModel,
        inp: bytes,
        catalog: Sequence[PipeSpec],
        cfg: SizingConfig,
        on_iteration: Callable[[IterationRecord], None] | None,
        on_progress: Callable[[str, float, float], None] | None,
        should_stop: Callable[[], bool] | None,
    ) -> None:
        self.wn, self.inp, self.cfg = wn, inp, cfg
        self.on_iteration, self.on_progress, self.should_stop = on_iteration, on_progress, should_stop
        self.started = time.monotonic()
        self.search_deadline: float | None = None
        self.simulations = 0
        self.stopped = self.out_of_time = False
        self.history: list[IterationRecord] = []
        self.iteration = 0
        self.last_report = 0.0
        self.phase = "init"

        specs = [s for s in catalog if s.dn_mm >= cfg.d_min_mm - 1e-9]
        if not specs:
            raise SizingError([Issue("catalog_no_dn", BLOCKER, {"dmin": cfg.d_min_mm})])
        self.specs_by_dn: dict[float, list[PipeSpec]] = {}
        for spec in sorted(specs, key=lambda s: (s.dn_mm, s.pn_bar)):
            self.specs_by_dn.setdefault(spec.dn_mm, []).append(spec)

        self.names = list(wn.pipe_name_list)
        self.free_names = [p for p in self.names if p not in cfg.fixed_pipes]
        if not self.free_names:
            raise SizingError([Issue("all_pipes_fixed" if self.names else "no_pipes", BLOCKER)])

        self.sessions = [EpanetSession(inp)]
        try:
            if cfg.fire_flow_nodes and cfg.fire_use_reserve and wn.tank_name_list:
                self.sessions.append(EpanetSession(release_tank_reserve(inp)))
            self.session, self.fire_session = self.sessions[0], self.sessions[-1]
            self._prepare()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        for session in self.sessions:
            session.close()

    # -- preparation ---------------------------------------------------------
    def _prepare(self) -> None:
        wn, cfg, session = self.wn, self.cfg, self.session
        self.links = np.array([session.link_index[p] for p in self.names])
        self.lengths = np.array([float(wn.get_link(p).length) for p in self.names])
        self.start = session.link_ends[self.links, 0]
        self.end = session.link_ends[self.links, 1]
        self.original_d = np.array([float(wn.get_link(p).diameter) for p in self.names])
        self.diameter = self.original_d.copy()
        position = {p: i for i, p in enumerate(self.names)}
        self.free = np.array([position[p] for p in self.free_names])
        self.fixed = np.array([position[p] for p in self.names if p in cfg.fixed_pipes], dtype=int)
        self.original_limit = np.full(len(self.names), cfg.v_max)
        self.v_limits = np.full(len(self.names), cfg.v_max)
        self.repair_deadline = math.inf
        self.hw = session.headloss == "H-W"
        self.set_roughness = cfg.update_roughness and session.headloss in ("H-W", "D-W")

        self.static = static_pressures(wn, self.inp).to_numpy()
        begun = time.monotonic()
        self.baseline = self._run(None)
        self.slow = time.monotonic() - begun > SLOW_SIMULATION_S
        self.must_run = False
        for session in self.sessions:  # some sizes make a tank or a pump oscillate without end
            session.max_steps = min(MAX_TIME_STEPS, max(3000, 10 * len(self.baseline.times)))
        junction = session.node_types == JUNCTION
        uses_water = (self.baseline.demand > 1e-9).any(axis=0) & junction
        if not uses_water.any():
            raise SizingError([Issue("no_demand", BLOCKER)])
        self.enforced = uses_water if cfg.demand_nodes_only else junction
        suction = np.zeros(session.n_nodes, dtype=bool)
        suction[session.link_ends[session.link_types == PUMP, 0]] = True
        self.suction = suction & junction & ~self.enforced
        self.floor = junction & ~self.enforced & ~suction

        # Minimum resistance of each pipe, updated when a design produces higher pressures
        static_bar = np.maximum(self.static[self.start], self.static[self.end]) / METERS_PER_BAR
        self.static_bar = np.maximum(static_bar, 0.0)
        base = self.static_bar if cfg.check_static_pressure_for_pn else np.zeros(len(self.names))
        self.base_bar = self._with_margin(base)
        self.required_bar = self.base_bar.copy()
        self.options: list[list[PipeSpec]] = [[] for _ in self.names]
        self.strong = np.ones(len(self.names), dtype=bool)
        self.applied: list[PipeSpec | None] = [None] * len(self.names)
        for p in self.free:
            self._refresh_options(int(p))
        self.scenarios = [self._scenario(None)]
        self.tanks = np.flatnonzero(session.node_types == TANK)
        self.tank_floor: np.ndarray | None = None  # lowest level each tank may reach
        self.dynamic_sources = bool(wn.tank_name_list or wn.pump_name_list) and session.duration > 0
        # With one gravity source, pressure can only improve with larger pipes. With a pump, or
        # several sources feeding each other, the largest pipes are not always the best ones.
        injections = bool(((self.baseline.demand < -1e-9).any(axis=0) & junction).any())
        sources = int((~junction).sum()) + len(wn.pump_name_list) + int(injections)
        self.single_source = sources == 1
        self.round_limit = cfg.max_iterations or max(300, 20 * len(self.free))
        self.limit = self.round_limit

    def _with_margin(self, bar: np.ndarray) -> np.ndarray:
        cfg = self.cfg
        return np.maximum(bar * cfg.pn_safety_factor + cfg.pn_margin_bar, cfg.min_pn_bar)

    def _refresh_options(self, p: int) -> None:
        self.options[p], self.strong[p] = pipe_options(self.specs_by_dn, self.required_bar[p])

    def _scenario(self, fire: Fire | None) -> _Scenario:
        limit = self.cfg.p_min if fire is None else self.cfg.fire_flow_p_min
        needed = np.full(self.session.n_nodes, np.nan)
        needed[self.floor] = self.cfg.p_min_no_demand
        needed[self.enforced] = limit
        if fire is not None:
            needed[self.session.node_index[fire.node]] = limit
        nodes = np.flatnonzero(~np.isnan(needed))
        return _Scenario(fire, nodes, needed[nodes], needed[nodes].copy())

    # -- running EPANET ------------------------------------------------------
    def _run(self, fire: Fire | None) -> Series:
        if self.should_stop is not None and self.should_stop():
            self.stopped = True
            raise SizingCancelled
        self.simulations += 1
        try:
            return (self.session if fire is None else self.fire_session).run(fire)
        except EpanetError:
            if self.must_run:
                raise
            return self._failed_run()

    def _failed_run(self) -> Series:
        """A trial that EPANET cannot simulate counts as a network without water, so it is not chosen."""
        base = self.baseline
        dry = np.where(self.session.node_types == JUNCTION, self.session.elevation - 1e6, base.head)
        return Series(
            times=base.times, head=dry, demand=base.demand, flow=np.zeros_like(base.flow), is_open=base.is_open,
            elevation=base.elevation, warnings={},
        )

    must_run = True  # false while trying sizes: a failure of the final design is an error to report

    def _searching_allowed(self) -> bool:
        if self.search_deadline is not None and time.monotonic() > self.search_deadline:
            self.out_of_time = True
            return False
        return True

    def _apply(self, sizes: np.ndarray) -> None:
        """Send the diameters of `sizes` (index into each pipe's options) to EPANET."""
        for p in self.free:
            spec = self.options[p][sizes[p]]
            if spec is self.applied[p]:
                continue
            self.applied[p] = spec
            self.diameter[p] = spec.inner_diameter_m
            roughness = None
            if self.set_roughness:
                roughness = spec.roughness_hw if self.hw else spec.roughness_dw_mm / 1000.0
            for session in self.sessions:
                session.set_pipe(int(self.links[p]), spec.inner_diameter_m, roughness)

    def evaluate(self, sizes: np.ndarray, *, stop_early: bool = False) -> _Outcome:
        """Simulate every scenario. With `stop_early`, give up at the first rule that fails."""
        self._apply(sizes)
        area = math.pi / 4.0 * self.diameter**2
        base: Series | None = None
        peak_q = np.zeros(len(self.names))
        deficit, critical = -math.inf, None
        limits = self.v_limits + V_TOL
        for scenario in self.scenarios:
            series = self._run(scenario.fire)
            base = base or series
            rows = scenario.rows(series)
            flow = np.abs(series.flow[np.ix_(rows, self.links)]).max(axis=0)
            peak_q = np.maximum(peak_q, flow)
            if scenario.nodes.size:
                aimed = np.isfinite(scenario.target)
                nodes = scenario.nodes[aimed]
                if nodes.size:
                    pressure = series.pressure[np.ix_(rows, nodes)]
                    missing = scenario.target[aimed] - pressure
                    row, column = np.unravel_index(int(np.argmax(missing)), missing.shape)
                    worst = float(missing[row, column])
                    if worst > 1000.0:  # no water: what matters is how many nodes, for how long
                        cut = (pressure < CUT_OFF_M).sum()
                        worst = 1000.0 + float(cut) / pressure.shape[0]
                    if worst > deficit:
                        deficit = worst
                        critical = (scenario, series, int(rows[row]), int(nodes[column]))
            if scenario.fire is None and self.tank_floor is not None:
                # A pump main that is too small meets every pressure rule while the tank runs down
                low = self.tank_floor - series.pressure[:, self.tanks].min(axis=0)
                k = int(np.argmax(low))
                if low[k] > max(deficit, P_TOL):
                    tank = int(self.tanks[k])
                    deficit = float(low[k])
                    critical = (scenario, series, int(np.argmin(series.pressure[:, tank])), tank)
            if stop_early and (
                deficit > P_TOL or (peak_q[self.free] / area[self.free] > limits[self.free]).any()
            ):
                break
        assert base is not None
        peak_v = peak_q / area
        over = np.maximum(peak_v[self.free] - limits[self.free], 0.0)
        excess = float(over.sum())
        if self.fixed.size:  # a fixed pipe must not become worse than it has to be
            allowed = np.maximum(limits[self.fixed], self.original_limit[self.fixed])
            excess += float(np.maximum(peak_v[self.fixed] - allowed, 0.0).sum())
        needed = self._with_margin(self._dynamic_bar(base))
        pn = np.array([self.options[p][sizes[p]].pn_bar for p in self.free])
        weak = int(((needed[self.free] > pn + 1e-6) & self.strong[self.free]).sum())
        complete = len(self.scenarios) == 1 or not stop_early or deficit <= P_TOL
        return _Outcome(base, peak_v, peak_q, excess, deficit, critical, weak, complete)

    def _dynamic_bar(self, series: Series) -> np.ndarray:
        highest = np.clip(series.pressure.max(axis=0), 0.0, 5000.0)
        return np.maximum(highest[self.start], highest[self.end]) / METERS_PER_BAR

    # -- comparing designs -----------------------------------------------------
    def size_of(self, sizes: np.ndarray) -> float:
        return sum(self._weight(p, sizes[p]) for p in self.free)

    def _weight(self, p: int, size: int) -> float:
        spec = self.options[p][size]
        wall = 1.0 + WALL_PER_BAR * spec.pn_bar
        return float(self.lengths[p]) * (spec.dn_mm / 100.0) ** SIZE_EXPONENT * wall

    def _loss_ratio(self, p: int, new: int, old: int) -> float:
        """Head loss of pipe `p` with option `new`, divided by its head loss with option `old`."""
        a, b = self.options[p][old], self.options[p][new]
        ratio = a.inner_diameter_mm / b.inner_diameter_mm
        if not self.hw:
            return ratio**5
        value = ratio**4.871
        if self.set_roughness:
            value *= (a.roughness_hw / b.roughness_hw) ** 1.852
        return value

    # -- reporting progress ------------------------------------------------------
    def _progress(self, outcome: _Outcome | None = None) -> None:
        if self.on_progress is None:
            return
        now = time.monotonic()
        if now - self.last_report < 0.1:
            return
        self.last_report = now
        if outcome is not None:
            self.shown = (float(outcome.peak_v.max()), self._lowest(outcome.series))
        v, p = getattr(self, "shown", (math.nan, math.nan))
        self.on_progress(self.phase, v, p)

    def _lowest(self, series: Series) -> float:
        return float(series.pressure[:, self.enforced].min())

    def _record(self, phase: str, action: str, outcome: _Outcome) -> None:
        self.phase = phase
        record = IterationRecord(
            self.iteration, phase, action, float(outcome.peak_v.max()), self._lowest(outcome.series)
        )
        self.history.append(record)
        if self.on_iteration is not None:
            self.on_iteration(record)
        self._progress(outcome)

    # -- reaching a valid design -------------------------------------------------
    def _raise_velocity(self, sizes: np.ndarray, outcome: _Outcome, ceiling: np.ndarray) -> list[int]:
        """Enlarge every pipe that is too fast; returns those that changed."""
        changed = []
        for p in self.free:
            if outcome.peak_v[p] <= self.v_limits[p] + V_TOL or sizes[p] >= ceiling[p]:
                continue
            needed = math.sqrt(4.0 * outcome.peak_q[p] / (math.pi * self.cfg.v_max))
            size = sizes[p] + 1
            while size < ceiling[p] and self.options[p][size].inner_diameter_m < needed:
                size += 1
            sizes[p] = size
            changed.append(int(p))
        return changed

    def _raise_pressure(self, sizes: np.ndarray, outcome: _Outcome, ceiling: np.ndarray) -> list[int]:
        """Enlarge the pipes that give the most pressure for the least extra size."""
        if outcome.critical is None:
            return []
        scenario, series, row, node = outcome.critical
        largest = self.best_pressure[next(i for i, s in enumerate(self.scenarios) if s is scenario)]
        is_tank = self.session.node_types[node] == TANK
        cut_off = series.pressure[row, node] < CUT_OFF_M
        if cut_off and (not self.dynamic_sources or largest[node] < CUT_OFF_M):
            return []  # no water arrives whatever the diameters
        head = series.head[row]
        losses = np.abs(head[self.start] - head[self.end])
        if cut_off or is_tank:  # a matter of filling the tanks: look at the whole period
            # (without the moments when part of the network is dry: heads mean nothing then)
            wet = (series.pressure[:, self.enforced] > CUT_OFF_M).all(axis=1)
            rows = np.flatnonzero(wet) if wet.any() else np.arange(len(wet))
            losses = np.abs(series.head[np.ix_(rows, self.start)] - series.head[np.ix_(rows, self.end)])
            losses = np.minimum(losses, 1000.0).mean(axis=0)
            shares = np.zeros(len(self.names))
        else:
            shares = critical_shares(self.wn, self.session, series, row, node)[self.links]
        recoverable = float((np.maximum(shares, 0) * losses)[self.free].sum())
        if is_tank or (self.dynamic_sources and recoverable < outcome.deficit):
            # The tank itself is too low at that hour: any main that fills it may help
            shares = np.where(outcome.peak_q > 1e-9, 1.0, 0.0)
        candidates = []
        for p in self.free:
            size = sizes[p]
            if size >= ceiling[p] or shares[p] <= 0 or losses[p] <= 1e-7:
                continue
            gain = shares[p] * losses[p] * (1.0 - self._loss_ratio(p, size + 1, size))
            if gain > 1e-6:
                extra = max(self._weight(p, size + 1) - self._weight(p, size), 1e-9)
                candidates.append((min(gain, outcome.deficit) / extra, gain, int(p)))
        candidates.sort(reverse=True)
        chosen, gained = [], 0.0
        for _, gain, p in candidates[: max(1, len(self.free) // 50)]:
            sizes[p] += 1
            chosen.append(p)
            gained += gain
            if gained >= outcome.deficit:
                break
        return chosen

    def reach(
        self,
        sizes: np.ndarray,
        ceiling: np.ndarray | None = None,
        max_size: float = math.inf,
        record: bool = False,
        deadline: float = math.inf,
    ) -> tuple[np.ndarray, _Outcome]:
        """Enlarge pipes until every rule is met, or nothing helps any more."""
        sizes = sizes.copy()
        if ceiling is None:
            ceiling = np.array([len(o) - 1 for o in self.options])
        outcome = self.evaluate(sizes)
        best = (outcome.penalty(), sizes.copy(), outcome)
        stalled = 0
        if record:
            self._record("init", "First sizes", outcome)
        while not outcome.met():
            if time.monotonic() > deadline:
                break
            if self.iteration >= self.limit and max_size == math.inf:
                self.limit_hit = True
                break
            changed = self._raise_velocity(sizes, outcome, ceiling)
            phase = "velocity"
            if not changed and outcome.deficit > P_TOL:
                changed, phase = self._raise_pressure(sizes, outcome, ceiling), "pressure"
            if not changed or self.size_of(sizes) >= max_size:
                break
            if max_size == math.inf:
                self.iteration += 1
            outcome = self.evaluate(sizes)
            if record:
                names = ", ".join(self.names[p] for p in changed[:6])
                self._record(phase, f"Enlarged {names}", outcome)
            else:
                self._progress()
            if outcome.penalty() < best[0]:
                best, stalled = (outcome.penalty(), sizes.copy(), outcome), 0
            else:
                # Between tanks a larger pipe also carries more water, so enlarging can go on forever
                stalled += 1
                if stalled > 25 + len(self.free) // 10:
                    break
        if not outcome.met():
            _, sizes, outcome = best
            self._apply(sizes)
        return sizes, outcome

    def repair(self, sizes: np.ndarray, outcome: _Outcome) -> tuple[np.ndarray, _Outcome]:
        """When enlarging failed, try single changes in both directions and keep what helps.

        Between two tanks the flow grows with the diameter, so a *smaller* pipe can be the answer
        to a velocity that is too high.
        """
        for _ in range(60):
            if outcome.met() or outcome.deficit >= 1000.0 or time.monotonic() > self.repair_deadline:
                break
            fast = [int(p) for p in self.free if outcome.peak_v[p] > self.cfg.v_max + V_TOL]
            pool = fast[:20] or [int(p) for p in self.free[np.argsort(-outcome.peak_q[self.free])][:20]]
            best = None
            for p in pool:
                for step in (-1, 1, -2, 2, -4, 4):
                    size = sizes[p] + step
                    if not 0 <= size < len(self.options[p]):
                        continue
                    trial = sizes.copy()
                    trial[p] = size
                    if time.monotonic() > self.repair_deadline:
                        break
                    result = self.evaluate(trial)
                    if result.penalty() < (best[0] if best else outcome.penalty()):
                        best = (result.penalty(), trial, result)
                    self._progress()
            if best is None:
                break
            _, sizes, outcome = best
            self.iteration += 1
            self._record("velocity", "Adjusted pipes between tanks", outcome)
        self._apply(sizes)
        return sizes, outcome

    def _set_required(self, required_bar: np.ndarray, dns: np.ndarray) -> np.ndarray:
        """Change the resistance asked of each pipe; returns `dns` as indices in the new options."""
        for p in self.free:
            if required_bar[p] != self.required_bar[p] or not self.options[p]:
                self.required_bar[p] = required_bar[p]
                self._refresh_options(int(p))
        return self._from_dns(dns)

    def _class_fits(self, p: int, size: int, needed_bar: float) -> bool:
        """True when the pipe has exactly the PN the catalogue offers for `needed_bar`."""
        spec = self.options[p][size]
        offered = [o for o in pipe_options(self.specs_by_dn, needed_bar)[0] if o.dn_mm == spec.dn_mm]
        return bool(offered) and offered[0].pn_bar == spec.pn_bar

    def match_classes(self, sizes: np.ndarray, outcome: _Outcome) -> tuple[np.ndarray, _Outcome]:
        """Give each pipe the PN its own design needs.

        Usually the pressure at zero demand decides, and nothing changes here. Pumps can produce
        more than that while running, and how much depends on the diameters.
        """
        for attempt in range(8):
            needed = np.maximum(self.base_bar, self._with_margin(self._dynamic_bar(outcome.series)))
            if attempt > 0:  # only go up from now on, or it could oscillate
                needed = np.maximum(needed, self.required_bar)
            if outcome.weak == 0 and all(self._class_fits(int(p), sizes[p], needed[p]) for p in self.free):
                break
            before = (self.required_bar.copy(), self._dns(sizes), outcome)
            sizes = self._set_required(needed, self._dns(sizes))
            self.iteration += 1
            sizes, new = self.reach(sizes)
            if before[2].met() and not new.met():  # a lighter class did not work out: go back
                sizes = self._set_required(before[0], before[1])
                self._apply(sizes)
                return sizes, before[2]
            outcome = new
        return sizes, outcome

    # -- making a valid design smaller ----------------------------------------------
    def _surely_fails(self, sizes: np.ndarray, outcome: _Outcome) -> np.ndarray:
        """Pipes whose reduction would clearly break a rule, judged without a simulation."""
        fails = np.zeros(len(self.names), dtype=bool)
        slack = max(0.0, -outcome.deficit)
        losses = shares = None
        if outcome.critical is not None:
            _, series, row, node = outcome.critical
            head = series.head[row]
            losses = np.abs(head[self.start] - head[self.end])
            shares = critical_shares(self.wn, self.session, series, row, node)[self.links]
        for p in self.free:
            if sizes[p] == 0:
                continue
            smaller = self.options[p][sizes[p] - 1].inner_diameter_m
            speed = outcome.peak_q[p] / (math.pi / 4 * smaller**2)
            drop = 0.0
            if losses is not None and shares is not None:
                drop = shares[p] * losses[p] * (self._loss_ratio(p, sizes[p] - 1, sizes[p]) - 1.0)
            fails[p] = speed > 1.3 * self.v_limits[p] or drop > 2.0 * slack + 0.2
        return fails

    def _drop_slow_pipes(self, sizes: np.ndarray, outcome: _Outcome) -> tuple[np.ndarray, _Outcome]:
        """Try a normal size at once where water is very slow.

        With pumps and level controls, one size less can fail while three sizes less work.
        """
        slow = [int(p) for p in self.free if sizes[p] > 0 and outcome.peak_v[p] < 0.4 * self.cfg.v_max]
        slow.sort(key=lambda p: -self._weight(p, sizes[p]))
        for p in slow:
            wanted = math.sqrt(4 * outcome.peak_q[p] / (math.pi * 0.7 * self.cfg.v_max))
            smallest = next(i for i, o in enumerate(self.options[p])
                            if o.inner_diameter_m >= wanted or i == len(self.options[p]) - 1)
            for size in range(smallest, min(smallest + 3, sizes[p])):
                if not self._searching_allowed():
                    self._apply(sizes)
                    return sizes, outcome
                trial = sizes.copy()
                trial[p] = size
                result = self.evaluate(trial, stop_early=True)
                if result.met():
                    sizes, outcome = trial, result
                    break
        self._apply(sizes)
        return sizes, outcome

    def shrink(
        self, sizes: np.ndarray, outcome: _Outcome, *, locked: int = -1, quick: bool = False
    ) -> tuple[np.ndarray, _Outcome]:
        """Take each pipe one size down whenever all rules still hold.

        `quick` skips the pipes that a rough prediction excludes.
        """
        everything = [int(p) for p in self.free if p != locked]
        if not quick:
            sizes, outcome = self._drop_slow_pipes(sizes, outcome)
        pool = everything
        while pool:
            fails = self._surely_fails(sizes, outcome) if quick else None
            order = sorted(
                (p for p in pool if sizes[p] > 0 and (fails is None or not fails[p])),
                key=lambda p: self._weight(p, sizes[p] - 1) - self._weight(p, sizes[p]),
            )
            reduced = []
            for p in order:
                if not self._searching_allowed():
                    self._apply(sizes)
                    return sizes, outcome
                sizes[p] -= 1
                result = self.evaluate(sizes, stop_early=True)
                if result.met():
                    outcome = result
                    reduced.append(p)
                else:
                    sizes[p] += 1
                self._progress()
            # Then only the pipes that just moved, and a last look at all of them
            pool = reduced if reduced else ([] if len(pool) == len(everything) else everything)
        self._apply(sizes)
        return sizes, outcome

    def _exchange_once(
        self, sizes: np.ndarray, p: int, step: int, best_size: float
    ) -> tuple[np.ndarray, _Outcome] | None:
        """Move pipe `p` by `step` sizes and let the others adapt."""
        trial = sizes.copy()
        trial[p] = max(0, sizes[p] + step)
        if step > 0:
            result = self.evaluate(trial)
            locked = p
        else:
            ceiling = np.array([len(o) - 1 for o in self.options])
            ceiling[p] = trial[p]
            trial, result = self.reach(trial, ceiling, max_size=best_size * 1.1)
            locked = -1
        if not result.met():
            return None
        trial, result = self.shrink(trial, result, locked=locked, quick=True)
        return (trial, result) if self.size_of(trial) < best_size * (1 - 1e-6) else None

    def exchange(self, sizes: np.ndarray, outcome: _Outcome) -> tuple[np.ndarray, _Outcome]:
        """Force one pipe smaller (or larger) and let the others compensate, while it pays off."""
        best_size = self.size_of(sizes)
        moves = (-1, 1, -100, -2, 2)
        clean = 0  # moves tried in a row on all pipes without any gain
        while clean < len(moves):
            for step in moves:
                gained = False
                order = sorted((int(p) for p in self.free), key=lambda p: -self._weight(p, sizes[p]))
                for p in order:
                    if not self._searching_allowed():
                        self._apply(sizes)
                        return sizes, outcome
                    if (step < 0 and sizes[p] == 0) or sizes[p] + step >= len(self.options[p]):
                        continue
                    found = self._exchange_once(sizes, p, step, best_size)
                    if found is None:
                        continue
                    sizes, outcome = found
                    best_size = self.size_of(sizes)
                    self._keep(sizes)
                    self.iteration += 1
                    self._record("refine", f"Better balance found around {self.names[p]}", outcome)
                    gained = True
                clean = 0 if gained else clean + 1
                if clean >= len(moves):
                    break
        self._apply(sizes)
        return sizes, outcome

    # -- physical limits ----------------------------------------------------------------
    def explore_limits(self) -> None:
        """Pressures obtained with the largest pipe everywhere: no design can do much better."""
        largest = np.array([len(o) - 1 for o in self.options])
        self.phase = "init"
        self._apply(largest)
        self.best_pressure: list[np.ndarray] = []
        for scenario in self.scenarios:
            series = self._run(scenario.fire)
            if scenario.fire is None:
                self.largest_series = series
            self.best_pressure.append(series.pressure[scenario.rows(series)].min(axis=0))
        if self.dynamic_sources and self.tanks.size:
            minimum, maximum = np.array([self.session.tank_levels(int(t))[1:] for t in self.tanks]).T
            reachable = self.largest_series.pressure[:, self.tanks].min(axis=0)
            if self.baseline.pressure[:, self.enforced].min() > CUT_OFF_M:
                reachable = np.minimum(reachable, self.baseline.pressure[:, self.tanks].min(axis=0))
            floor = np.maximum(reachable - 0.15 * (maximum - minimum), np.minimum(minimum + 0.05, reachable))
            self.tank_floor = floor - 1e-3

    def relax_unreachable(self) -> bool:
        """Aim lower where the rule is physically out of reach, so the other pipes stay sensible.

        The verdict still uses the rule itself. Returns True if a target changed.
        """
        changed = False
        for scenario, best in zip(self.scenarios, self.best_pressure):
            reach = best[scenario.nodes]
            out = scenario.required > reach - 1e-3
            if not out.any():
                continue
            changed = True
            practical = reach - np.maximum(1.0, 0.08 * np.abs(reach))
            # A node above its source, or without water, must not drive the design at all
            practical = np.where(practical > 0, practical, np.nan)
            scenario.target = np.where(out, practical, scenario.required)
        return changed

    # -- fires ------------------------------------------------------------------------------
    def fire_starts(self) -> list[int]:
        """Hours at which a fire is tried: every hour of the simulation (48 at most)."""
        duration = self.session.duration
        length = int(self.cfg.fire_duration_h * 3600)
        last = max(0, duration - length)
        if last == 0:
            return [0]
        times = self.baseline.times
        starts = [int(t) for t in times if t <= last and t % 3600 == 0] or [int(times[0])]
        step = math.ceil(len(starts) / 48)
        return starts[::step]

    def _fire(self, node: str, start: int) -> Fire:
        cfg = self.cfg
        return Fire(node, cfg.fire_flow_ls / 1000.0, start, int(cfg.fire_duration_h * 3600))

    def add_first_fires(self) -> None:
        """Begin with a fire at the hour of highest demand; other hours are checked afterwards."""
        demand = np.clip(self.baseline.demand, 0, None).sum(axis=1)
        starts = self.fire_starts()
        peak = self.baseline.times[int(np.argmax(demand))]
        first = min(starts, key=lambda s: abs(s - peak))
        for node in sorted(self.cfg.fire_flow_nodes):
            self.scenarios.append(self._scenario(self._fire(node, first)))

    def add_worst_fires(self, sizes: np.ndarray) -> bool:
        """Test the design at every hour and add the fires it does not resist."""
        self._apply(sizes)
        known = {(s.fire.node, s.fire.start) for s in self.scenarios if s.fire is not None}
        added = False
        for node in sorted(self.cfg.fire_flow_nodes):
            worst: tuple[float, int] | None = None
            for start in self.fire_starts():
                if (node, start) in known:
                    continue
                scenario = self._scenario(self._fire(node, start))
                series = self._run(scenario.fire)
                pressure = series.pressure[np.ix_(scenario.rows(series), scenario.nodes)]
                missing = float((scenario.required - pressure).max())
                if missing > P_TOL and (worst is None or missing > worst[0]):
                    worst = (missing, start)
                self._progress()
            if worst is not None:
                self.scenarios.append(self._scenario(self._fire(node, worst[1])))
                added = True
        return added

    # -- the whole calculation ---------------------------------------------------------------
    def _dns(self, sizes: np.ndarray) -> np.ndarray:
        """DN of each pipe: unlike `sizes`, it keeps its meaning when a pressure class changes."""
        return np.array([self.options[p][sizes[p]].dn_mm if self.options[p] else 0.0
                         for p in range(len(self.names))])

    def _from_dns(self, dns: np.ndarray) -> np.ndarray:
        sizes = np.zeros(len(self.names), dtype=int)
        for p in self.free:
            available = [o.dn_mm for o in self.options[p]]
            sizes[p] = next((i for i, dn in enumerate(available) if dn >= dns[p]), len(available) - 1)
        return sizes

    def _starts(self) -> list[np.ndarray]:
        """Different places to begin: the result of a step-by-step search depends on them."""
        flow = np.abs(self.largest_series.flow[:, self.links]).max(axis=0)
        by_flow = np.sqrt(4 * flow / (math.pi * 0.6 * self.cfg.v_max))
        if self.slow:
            return [self._dns(self._sizes_for(by_flow))]
        starts = [self._dns(np.zeros(len(self.names), dtype=int))]
        for diameters in (by_flow, self.original_d):
            dns = self._dns(self._sizes_for(diameters))
            if not any(np.array_equal(dns, other) for other in starts):
                starts.append(dns)
        return starts

    def _sizes_for(self, diameters: np.ndarray) -> np.ndarray:
        sizes = np.zeros(len(self.names), dtype=int)
        for p in self.free:
            inner = [o.inner_diameter_m for o in self.options[p]]
            sizes[p] = next((i for i, d in enumerate(inner) if d >= diameters[p] * 0.97), len(inner) - 1)
        return sizes

    def solve(self) -> tuple[np.ndarray, _Outcome]:
        if self.cfg.fire_flow_nodes:
            self.add_first_fires()
        try:
            for _round in range(6):
                self._solve_round()
                # Fires at the other hours: size again with those that are not resisted
                if not self.cfg.fire_flow_nodes or not self.add_worst_fires(self._restore(self._best)):
                    break
                if time.monotonic() - self.started > max(FIRE_ROUNDS_S, 2 * self.cfg.time_limit_s):
                    self.out_of_time = True  # the verdict still tests every hydrant at every hour
                    break
        except SizingCancelled:
            if self._best is None:
                raise
        self.should_stop, self.must_run = None, True  # the final simulation always completes
        sizes = self._restore(self._best)
        return sizes, self.evaluate(sizes)

    def _accept_velocity(self, outcome: _Outcome) -> None:
        fast = outcome.peak_v > self.cfg.v_max + V_TOL
        self.v_limits = np.where(fast, outcome.peak_v * 1.002, self.cfg.v_max)

    def _accept(self, sizes: np.ndarray) -> None:
        """Take what this design achieves as the target wherever it misses a rule.

        The verdict is not concerned: it always uses the user's own rules.
        """
        self._accept_velocity(self.evaluate(sizes))
        for scenario in self.scenarios:
            series = self._run(scenario.fire)
            found = series.pressure[np.ix_(scenario.rows(series), scenario.nodes)].min(axis=0)
            # A little room, or pipes would stay huge for the last centimetres
            lower = np.where(found < CUT_OFF_M, np.nan, found - 0.2 - 0.01 * np.abs(found))
            scenario.target = np.where(found < scenario.target, lower, scenario.target)
            if scenario.fire is None and self.tank_floor is not None:
                levels = series.pressure[:, self.tanks].min(axis=0)
                self.tank_floor = np.minimum(self.tank_floor, levels - 1e-3)

    def _try_real_rules(self, starts: list[np.ndarray]) -> None:
        """The largest pipes fail, but smaller ones may succeed: make sure before aiming lower."""
        aimed = [s.target for s in self.scenarios]
        for scenario in self.scenarios:
            scenario.target = scenario.required.copy()
        nearest: _Outcome | None = None
        for start in starts:
            sizes, outcome = self.reach(self._from_dns(start), deadline=self.repair_deadline)
            if not outcome.met():
                sizes, outcome = self.repair(sizes, outcome)
            if outcome.met():
                self.beaten = True
                return
            if nearest is None or outcome.deficit < nearest.deficit:
                nearest = outcome
        for scenario, target in zip(self.scenarios, aimed):
            scenario.target = target
        base = self.scenarios[0]
        found = nearest.series.pressure.min(axis=0)
        if (base.required - found[base.nodes]).max() < (base.required - self.best_pressure[0][base.nodes]).max():
            self.best_pressure[0] = found  # better than the largest pipes: aim near this instead
            self.relax_unreachable()

    round_met = False  # the last round found a design that respects every rule it knew
    limit_hit = False  # the search for a first design used all its iterations
    beaten = False  # a design better than "largest pipes everywhere" exists

    _best: tuple[np.ndarray, np.ndarray] | None = None  # (DN, required bar) of the best design

    def _keep(self, sizes: np.ndarray) -> None:
        self._best = (self._dns(sizes), self.required_bar.copy())

    def _restore(self, design: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
        return self._set_required(design[1], design[0])

    def _solve_round(self) -> None:
        """Size for the current scenarios; the result is left in `self._best`."""
        cfg = self.cfg
        for scenario in self.scenarios:
            scenario.target = scenario.required.copy()
        self.v_limits = np.full(len(self.names), cfg.v_max)
        self.explore_limits()
        self.original_limit = np.full(len(self.names), math.inf)
        self.repair_deadline = time.monotonic() + min(10.0, cfg.time_limit_s)
        self.limit, self.limit_hit = self.iteration + self.round_limit, False
        first_round = self._best is None
        starts = self._starts() if first_round else [self._best[0]]
        if not first_round and self.round_met:
            starts += self._starts()
        if not cfg.optimize and first_round:
            starts = starts[:1]
        self.search_deadline = None
        budget = cfg.time_limit_s if first_round else cfg.time_limit_s / 2
        if self.relax_unreachable() and not self.single_source:
            self._try_real_rules(starts)

        designs = []  # ((DN, required bar), outcome, size)
        for number, start in enumerate(starts):
            sizes = self._set_required(self.base_bar, start)
            sizes, outcome = self.reach(sizes, record=number == 0 and first_round)
            if not outcome.met() and outcome.weak == 0 and not self.single_source and number == 0:
                sizes, outcome = self.repair(sizes, outcome)
            sizes, outcome = self.match_classes(sizes, outcome)
            designs.append(((self._dns(sizes), self.required_bar.copy()), outcome, self.size_of(sizes)))
            if outcome.met() and self.search_deadline is None:
                self._keep(sizes)
                self.search_deadline = time.monotonic() + budget
            if any(d[1].met() for d in designs) and (not first_round or not self._searching_allowed()):
                break  # later rounds only adapt the design to one more fire

        valid = [d for d in designs if d[1].met()]
        self.round_met = bool(valid)
        if self.fixed.size:  # other pipes may not make the fixed ones faster than necessary
            lowest = np.min([outcome.peak_v for _, outcome, _ in valid or designs], axis=0)
            self.original_limit = np.maximum(lowest * 1.001, cfg.v_max)
        if not valid:
            # Not everything is possible here: keep the nearest design, and still size the rest well
            design = min(designs, key=lambda d: (d[1].penalty(), d[2]))[0]
            self._best = design
            sizes = self._restore(design)
            outcome = self.evaluate(sizes)
            if outcome.v_excess > 0 and P_TOL < outcome.deficit < 1000.0:
                # The velocity cannot be corrected, but perhaps the pressure can
                self._accept_velocity(outcome)
                better, result = self.reach(sizes, deadline=time.monotonic() + 5.0)
                if result.deficit < outcome.deficit and result.weak <= outcome.weak:
                    sizes = better
                    design = (self._dns(sizes), self.required_bar.copy())
                    self._best = design
            self._accept(sizes)
            outcome = self.evaluate(sizes)
            if not outcome.met():
                return
            valid = [(design, outcome, self.size_of(sizes))]
            if self.search_deadline is None:
                self.search_deadline = time.monotonic() + budget
        self._best = min(valid, key=lambda d: d[2])[0]
        if not cfg.optimize:
            return

        self.phase = "refine"
        smallest = min(d[2] for d in valid)
        for design, _, _ in valid:
            sizes = self._restore(design)
            outcome = self.evaluate(sizes)
            if not outcome.met():
                continue
            sizes, outcome = self.shrink(sizes, outcome)
            sizes, outcome = self.match_classes(sizes, outcome)
            if outcome.met() and self.size_of(sizes) <= smallest:
                smallest = self.size_of(sizes)
                self._keep(sizes)
            self.iteration += 1
            self._record("refine", "Reduced pipes that were larger than needed", outcome)
        sizes = self._restore(self._best)
        outcome = self.evaluate(sizes)
        if outcome.met():
            sizes, outcome = self.exchange(sizes, outcome)
            smallest = self.size_of(sizes)
            sizes, outcome = self.shrink(sizes, outcome)
            sizes, outcome = self.match_classes(sizes, outcome)
            if outcome.met() and self.size_of(sizes) <= smallest:
                self._keep(sizes)


# ----------------------------------------------------------------------
# Checking the settings
# ----------------------------------------------------------------------
_RANGES = {  # setting -> (lowest, highest) accepted
    "v_max": (0.1, 20.0), "v_min": (0.0, 10.0), "p_min": (0.0, 500.0), "p_max": (1.0, 2000.0),
    "d_min_mm": (1.0, 5000.0), "min_pn_bar": (0.0, 100.0), "pn_safety_factor": (1.0, 5.0),
    "pn_margin_bar": (0.0, 50.0), "fire_flow_ls": (0.0, 1000.0), "fire_flow_p_min": (0.0, 200.0),
    "fire_duration_h": (0.1, 24.0),
}


def setting_range(name: str) -> tuple[float, float]:
    return _RANGES[name]


def check_config(cfg: SizingConfig, junctions: Iterable[str], labels: dict[str, str] | None = None) -> list[Issue]:
    """Everything wrong in the settings, before any calculation. Empty when they can be used."""
    names = labels or {}
    issues = []
    for name, (low, high) in _RANGES.items():
        value = getattr(cfg, name)
        if not (isinstance(value, (int, float)) and math.isfinite(value) and low <= value <= high):
            issues.append(
                Issue("setting_range", BLOCKER, {"label": names.get(name, name), "low": low, "high": high})
            )
    if issues:
        return issues
    for low_name, high_name in (("v_min", "v_max"), ("p_min", "p_max")):
        if getattr(cfg, low_name) >= getattr(cfg, high_name):
            issues.append(
                Issue("setting_order", BLOCKER,
                      {"low_label": names.get(low_name, low_name), "high_label": names.get(high_name, high_name)})
            )
    unknown = sorted(set(cfg.fire_flow_nodes) - set(junctions))
    if unknown:
        issues.append(Issue("fire_unknown_node", BLOCKER, nodes=unknown))
    if cfg.fire_flow_ls > 0 and not cfg.fire_flow_nodes:
        issues.append(Issue("fire_no_hydrant", BLOCKER))
    if cfg.fire_flow_nodes and cfg.fire_flow_ls <= 0:
        issues.append(Issue("fire_no_flow", BLOCKER))
    return issues


@dataclass
class PressureLimit:
    """The best the network can do at its worst junction, with the largest pipes everywhere."""

    node: str
    best_m: float
    suggest_m: float
    certain: bool  # False with pumps or several sources: other sizes might do slightly better


def practical_limit(best_m: float) -> float:
    """A minimum pressure that leaves room for real head losses (multiple of 0.5 m)."""
    return max(0.0, math.floor((best_m - max(1.0, 0.08 * abs(best_m))) * 2) / 2)


def highest_possible_pressure(
    wn: wntr.network.WaterNetworkModel,
    catalog: Sequence[PipeSpec],
    config: SizingConfig,
    inp: bytes | None = None,
) -> PressureLimit | None:
    """Quick look (one simulation) at the highest minimum pressure this source allows."""
    cfg = copy.copy(config)
    cfg.fire_flow_nodes, cfg.fire_flow_ls = set(), 0.0
    sizer = _Sizer(wn, inp or model_to_inp(wn), catalog, cfg, None, None, None)
    try:
        sizer.explore_limits()
        nodes = np.flatnonzero(sizer.enforced)
        best = sizer.best_pressure[0][nodes]
        worst = int(np.argmin(best))
        value = float(best[worst])
        if value < NO_WATER_M:
            return None  # cut off, which has nothing to do with pipe sizes
        return PressureLimit(sizer.session.node_names[nodes[worst]], value, practical_limit(value), sizer.single_source)
    finally:
        sizer.close()


# ----------------------------------------------------------------------
# Public entry point
# ----------------------------------------------------------------------
def auto_size_network(
    wn_input: wntr.network.WaterNetworkModel,
    catalog: Sequence[PipeSpec],
    config: SizingConfig | None = None,
    on_iteration: Callable[[IterationRecord], None] | None = None,
    *,
    inp: bytes | None = None,
    on_progress: Callable[[str, float, float], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> SizingResult:
    """Choose a DN and a PN for every pipe.

    `inp` is the user's own file: when given, EPANET simulates exactly that text. `on_progress`
    receives (phase, highest velocity, lowest pressure). `should_stop` is polled between
    simulations; stopping after a valid design was found returns that design.
    """
    cfg = config or SizingConfig()
    problems = check_config(cfg, wn_input.junction_name_list)
    if problems:
        raise SizingError(problems)
    sizer = _Sizer(
        wn_input, inp or model_to_inp(wn_input), catalog, cfg, on_iteration, on_progress, should_stop
    )
    try:
        sizes, outcome = sizer.solve()
        from engine.report import build_result

        return build_result(sizer, sizes, outcome)
    finally:
        sizer.close()
