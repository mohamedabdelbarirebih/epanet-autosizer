"""Interactive map of a sized network, for the Studio."""

from __future__ import annotations

from html import escape
from typing import Any

import plotly.graph_objects as go

from engine import view
from engine.i18n import t
from engine.messages import INFO, NO_WATER_M, OK, PROBLEM, WARNING
from engine.project import Project
from engine.sizer import SizingResult

Point = tuple[float, float]

# What the colours can show: {choice: (column of the pipe report, column of the junction report)}
CHOICES: dict[str, tuple[str | None, str | None]] = {
    "state": (None, None),
    "dn": ("new_dn_mm", None),
    "velocity": ("peak_velocity_ms", None),
    "headloss": ("peak_headloss_m", None),
    "pmin": (None, "min_pressure_m"),
}
_TONES = {  # (light page, dark page)
    OK: ("#2B6CB0", "#6CB2F0"),
    INFO: ("#2B6CB0", "#6CB2F0"),
    WARNING: ("#8A5A00", "#E3B341"),
    PROBLEM: ("#C62828", "#FF7B72"),
}
# One hue; the end that stands out from the page is the high value
_RAMP = (
    ("#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96", "#0e3d7e"),
    ("#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7", "#cce3fd"),
)
_INK = ("#1F2328", "#E6E8EB")
_QUIET = ("#AAB2BB", "#5A6068")  # pipes, when the colours are about the junctions
_PAGE = ("#FFFFFF", "#1E1F22")
_DEVICE = ("#6B4FA0", "#B79CED")
_TANK = ("#0E7C86", "#4FC3CE")


def _along(line: list[Point], share: float) -> Point:
    """The point at `share` (0 to 1) of the length of a line."""
    lengths = [((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(line, line[1:])]
    target = share * sum(lengths)
    for (a, b), length in zip(zip(line, line[1:]), lengths):
        if length > 0 and target <= length:
            part = target / length
            return a[0] + part * (b[0] - a[0]), a[1] + part * (b[1] - a[1])
        target -= length
    return line[-1]


def _class_of(value: float, low: float, high: float, count: int) -> int:
    if not high > low:
        return count - 1
    return min(count - 1, max(0, int((value - low) / (high - low) * count)))


def network_figure(
    project: Project, result: SizingResult, lang: str, *, show: str = "state", names: bool = False, dark: bool = False
) -> go.Figure:
    """The network with one meaning for the colours; the width of a pipe always follows its DN."""
    mode = int(dark)
    wn = project.wn
    ink, ramp = _INK[mode], _RAMP[mode]
    pipe_column, node_column = CHOICES[show]
    pipes = {r["pipe_id"]: r for r in result.pipe_report.to_dict("records")}
    nodes = {r["node_id"]: r for r in result.node_report.to_dict("records")}
    lines: dict[str, list[Point]] = {}
    for name, link in wn.links():
        points = [link.start_node.coordinates, *(link.vertices or []), link.end_node.coordinates]
        lines[name] = [(float(x), float(y)) for x, y in points]
    figure = go.Figure()

    def number(value: float, digits: int, unit: str) -> str:
        if value != value or value < NO_WATER_M:
            return t("no_water", lang)
        text = f"{value:.{digits}f}"
        return f"{text.replace('.', ',') if lang == 'fr' else text} {unit}"

    def scale(values: list[float]) -> tuple[float, float]:
        real = [v for v in values if v == v and v >= NO_WATER_M]
        return (min(real), max(real)) if real else (0.0, 1.0)

    def color_bar(low: float, high: float) -> None:
        steps = [[(i + end) / len(ramp), c] for i, c in enumerate(ramp) for end in (0, 1)]
        figure.add_trace(go.Scatter(
            x=[None], y=[None], mode="markers", showlegend=False, hoverinfo="skip",
            marker={
                "color": [low], "cmin": low, "cmax": high if high > low else low + 1, "colorscale": steps,
                "showscale": True,
                "colorbar": {"title": {"text": t(f"metric_{show}", lang), "side": "right"}, "thickness": 12},
            },
        ))

    # -- pipes: one trace for each look, so large networks stay light
    low, high = scale([float(r[pipe_column]) for r in pipes.values()]) if pipe_column else (0.0, 1.0)
    biggest = max((float(r["new_dn_mm"]) for r in pipes.values()), default=1.0) or 1.0
    looks: dict[tuple[str, int], tuple[list[float | None], list[float | None]]] = {}
    places: list[Point] = []
    texts: list[str] = []
    bad: list[Point] = []
    for name, row in pipes.items():
        line = lines[name]
        tone, state = view.pipe_state(row)
        if pipe_column:
            color = ramp[_class_of(float(row[pipe_column]), low, high, len(ramp))]
        else:
            color = _TONES[tone][mode] if show == "state" else _QUIET[mode]
        width = 2 + round(4 * float(row["new_dn_mm"]) / biggest)
        xs, ys = looks.setdefault((color, width), ([], []))
        for x, y in line:
            xs.append(x)
            ys.append(y)
        xs.append(None)
        ys.append(None)
        text = "<br>".join((
            f"<b>{escape(t('col_pipe', lang))} {escape(name)}</b>", escape(str(row["pipe_spec"])),
            number(float(row["length_m"]), 1, "m"), number(float(row["peak_flow_ls"]), 2, "L/s"),
            number(float(row["peak_velocity_ms"]), 2, "m/s"), t(state, lang),
        ))
        for share in (0.25, 0.5, 0.75):
            places.append(_along(line, share))
            texts.append(text)
        if tone == PROBLEM and show == "state":
            bad.append(_along(line, 0.5))
    for (color, width), (xs, ys) in looks.items():
        figure.add_trace(go.Scatter(
            x=xs, y=ys, mode="lines", line={"color": color, "width": width}, hoverinfo="skip", showlegend=False
        ))
    if places:
        figure.add_trace(go.Scatter(
            x=[p[0] for p in places], y=[p[1] for p in places], mode="markers", hovertext=texts, hoverinfo="text",
            marker={"size": 14, "opacity": 0, "color": ink}, showlegend=False,
        ))

    # -- pumps and valves
    for group, key, symbol in ((wn.pump_name_list, "legend_pump", "triangle-up"), (wn.valve_name_list, "legend_valve", "diamond")):
        if not group:
            continue
        xs, ys = [], []
        for name in group:
            for x, y in lines[name]:
                xs.append(x)
                ys.append(y)
            xs.append(None)
            ys.append(None)
        figure.add_trace(go.Scatter(
            x=xs, y=ys, mode="lines", line={"color": _DEVICE[mode], "width": 2, "dash": "dash"}, hoverinfo="skip", showlegend=False
        ))
        middle = [_along(lines[n], 0.5) for n in group]
        figure.add_trace(go.Scatter(
            x=[p[0] for p in middle], y=[p[1] for p in middle], mode="markers", name=t(key, lang), hoverinfo="text",
            hovertext=[f"<b>{escape(t(key, lang))} {escape(n)}</b>" for n in group],
            marker={"symbol": symbol, "size": 13, "color": _DEVICE[mode], "line": {"color": _PAGE[mode], "width": 1.5}},
        ))

    # -- junctions
    size = 9 if len(nodes) < 300 else 5
    if nodes:
        low_n, high_n = scale([float(r[node_column]) for r in nodes.values()]) if node_column else (0.0, 1.0)
        good, wrong = [], []
        for name, row in nodes.items():
            tone, state = view.node_state(row)
            x, y = map(float, wn.get_node(name).coordinates)
            color = _PAGE[mode]
            if node_column:
                value = float(row[node_column])
                dry = value != value or value < NO_WATER_M
                color = _TONES[PROBLEM][mode] if dry else ramp[_class_of(value, low_n, high_n, len(ramp))]
            text = "<br>".join((
                f"<b>{escape(t('col_node', lang))} {escape(name)}</b>",
                f"{t('col_pmin', lang)[:-4]}: {number(float(row['min_pressure_m']), 1, 'm')}",
                f"{t('col_elevation', lang)[:-4]}: {number(float(row['elevation_m']), 1, 'm')}", t(state, lang),
            ))
            (wrong if tone == PROBLEM and show == "state" else good).append((x, y, color, text, name))
        for group, legend, symbol, extra in ((good, "tab_nodes", "circle", 0), (wrong, "map_low", "x", 3)):
            if group:
                figure.add_trace(go.Scatter(
                    x=[g[0] for g in group], y=[g[1] for g in group], name=t(legend, lang),
                    mode="markers+text" if names else "markers", text=[escape(g[4]) for g in group],
                    textposition="top right", hovertext=[g[3] for g in group], hoverinfo="text",
                    marker={
                        "symbol": symbol, "size": size + extra,
                        "color": _TONES[PROBLEM][mode] if symbol == "x" else [g[2] for g in group],
                        "line": {"color": ink if symbol == "circle" else _PAGE[mode], "width": 1},
                    },
                ))
        if node_column:
            color_bar(low_n, high_n)
    if pipe_column:
        color_bar(low, high)
    if bad:
        figure.add_trace(go.Scatter(
            x=[p[0] for p in bad], y=[p[1] for p in bad], mode="markers", name=t("map_bad_pipe", lang), hoverinfo="skip",
            marker={"symbol": "x", "size": 10, "color": _TONES[PROBLEM][mode], "line": {"color": _PAGE[mode], "width": 1}},
        ))

    # -- sources
    for group, key, color, symbol in (
        (wn.reservoir_name_list, "legend_reservoir", ink, "square"), (wn.tank_name_list, "legend_tank", _TANK[mode], "hexagon"),
    ):
        if group:
            points = [tuple(map(float, wn.get_node(n).coordinates)) for n in group]
            figure.add_trace(go.Scatter(
                x=[p[0] for p in points], y=[p[1] for p in points], name=t(key, lang), hoverinfo="text",
                mode="markers+text" if names else "markers", text=[escape(n) for n in group], textposition="top right",
                hovertext=[f"<b>{escape(t(key, lang))} {escape(n)}</b>" for n in group],
                marker={"symbol": symbol, "size": 15, "color": color, "line": {"color": _PAGE[mode], "width": 1.5}},
            ))

    axis: dict[str, Any] = {"visible": False}
    figure.update_layout(
        height=620, dragmode="pan", hovermode="closest", margin={"l": 10, "r": 10, "t": 40, "b": 10},
        xaxis=axis | {"scaleanchor": "y", "scaleratio": 1}, yaxis=axis,
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.0, "xanchor": "left", "x": 0.0},
    )
    return figure
