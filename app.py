"""EPANET Auto-Sizer Studio: the same three steps as the desktop window, in the browser.

Run with `streamlit run app.py -- --input network.inp`. The shared logic is in `engine.view`.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

import streamlit as st

from catalogs.presets import CatalogError, PipeSpec, catalog_to_dataframe, dataframe_to_catalog, read_catalog_csv
from engine import view
from engine.about import AUTHOR, EMAIL, LINKEDIN
from engine.checks import check_project, is_blocked
from engine.epanet_launcher import find_epanet_exe, open_in_epanet
from engine.i18n import get_language, set_language, t
from engine.job import SizingJob
from engine.messages import BLOCKER, INFO, OK, PROBLEM, WARNING, Issue
from engine.plotter import CHOICES, network_figure
from engine.project import Project, load_project, open_network, save_result
from engine.sizer import highest_possible_pressure, setting_range

ICONS = {
    OK: ":green[:material/check_circle:]", INFO: ":gray[:material/info:]", WARNING: ":yellow[:material/warning:]",
    PROBLEM: ":red[:material/error:]", BLOCKER: ":red[:material/block:]",
}
STEPS = ("network", "rules", "result")
STEP_SIZES = {"v_max": 0.1, "v_min": 0.05, "pn_safety_factor": 0.05, "fire_duration_h": 0.5}
OWN = "own"
ss = st.session_state


def plain(text: Any) -> str:
    """Names and paths shown literally, even when they contain Markdown signs."""
    return re.sub(r"([\\`*_\[\]$:~#|<>])", r"\\\1", str(text)).replace("\n", "  \n")


def input_path() -> Path | None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--input", "-i", default=None)
    value = parser.parse_known_args(sys.argv[1:])[0].input
    return Path(value).resolve() if value else None


# ----------------------------------------------------------------------
# State
# ----------------------------------------------------------------------
def use_preset(name: str) -> None:
    rules = view.Rules.preset(name)
    for key, value in rules.numbers.items():
        ss[f"n_{key}"] = float(value)
    for key, on in rules.switches.items():
        ss[f"s_{key}"] = on
    ss["fire"] = rules.fire
    fill_hydrants()


def fill_hydrants() -> None:
    if ss["fire"] and not ss["hydrants"] and ss["project"] is not None:
        ss["hydrants"] = view.suggest_hydrants(ss["project"])


def use_project(opener: Callable[[], Project]) -> None:
    """Open and check a network, and forget everything about the previous one."""
    ss["job"], ss["notice"], ss["problems"], ss["errors"] = None, None, [], {}
    ss["hydrants"], ss["fixed"], ss["project"], ss["checks"] = [], [], None, []
    try:
        project = opener()
        ss["checks"] = check_project(project)
        ss["project"] = project
    except Exception as exc:
        ss["checks"] = view.explain(exc)
    fill_hydrants()


def initialise() -> None:
    if "step" in ss:
        return
    ss["lang"] = get_language()
    ss["lang_choice"] = ss["lang"].upper()
    ss["step"], ss["upload_id"], ss["own_catalogue"], ss["own_error"] = "network", None, None, None
    ss["project"], ss["hydrants"], ss["fixed"], ss["catalogue"] = None, [], [], "full"
    ss["job"], ss["notice"], ss["problems"], ss["errors"], ss["checks"] = None, None, [], {}, []
    use_preset("standard")
    path = input_path()
    if path is not None:
        use_project(lambda: load_project(path))


def current_rules() -> view.Rules:
    return view.Rules(
        numbers={k: "" if ss[f"n_{k}"] is None else str(ss[f"n_{k}"]) for k in view.NUMBER_FIELDS},
        switches={k: bool(ss[f"s_{k}"]) for k in view.SWITCHES},
        fire=bool(ss["fire"]), hydrants=set(ss["hydrants"]), fixed_pipes=set(ss["fixed"]),
    )


def current_catalogue() -> list[PipeSpec]:
    if ss["catalogue"] == OWN and ss["own_catalogue"]:
        return ss["own_catalogue"][1]
    return view.get_catalogue("full" if ss["catalogue"] == OWN else ss["catalogue"])


def go(step: str) -> None:
    ss["step"] = step


def start() -> None:
    if ss["project"] is None or (ss["job"] is not None and ss["job"].running):
        return
    config, ss["errors"], ss["problems"] = view.read_rules(current_rules(), ss["project"], ss["lang"])
    ss["notice"] = None
    if config is None:
        ss["step"] = "rules"
        return
    ss["job"] = SizingJob(ss["project"], current_catalogue(), config).start()
    ss["step"] = "result"


def start_with(p_min: float) -> None:
    ss["n_p_min"] = float(p_min)
    start()


def set_p_min(value: float) -> None:
    ss["n_p_min"] = float(value)


def change_language() -> None:
    if ss["lang_choice"]:
        ss["lang"] = set_language(ss["lang_choice"].lower())


initialise()
st.set_page_config(page_title=t("studio_title", ss["lang"]), page_icon=":material/water_drop:", layout="wide")
# Values of the steps that are not on screen must survive
for _key in [*(f"n_{k}" for k in view.NUMBER_FIELDS), *(f"s_{k}" for k in view.SWITCHES), "fire", "hydrants", "fixed", "catalogue"]:
    ss[_key] = ss[_key]
lang: str = ss["lang"]


# ----------------------------------------------------------------------
# Pieces
# ----------------------------------------------------------------------
def finding(issue: Issue, key: str) -> None:
    with st.container(horizontal=True, vertical_alignment="top", gap="small"):
        st.markdown(ICONS[issue.severity], width="content")
        with st.container(gap="xsmall"):
            st.markdown(f"**{plain(issue.title(lang))}**")
            advice = issue.advice(lang)
            if advice:
                st.caption(plain(advice))
            if issue.fix is not None and issue.fix[0] == "p_min":
                st.button(
                    t("fix_p_min", lang, value=issue.fix[1]), key=f"fix_{key}", icon=":material/replay:",
                    on_click=start_with, args=(issue.fix[1],),
                )


def callout(tone: str, title: str, text: str) -> None:
    show = {OK: st.success, WARNING: st.warning, INFO: st.info}.get(tone, st.error)
    icon = {OK: "check_circle", WARNING: "warning", INFO: "info", BLOCKER: "block"}.get(tone, "error")
    show(plain(text), title=plain(title), icon=f":material/{icon}:")


def number(name: str, help_key: str | None = None) -> None:
    low, high = setting_range(name)
    label = t(name, lang) + ("" if view.UNITS[name] == "\u00d7" else f" ({view.UNITS[name]})")
    st.number_input(
        label, min_value=float(low), max_value=float(high), step=float(STEP_SIZES.get(name, 1.0)), format="%g",
        key=f"n_{name}", help=t(help_key, lang) if help_key else None,
    )
    if name in ss["errors"]:
        st.markdown(f":red[{plain(ss['errors'][name])}]")


# ----------------------------------------------------------------------
# Step 1: network
# ----------------------------------------------------------------------
def network_page() -> None:
    st.subheader(t("open_title", lang))
    st.caption(t("open_help", lang))
    uploaded = st.file_uploader(t("upload_label", lang), type=["net", "inp"], key="upload")
    if uploaded is None:
        ss["upload_id"] = None
    elif uploaded.file_id != ss["upload_id"]:
        ss["upload_id"] = uploaded.file_id
        with st.spinner(t("loading", lang)):
            use_project(lambda: open_network(uploaded.getvalue(), uploaded.name))
        st.rerun()
    path = input_path()
    with st.container(horizontal=True):
        st.button(
            t("try_example", lang), key="example", icon=":material/science:",
            on_click=use_project, args=(lambda: view.example_project(lang),),
        )
        if path is not None:
            st.button(
                f"{t('reload', lang)} {plain(path.name)}", key="reload", icon=":material/refresh:",
                on_click=use_project, args=(lambda: load_project(path),),
            )
    project: Project | None = ss["project"]
    if project is None:
        for issue in ss["checks"]:
            callout(BLOCKER, t("cannot_open", lang), issue.text(lang))
        return
    with st.container(border=True):
        st.subheader(plain(project.name))
        st.caption(plain(view.network_summary(project, lang)))
        blocked = is_blocked(ss["checks"])
        notes = any(i.severity in (WARNING, PROBLEM) for i in ss["checks"])
        if blocked:
            st.error(t("checks_blocked", lang), icon=":material/block:")
        elif notes:
            st.warning(t("checks_attention", lang), icon=":material/warning:")
        else:
            st.success(t("checks_ready", lang), icon=":material/check_circle:")
        for index, issue in enumerate(ss["checks"]):
            finding(issue, f"check{index}")
        st.button(
            t("next_rules", lang), key="next", type="primary", icon=":material/arrow_forward:", icon_position="right",
            disabled=blocked, on_click=go, args=("rules",),
        )


# ----------------------------------------------------------------------
# Step 2: rules
# ----------------------------------------------------------------------
@st.cache_data(show_spinner=False, max_entries=50)
def pressure_limit(_project: Project, _catalogue: list[PipeSpec], _config: Any, identity: str) -> Any:
    try:
        return highest_possible_pressure(_project.wn, _catalogue, _config, _project.inp)
    except Exception as exc:
        view.log_exception(exc)
        return None


def catalogue_box() -> None:
    choices = view.catalogue_choices(lang)
    if ss["own_catalogue"]:
        name, specs = ss["own_catalogue"]
        choices[OWN] = t("catalogue_loaded", lang, name=name, n=len(specs))
    else:
        choices[OWN] = t("catalogue_own", lang)
    st.selectbox(t("catalogue", lang), list(choices), format_func=choices.__getitem__, key="catalogue")
    if ss["catalogue"] == OWN:
        table = st.file_uploader("CSV", type=["csv"], key="catalogue_file")
        if table is not None and table.file_id != ss.get("catalogue_id"):
            ss["catalogue_id"] = table.file_id
            try:
                specs = dataframe_to_catalog(read_catalog_csv(io.BytesIO(table.getvalue())))
                ss["own_catalogue"], ss["own_error"] = (table.name, specs), None
            except CatalogError as exc:
                ss["own_catalogue"], ss["own_error"] = None, exc
            except Exception as exc:
                view.log_exception(exc)
                ss["own_catalogue"] = None
                ss["own_error"] = CatalogError("it is not a CSV table", "ce n'est pas un tableau CSV")
            st.rerun()
        if ss["own_error"] is not None:
            st.error(plain(ss["own_error"].text(lang)), icon=":material/error:")
        if not ss["own_catalogue"]:
            st.caption(t("catalogue_waiting", lang))
    st.download_button(
        t("catalogue_download", lang), key="catalogue_download", icon=":material/download:", on_click="ignore",
        data=catalog_to_dataframe(current_catalogue()).to_csv(index=False).encode("utf-8-sig"),
        file_name="catalogue.csv", mime="text/csv", type="tertiary",
    )


def rules_page() -> None:
    project: Project = ss["project"]
    st.subheader(t("rules_title", lang))
    chosen = current_rules().matching_preset()
    for column, name in zip(st.columns(len(view.PRESETS)), view.PRESETS):
        with column.container(border=True, height="stretch"):
            st.markdown(f"**{t(f'preset_{name}', lang)}**")
            st.caption(t(f"preset_{name}_help", lang))
            st.button(
                t("preset_used" if chosen == name else "preset_use", lang), key=f"preset_{name}", width="stretch",
                type="primary" if chosen == name else "secondary", on_click=use_preset, args=(name,),
            )
    for index, issue in enumerate(ss["problems"]):
        finding(issue, f"problem{index}")

    with st.container(border=True):
        for column, name in zip(st.columns(3), view.MAIN_FIELDS):
            with column:
                number(name, f"{name}_help")
        hint = st.container()

    with st.container(border=True):
        st.toggle(f"**{t('fire_switch', lang)}**", key="fire", on_change=fill_hydrants)
        st.caption(t("fire_help", lang))
        if ss["fire"]:
            for column, name in zip(st.columns(3), view.FIRE_FIELDS):
                with column:
                    number(name)
            st.multiselect(
                t("hydrants", lang), project.wn.junction_name_list, key="hydrants", help=t("hydrants_prompt", lang),
                placeholder=t("hydrants_none", lang), max_selections=200,
            )
            st.toggle(t("fire_use_reserve", lang), key="s_fire_use_reserve")

    wrong = bool(set(ss["errors"]) & set(view.ADVANCED_FIELDS))
    with st.expander(t("more_settings", lang), expanded=wrong, key="more", icon=":material/tune:"):
        left, middle, right = st.columns(3)
        with left:
            st.markdown(f"**{t('group_catalog', lang)}**")
            catalogue_box()
            st.multiselect(
                t("fixed_pipes", lang), project.wn.pipe_name_list, key="fixed", help=t("fixed_prompt", lang),
                placeholder=t("fixed_none", lang),
            )
            st.toggle(t("update_roughness", lang), key="s_update_roughness")
        with middle:
            st.markdown(f"**{t('group_pn', lang)}**")
            for name in view.PN_FIELDS:
                number(name)
            st.toggle(t("check_static_pressure_for_pn", lang), key="s_check_static_pressure_for_pn")
        with right:
            st.markdown(f"**{t('group_advisory', lang)}**")
            for name in view.ADVISORY_FIELDS:
                number(name)
            st.toggle(t("demand_nodes_only", lang), key="s_demand_nodes_only")

    waiting_catalogue = ss["catalogue"] == OWN and not ss["own_catalogue"]
    with st.container(horizontal=True, horizontal_alignment="distribute"):
        st.button(t("back", lang), key="back", icon=":material/arrow_back:", on_click=go, args=("network",))
        st.button(
            t("run", lang), key="run", type="primary", icon=":material/play_arrow:", on_click=start,
            disabled=waiting_catalogue,
        )

    # Last, because it needs simulations: the page above is already usable
    with hint:
        rules = current_rules()
        rules.fire = False
        config, _, _ = view.read_rules(rules, project, lang)
        if config is None:
            return
        catalogue = current_catalogue()
        identity = f"{hash(project.inp)}|{config}|{hash(tuple(catalogue))}"
        with st.spinner(t("limit_unknown", lang)):
            limit = pressure_limit(project, catalogue, config, identity)
        tone, text, value = view.limit_hint(limit, config.p_min, lang)
        if text:
            with st.container(horizontal=True, vertical_alignment="center"):
                st.markdown(f"{ICONS[tone]} {plain(text)}")
                if value is not None:
                    st.button(t("use_value", lang, value=value), key="use_value", on_click=set_p_min, args=(value,))


# ----------------------------------------------------------------------
# Step 3: result
# ----------------------------------------------------------------------
@st.fragment(run_every=0.5)
def running_box(job: SizingJob) -> None:
    if not job.running:
        st.rerun()
    st.subheader(t("running_title", lang))
    seconds = time.monotonic() - job.started
    st.progress(1 - 1 / (1 + seconds / 8), text=f"{t(f'phase_{job.phase}', lang)} \u00b7 {seconds:.0f} s")
    st.caption(t("running_note", lang))
    st.button(
        t("stopping" if job.stopping else "stop", lang), key="stop", icon=":material/stop_circle:",
        disabled=job.stopping, on_click=job.stop,
    )


def save_and_open() -> None:
    job: SizingJob = ss["job"]
    project = job.project
    assert project.path is not None and job.result is not None
    try:
        report = save_result(project, job.result, project.path.parent / project.default_save_name())
        if report.issue is not None:
            ss["notice"] = (BLOCKER, report.issue.text(lang))
            return
        lines = [t("saved", lang, name=str(report.path))]
        if report.backup is not None:
            lines.append(t("saved_backup", lang, name=report.backup.name))
        else:
            lines.append(t("saved_original_safe", lang))
        opened = open_in_epanet(report.path) if find_epanet_exe() else None
        if opened is None:
            lines.append(t("saved_no_epanet", lang))
        ss["notice"] = (OK if opened is not None else WARNING, "\n".join(lines))
    except Exception as exc:
        ss["notice"] = (PROBLEM, view.explain(exc)[0].text(lang))


def result_page() -> None:
    job: SizingJob | None = ss["job"]
    if job is None:
        return
    if job.running:
        running_box(job)
        return
    result = job.result
    if result is None:
        for issue in job.issues:
            callout(issue.severity, issue.title(lang), issue.advice(lang) or " ")
        st.button(t("change_rules", lang), key="change", icon=":material/arrow_back:", on_click=go, args=("rules",))
        return

    judged = view.verdict(result, lang)
    callout(judged.tone, judged.title, judged.text)
    tiles = view.tiles(result, job.config, lang)
    for column, tile in zip(st.columns(len(tiles)), tiles):
        with column.container(border=True, height="stretch"):
            st.metric(tile.label, tile.value)
            st.caption(f"{ICONS[tile.tone] if tile.tone in (OK, PROBLEM) else ''} {plain(tile.note)}".strip())
    if ss["notice"] is not None:
        tone, text = ss["notice"]
        first, _, rest = text.partition("\n")
        callout(tone, first, rest or " ")

    with st.container(horizontal=True):
        st.button(t("change_rules", lang), key="change", icon=":material/arrow_back:", on_click=go, args=("rules",))
        st.download_button(
            t("download_inp", lang), data=job.sized or b"", key="download_inp", type="primary", on_click="ignore",
            file_name=job.project.default_save_name(), mime="text/plain", icon=":material/download:",
            disabled=job.sized is None,
        )
        if job.project.path is not None:
            st.button(
                t("save_open", lang), key="save_open", icon=":material/open_in_new:", on_click=save_and_open,
                disabled=job.sized is None,
            )
    if job.sized is None:
        for index, issue in enumerate(job.issues):
            finding(issue, f"file{index}")
        if not result.reliable:
            st.caption(t("save_unreliable", lang))
    elif not result.feasible:
        st.caption(t("download_with_problems", lang))

    todo = sum(i.severity != OK for i in result.issues)
    names = {
        "todo": f"{t('tab_todo', lang)} ({todo})", "map": t("tab_map", lang), "pipes": t("tab_pipes", lang),
        "bill": t("tab_bill", lang), "nodes": t("tab_nodes", lang),
    }
    tab = st.segmented_control(
        t("step_result", lang), list(names), format_func=names.__getitem__, default="todo", required=True, key="tab",
        label_visibility="collapsed", persist_state="session",
    )
    if tab == "todo":
        for index, issue in enumerate(result.issues):
            finding(issue, f"result{index}")
        if not result.issues:
            st.caption(t("nothing_to_say", lang))
    elif tab == "map":
        map_box(job)
    else:
        table = {"pipes": view.pipe_table, "nodes": view.node_table, "bill": view.length_table}[tab](result, lang)
        shown = table.copy()
        if tab != "bill":
            report, judge = (result.pipe_report, view.pipe_state) if tab == "pipes" else (result.node_report, view.node_state)
            marks = {PROBLEM: "\u2716 ", BLOCKER: "\u2716 ", WARNING: "\u26a0 "}
            state = t("col_state", lang)
            shown[state] = [marks.get(judge(r)[0], "") + s for r, s in zip(report.to_dict("records"), table[state])]
        st.dataframe(shown, hide_index=True, key=f"table_{tab}", alt=names[tab], height=min(560, 38 + 35 * max(1, len(shown))))
        st.download_button(
            t("download_csv", lang), data=view.csv_bytes(table, lang), key=f"csv_{tab}", mime="text/csv",
            file_name=f"{job.project.stem}_{tab}.csv", icon=":material/download:", on_click="ignore",
        )


@st.fragment
def map_box(job: SizingJob) -> None:
    assert job.result is not None
    if not view.has_map(job.project):
        st.info(t("map_no_coordinates", lang), icon=":material/info:")
        return
    with st.container(horizontal=True, vertical_alignment="bottom"):
        show = st.segmented_control(
            t("map_show", lang), list(CHOICES), format_func=lambda k: t(f"metric_{k}", lang), default="state",
            required=True, key="map_show", persist_state="session",
        )
        names = st.toggle(t("map_labels", lang), key="map_names", persist_state="session")
    dark = st.context.theme.type == "dark"
    st.plotly_chart(
        network_figure(job.project, job.result, lang, show=show or "state", names=bool(names), dark=dark),
        key="map", config={"scrollZoom": True, "displaylogo": False}, alt=t("map_alt", lang, name=job.project.name),
    )
    st.caption(f"{t('map_hint', lang)} {t('map_width', lang)}")


# ----------------------------------------------------------------------
# Page
# ----------------------------------------------------------------------
job_now: SizingJob | None = ss["job"]
if ss["step"] != "network" and (ss["project"] is None or is_blocked(ss["checks"])):
    ss["step"] = "network"
if ss["step"] == "result" and job_now is None:
    ss["step"] = "rules"

with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
    with st.container(gap="xsmall", width="content"):
        st.title(t("studio_title", lang))
        st.caption(t("app_tagline", lang))
    st.segmented_control(
        t("language", lang), ["EN", "FR"], key="lang_choice", required=True, on_change=change_language,
        label_visibility="collapsed",
    )
with st.container(horizontal=True):
    ready = {
        "network": True, "rules": ss["project"] is not None and not is_blocked(ss["checks"]), "result": job_now is not None,
    }
    for position, step in enumerate(STEPS, 1):
        st.button(
            f"{position}. {t(f'step_{step}', lang)}", key=f"step_{step}", disabled=not ready[step],
            type="primary" if ss["step"] == step else "tertiary", on_click=go, args=(step,),
        )

{"network": network_page, "rules": rules_page, "result": result_page}[ss["step"]]()

st.divider()
st.caption(f"{t('made_by', lang, name=AUTHOR)} · [{EMAIL}](mailto:{EMAIL}) · [LinkedIn]({LINKEDIN})")
