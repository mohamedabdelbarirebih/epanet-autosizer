"""Command line of EPANET Auto-Sizer.

    python autosize.py --input network.inp --output network_sized.inp --pmin 20 --vmax 1.5

Exit code: 0 when every rule is respected, 2 when the nearest solution was saved, 1 on an error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from catalogs.presets import CATALOG_PRESETS, CatalogError, PipeSpec, get_full_catalog
from engine import view
from engine.checks import check_project, is_blocked
from engine.i18n import SUPPORTED_LANGUAGES, t
from engine.messages import OK
from engine.project import ProjectError, load_project, save_result
from engine.sizer import SizingConfig, SizingError, auto_size_network


def build_parser() -> argparse.ArgumentParser:
    d = SizingConfig()
    parser = argparse.ArgumentParser(description="Find the diameter and pressure class of every pipe of an EPANET network.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", "-i", help="EPANET .net or .inp file.")
    source.add_argument("--sample", action="store_true", help="Use the small built-in network.")
    parser.add_argument("--output", "-o", required=True, help="Sized .inp file to write. An existing file is kept as .bak.")
    parser.add_argument("--catalog", "-c", default="full", help="'full' (default), one class such as pn16, or a CSV file.")
    parser.add_argument("--pmin", type=float, default=d.p_min, help="Minimum pressure, m (default: %(default)s).")
    parser.add_argument("--vmax", type=float, default=d.v_max, help="Maximum velocity, m/s (default: %(default)s).")
    parser.add_argument("--dmin", type=float, default=d.d_min_mm, help="Smallest DN, mm (default: %(default)s).")
    parser.add_argument("--vmin", type=float, default=d.v_min, help="Low velocity notice, m/s (default: %(default)s).")
    parser.add_argument("--pmax", type=float, default=d.p_max, help="High pressure notice, m (default: %(default)s).")
    parser.add_argument("--min-pn", type=float, default=d.min_pn_bar, help="Smallest PN, bar (default: %(default)s).")
    parser.add_argument("--pn-safety", type=float, default=d.pn_safety_factor, help="PN safety factor (default: %(default)s).")
    parser.add_argument("--pn-margin", type=float, default=d.pn_margin_bar, help="PN margin, bar (default: %(default)s).")
    parser.add_argument("--static-pn", action=argparse.BooleanOptionalAction, default=True, help="The PN also resists the pressure without demand.")
    parser.add_argument("--all-junctions", action="store_true", help="Minimum pressure at every junction, also without demand.")
    parser.add_argument("--keep-roughness", action="store_true", help="Keep the roughness of the file.")
    parser.add_argument("--fixed-pipes", default="", help="Pipes not to change, separated by commas.")
    parser.add_argument("--fire-nodes", default="", help="Hydrants, separated by commas; one fire at a time is tested.")
    parser.add_argument("--fire-flow", type=float, default=view.FIRE_FLOW_DEFAULT, help="Fire flow, L/s (default: %(default)s).")
    parser.add_argument("--fire-pmin", type=float, default=d.fire_flow_p_min, help="Pressure left during a fire, m (default: %(default)s).")
    parser.add_argument("--fire-hours", type=float, default=d.fire_duration_h, help="Duration of a fire, h (default: %(default)s).")
    parser.add_argument("--time-limit", type=float, default=d.time_limit_s, help="Seconds to look for smaller pipes (default: %(default)s).")
    parser.add_argument("--report", help="Also write the pipe table to this CSV file.")
    parser.add_argument("--lang", choices=SUPPORTED_LANGUAGES, default="en", help="Language of the messages.")
    return parser


def _names(text: str) -> set[str]:
    return {name.strip() for name in text.split(",") if name.strip()}


def _catalogue(name: str, lang: str) -> list[PipeSpec]:
    key = name.strip().lower().replace("-", "_").replace(".", "_")
    if key == "full":
        return get_full_catalog()
    return list(CATALOG_PRESETS[key]) if key in CATALOG_PRESETS else view.open_catalogue(name, lang)


def run(args: argparse.Namespace) -> int:
    lang = args.lang
    project = view.example_project(lang) if args.sample else load_project(args.input)
    checks = check_project(project)
    print(f"{project.name}: {view.network_summary(project, lang)}")
    for issue in checks:
        if issue.severity != OK:
            print(f"  - {issue.text(lang)}")
    if is_blocked(checks):
        return 1
    fixed, known = _names(args.fixed_pipes), set(project.wn.pipe_name_list)
    if fixed - known:
        print(f"--fixed-pipes: {', '.join(sorted(fixed - known))} ?", file=sys.stderr)
        return 1
    hydrants = _names(args.fire_nodes)
    config = SizingConfig(
        v_max=args.vmax, v_min=args.vmin, p_min=args.pmin, p_max=args.pmax, d_min_mm=args.dmin, min_pn_bar=args.min_pn,
        pn_safety_factor=args.pn_safety, pn_margin_bar=args.pn_margin, check_static_pressure_for_pn=args.static_pn,
        demand_nodes_only=not args.all_junctions, update_roughness=not args.keep_roughness, fixed_pipes=fixed,
        fire_flow_nodes=hydrants, fire_flow_ls=args.fire_flow if hydrants else 0.0, fire_flow_p_min=args.fire_pmin,
        fire_duration_h=args.fire_hours, time_limit_s=args.time_limit,
    )
    result = auto_size_network(project.wn, _catalogue(args.catalog, lang), config, inp=project.inp)

    judged = view.verdict(result, lang)
    print(f"\n{judged.title}. {judged.text}")
    for tile in view.tiles(result, config, lang):
        print(f"  {tile.label}: {tile.value} ({tile.note})")
    for issue in result.issues:
        print(f"  - {issue.text(lang)}")
    if not result.reliable:
        return 1
    table = view.pipe_table(result, lang)
    print(f"\n{table.to_string(index=False)}\n")
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    saved = save_result(project, result, target)
    if saved.issue is not None:
        print(saved.issue.text(lang), file=sys.stderr)
        return 1
    print(t("saved", lang, name=str(saved.path.resolve())))
    if saved.backup is not None:
        print(t("saved_backup", lang, name=saved.backup.name))
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_bytes(view.csv_bytes(table, lang))
        print(t("exported", lang, name=args.report))
    return 0 if result.feasible else 2


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # an old console must not stop on an accent
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except CatalogError as exc:
        print(exc.text(args.lang), file=sys.stderr)
    except (ProjectError, SizingError) as exc:
        for issue in view.explain(exc):
            print(issue.text(args.lang), file=sys.stderr)
    except OSError as exc:
        print(f"{exc.filename or ''}: {exc.strerror or exc}", file=sys.stderr)
    except Exception as exc:
        print(view.explain(exc)[0].text(args.lang), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
