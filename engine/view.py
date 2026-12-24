"""Everything the dialog and the Studio share: rules typed by the user, verdict, tables.

Nothing here depends on a graphical toolkit, so both interfaces behave the same and the logic can be
tested without a window.
"""

from __future__ import annotations

import logging
import math
import traceback
from collections import deque
from dataclasses import dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import pandas as pd

from catalogs.presets import CATALOG_PRESETS, CatalogError, PipeSpec, get_full_catalog, load_catalog_csv
from engine.hydraulics import EpanetError
from engine.i18n import get_settings_path, t
from engine.messages import BLOCKER, INFO, NO_WATER_M, OK, PROBLEM, WARNING, Issue
from engine.project import Project, epanet_issue, model_to_inp, open_network
from engine.sample_network import create_sample_network
from engine.sizer import PressureLimit, SizingConfig, SizingResult, check_config, setting_range

UNITS = {
    "p_min": "m", "v_max": "m/s", "d_min_mm": "mm", "v_min": "m/s", "p_max": "m", "min_pn_bar": "bar",
    "pn_safety_factor": "\u00d7", "pn_margin_bar": "bar", "fire_flow_ls": "L/s", "fire_flow_p_min": "m",
    "fire_duration_h": "h",
}
MAIN_FIELDS = ("p_min", "v_max", "d_min_mm")
FIRE_FIELDS = ("fire_flow_ls", "fire_flow_p_min", "fire_duration_h")
PN_FIELDS = ("min_pn_bar", "pn_safety_factor", "pn_margin_bar")
ADVISORY_FIELDS = ("v_min", "p_max")
NUMBER_FIELDS = MAIN_FIELDS + FIRE_FIELDS + PN_FIELDS + ADVISORY_FIELDS
SWITCHES = ("check_static_pressure_for_pn", "demand_nodes_only", "update_roughness", "fire_use_reserve")
ADVANCED_FIELDS = PN_FIELDS + ADVISORY_FIELDS

# Values that differ from the defaults of `SizingConfig`
PRESETS: dict[str, dict[str, float]] = {
    "standard": {},
    "rural": {"p_min": 10.0, "v_max": 1.8, "d_min_mm": 50.0, "v_min": 0.2, "p_max": 80.0},
    "fire": {"d_min_mm": 90.0, "v_max": 2.0, "fire_flow_ls": 17.0, "fire_flow_p_min": 10.0},
}
FIRE_FLOW_DEFAULT = 17.0


# ----------------------------------------------------------------------
# Rules
# ----------------------------------------------------------------------
@dataclass
class Rules:
    """What the user typed or ticked, exactly as it stands in the window."""

    numbers: dict[str, str] = field(default_factory=dict)
    switches: dict[str, bool] = field(default_factory=dict)
    fire: bool = False
    hydrants: set[str] = field(default_factory=set)
    fixed_pipes: set[str] = field(default_factory=set)

    @classmethod
    def preset(cls, name: str) -> "Rules":
        defaults = {f.name: f.default for f in fields(SizingConfig)}
        values = defaults | {"fire_flow_ls": FIRE_FLOW_DEFAULT} | PRESETS[name]
        return cls(
            numbers={k: f"{values[k]:g}" for k in NUMBER_FIELDS},
            switches={k: bool(defaults[k]) for k in SWITCHES},
            fire=name == "fire",
        )

    def matching_preset(self) -> str | None:
        """The preset these rules correspond to, if any."""
        for name in PRESETS:
            other = Rules.preset(name)
            keys = [k for k in NUMBER_FIELDS if self.fire or k not in FIRE_FIELDS]
            same = all(parse_number(self.numbers.get(k, "")) == parse_number(other.numbers[k]) for k in keys)
            if same and self.fire == other.fire and self.switches == other.switches:
                return name
        return None


def parse_number(text: Any) -> float | None:
    """A number typed by a person: `1,5`, ` 20 ` and `20 m` are all fine."""
    if isinstance(text, (int, float)):
        return float(text) if math.isfinite(text) else None
    cleaned = "".join(str(text).split()).replace(",", ".").rstrip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ/\u00d7%")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def read_rules(
    rules: Rules, project: Project, lang: str
) -> tuple[SizingConfig | None, dict[str, str], list[Issue]]:
    """(config, error of each field, other problems). `config` is None when something is wrong."""
    errors: dict[str, str] = {}
    values: dict[str, float] = {}
    active = [f for f in NUMBER_FIELDS if rules.fire or f not in FIRE_FIELDS]
    for name in active:
        label = t(name, lang)
        number = parse_number(rules.numbers.get(name, ""))
        low, high = setting_range(name)
        if number is None:
            errors[name] = Issue("setting_not_number", BLOCKER, {"label": label}).title(lang)
        elif not low <= number <= high:
            errors[name] = Issue(
                "setting_range", BLOCKER, {"label": label, "low": float(low), "high": float(high)}
            ).title(lang)
        else:
            values[name] = number
    # The notices are only advice, so they follow the real rules instead of blocking them
    if "v_max" in values and values.get("v_min", 0.0) >= values["v_max"]:
        values["v_min"] = values["v_max"] / 2
    if "p_min" in values and values.get("p_max", math.inf) <= values["p_min"]:
        values["p_max"] = values["p_min"] + 10.0
    if errors:
        return None, errors, []
    config = SizingConfig(**values, **rules.switches)
    config.fixed_pipes = {p for p in rules.fixed_pipes if p in set(project.wn.pipe_name_list)}
    if rules.fire:
        config.fire_flow_nodes = {n for n in rules.hydrants if n in set(project.wn.junction_name_list)}
    problems = check_config(config, project.wn.junction_name_list, {n: t(n, lang) for n in NUMBER_FIELDS})
    return (None if problems else config), {}, problems


def suggest_hydrants(project: Project, count: int = 2) -> list[str]:
    """The hardest places for a fire: the highest junction, then the one farthest from a source."""
    wn = project.wn
    junctions = [n for n in wn.junction_name_list if _uses_water(wn.get_node(n))] or wn.junction_name_list
    if not junctions:
        return []
    highest = max(junctions, key=lambda n: float(wn.get_node(n).elevation))
    neighbours: dict[str, list[str]] = {}
    for _, link in wn.links():
        neighbours.setdefault(link.start_node_name, []).append(link.end_node_name)
        neighbours.setdefault(link.end_node_name, []).append(link.start_node_name)
    queue = deque(wn.reservoir_name_list + wn.tank_name_list)
    order = {n: 0 for n in queue}
    while queue:
        here = queue.popleft()
        for other in neighbours.get(here, []):
            if other not in order:
                order[other] = order[here] + 1
                queue.append(other)
    farthest = sorted(junctions, key=lambda n: -order.get(n, 0))
    chosen = [highest] + [n for n in farthest if n != highest]
    return chosen[:count]


def _uses_water(junction: Any) -> bool:
    return any(float(d.base_value) > 0 for d in junction.demand_timeseries_list)


def limit_hint(limit: PressureLimit | None, p_min: float | None, lang: str) -> tuple[str, str, float | None]:
    """(tone, text, value to propose) about the pressure the source can give."""
    if limit is None or p_min is None:
        return INFO, "", None
    values = {"best": float(limit.best_m), "node": limit.node, "pmin": float(p_min)}
    propose = limit.suggest_m if limit.suggest_m >= 1 else None
    if p_min > limit.best_m:
        return PROBLEM, t("limit_bad", lang, **values), propose
    if p_min > limit.suggest_m:
        return WARNING, t("limit_tight", lang, **values), propose
    return OK, t("limit_ok", lang, **values), None


# ----------------------------------------------------------------------
# Catalogue
# ----------------------------------------------------------------------
def catalogue_choices(lang: str) -> dict[str, str]:
    """{key: name shown} of the built-in catalogues."""
    choices = {"full": t("catalogue_full", lang)}
    for key, specs in CATALOG_PRESETS.items():
        choices[key] = t("catalogue_pn", lang, pn=specs[0].pn)
    return choices


def get_catalogue(key: str) -> list[PipeSpec]:
    return get_full_catalog() if key == "full" else list(CATALOG_PRESETS[key])


def open_catalogue(path: str | Path, lang: str) -> list[PipeSpec]:
    """Read a CSV catalogue; raises `CatalogError` with a text in the user's language."""
    try:
        return load_catalog_csv(path)
    except CatalogError:
        raise
    except OSError as exc:
        reason = f"{Path(path).name}: {exc.strerror or exc}"
        raise CatalogError(reason, reason) from exc
    except Exception as exc:
        log_exception(exc)
        raise CatalogError("it is not a CSV table", "ce n'est pas un tableau CSV") from exc


# ----------------------------------------------------------------------
# Network
# ----------------------------------------------------------------------
def plural(key: str, count: int, lang: str) -> str:
    """The right form of a text written `singular|plural`."""
    one, many = t(key, lang).split("|")
    return one if count == 1 or (lang == "fr" and count == 0) else many


def network_summary(project: Project, lang: str) -> str:
    wn = project.wn
    parts = []
    for names, key in (
        (wn.junction_name_list, "n_junctions"), (wn.pipe_name_list, "n_pipes"),
        (wn.reservoir_name_list, "n_sources"), (wn.tank_name_list, "n_tanks"),
        (wn.pump_name_list, "n_pumps"), (wn.valve_name_list, "n_valves"),
    ):
        if names:
            parts.append(f"{len(names)} {plural(key, len(names), lang)}")
    hours = float(wn.options.time.duration) / 3600
    parts.append(t("duration_hours", lang, hours=float(hours)) if hours > 0 else t("snapshot", lang))
    return "  \u00b7  ".join(parts)


def example_project(lang: str) -> Project:
    """A small network to discover the tool with."""
    return open_network(model_to_inp(create_sample_network()), t("example_name", lang) + ".inp")


def has_map(project: Project) -> bool:
    points = {tuple(node.coordinates or (0, 0)) for _, node in project.wn.nodes()}
    return len(points) > 1


# ----------------------------------------------------------------------
# Result
# ----------------------------------------------------------------------
@dataclass
class Verdict:
    tone: str  # OK, PROBLEM or BLOCKER
    title: str
    text: str


def verdict(result: SizingResult, lang: str) -> Verdict:
    if not result.reliable:
        return Verdict(BLOCKER, t("verdict_unreliable", lang), t("verdict_unreliable_text", lang))
    if not result.feasible:
        count = max(1, sum(i.severity in (PROBLEM, BLOCKER) for i in result.issues))
        return Verdict(PROBLEM, plural("verdict_bad", count, lang).format(n=count), t("verdict_bad_text", lang))
    if any(i.severity == WARNING for i in result.issues):
        return Verdict(OK, t("verdict_ok", lang), t("verdict_warn_text", lang))
    return Verdict(OK, t("verdict_ok", lang), t("verdict_ok_text", lang))


@dataclass
class Tile:
    label: str
    value: str
    note: str
    tone: str


def _number(value: float, digits: int, lang: str) -> str:
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if lang == "fr" else text


def _pressure(value: float, lang: str) -> str:
    return t("no_water", lang) if value < NO_WATER_M or not math.isfinite(value) else f"{_number(value, 1, lang)} m"


def tiles(result: SizingResult, config: SizingConfig, lang: str) -> list[Tile]:
    """The figures that sum up a result."""
    def rule(sign: str, value: float, unit: str) -> str:
        return t("kpi_rule", lang, value=f"{sign} {value:g} {unit}".replace(".", "," if lang == "fr" else "."))

    low = result.min_pressure_m
    out = [
        Tile(t("kpi_pmin", lang), _pressure(low, lang), rule("\u2265", config.p_min, "m"),
             OK if low >= config.p_min - 1e-3 else PROBLEM),
        Tile(t("kpi_vmax", lang), f"{_number(result.max_velocity_ms, 2, lang)} m/s",
             rule("\u2264", config.v_max, "m/s"), OK if result.velocity_feasible else PROBLEM),
    ]
    if result.fire_min_pressure_m is not None:
        fire = result.fire_min_pressure_m
        out.append(Tile(t("kpi_fire", lang), _pressure(fire, lang), rule("\u2265", config.fire_flow_p_min, "m"),
                        OK if fire >= config.fire_flow_p_min - 1e-3 else PROBLEM))
    sized = result.pipe_report[result.pipe_report["mode"] == "sized"]
    total = len(result.pipe_report)
    diameters = sorted(sized["new_dn_mm"].unique())
    span = f"DN{diameters[0]:g}" + (f" \u2013 {diameters[-1]:g}" if len(diameters) > 1 else "")
    out.append(Tile(t("kpi_dn", lang), span, f"{len(sized)} / {total} {plural('n_pipes', total, lang)}", INFO))
    return out


def pipe_state(row: Any) -> tuple[str, str]:
    """(tone, text key) of a row of `pipe_report`."""
    if row["pn_status"] == "PN_EXCEEDED":
        return PROBLEM, "state_pn"
    if row["velocity_status"] == "HIGH_V":
        return PROBLEM, "state_fast"
    if row["mode"] == "fixed":
        return INFO, "state_fixed"
    return {"NO_FLOW": (WARNING, "state_idle"), "LOW_V": (INFO, "state_slow")}.get(
        row["velocity_status"], (OK, "state_ok")
    )


def node_state(row: Any) -> tuple[str, str]:
    """(tone, text key) of a row of `node_report`."""
    states = {
        "NO_WATER": (PROBLEM, "state_dry"), "LOW_P": (PROBLEM, "state_low"), "NEG_P": (PROBLEM, "state_low"),
        "HIGH_P": (INFO, "state_high"), "SUCTION": (WARNING, "state_suction"),
    }
    default = (OK, "state_ok") if row["enforced"] else (INFO, "state_free")
    return states.get(row["pressure_status"], default)


def pipe_table(result: SizingResult, lang: str) -> pd.DataFrame:
    """Pipe report with the columns and words a person reads."""
    report = result.pipe_report
    return pd.DataFrame({
        t("col_pipe", lang): report["pipe_id"],
        t("col_from", lang): report["start_node"],
        t("col_to", lang): report["end_node"],
        t("col_length", lang): report["length_m"],
        t("col_old", lang): report["old_inner_mm"],
        t("col_new", lang): report["pipe_spec"],
        t("col_state", lang): [t(pipe_state(r)[1], lang) for r in report.to_dict("records")],
        t("col_inner", lang): report["new_inner_mm"],
        t("col_flow", lang): report["peak_flow_ls"],
        t("col_velocity", lang): report["peak_velocity_ms"],
        t("col_headloss", lang): report["peak_headloss_m"],
        t("col_pressure_bar", lang): report["max_pressure_bar"],
    })


def node_table(result: SizingResult, lang: str) -> pd.DataFrame:
    report = result.node_report
    return pd.DataFrame({
        t("col_node", lang): report["node_id"],
        t("col_elevation", lang): report["elevation_m"],
        t("col_demand", lang): report["peak_demand_ls"],
        t("col_pmin", lang): report["min_pressure_m"],
        t("col_pmax", lang): report["max_pressure_m"],
        t("col_state", lang): [t(node_state(r)[1], lang) for r in report.to_dict("records")],
    })


def length_table(result: SizingResult, lang: str) -> pd.DataFrame:
    """Metres needed of each commercial pipe."""
    sized = result.pipe_report[result.pipe_report["mode"] == "sized"]
    groups = sized.groupby("pipe_spec", sort=False).agg(
        dn=("new_dn_mm", "first"), pn=("new_pn", "first"), count=("pipe_id", "size"), length=("length_m", "sum")
    )
    groups["bar"] = groups["pn"].str.extract(r"([\d.]+)", expand=False).astype(float)
    groups = groups.sort_values(["dn", "bar"]).reset_index()
    return pd.DataFrame({
        t("col_new", lang): groups["pipe_spec"],
        t("col_count", lang): groups["count"],
        t("col_length", lang): groups["length"].round(1),
    })


def csv_bytes(table: pd.DataFrame, lang: str) -> bytes:
    """CSV that Excel opens directly, with accents and the decimals of the language."""
    separator, decimal = (";", ",") if lang == "fr" else (",", ".")
    return table.to_csv(index=False, sep=separator, decimal=decimal).encode("utf-8-sig")


# ----------------------------------------------------------------------
# Unexpected errors
# ----------------------------------------------------------------------
def log_path() -> Path:
    return get_settings_path().parent / "errors.log"


def log_exception(exc: BaseException) -> Path:
    """Keep the technical details of an unexpected error, without ever failing itself."""
    path = log_path()
    details = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 1_000_000:
            path.unlink()
        with path.open("a", encoding="utf-8") as log:
            log.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{details}")
    except OSError:
        logging.getLogger(__name__).error("%s", details)
    return path


def explain(exc: BaseException) -> list[Issue]:
    """What to tell the user about any exception."""
    issues: Sequence[Issue] | None = getattr(exc, "issues", None)
    if issues:
        return list(issues)
    issue = getattr(exc, "issue", None)
    if isinstance(issue, Issue):
        return [issue]
    if isinstance(exc, EpanetError):
        log_exception(exc)
        return [epanet_issue(exc.code, exc.details)]
    if isinstance(exc, MemoryError):
        log_exception(exc)
        return [Issue("out_of_memory", BLOCKER)]
    return [Issue("unexpected", BLOCKER, {"log": str(log_exception(exc))})]
