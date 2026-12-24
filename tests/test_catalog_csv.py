"""Custom commercial catalogs: read faithfully, or refused with a clear reason."""

from __future__ import annotations

from pathlib import Path

import pytest

from catalogs.presets import (
    PipeSpec,
    catalog_to_dataframe,
    dataframe_to_catalog,
    get_full_catalog,
    load_catalog_csv,
)
from engine.sample_network import create_sample_network
from engine.project import load_project, project_from_model, save_result
from engine.sizer import SizingConfig, auto_size_network, existing_pn_bar

HEADER = "dn_mm,pn,pn_bar,inner_diameter_mm,unit_cost,roughness_hw\n"


def _load(tmp_path: Path, text: str, encoding: str = "utf-8") -> list[PipeSpec]:
    path = tmp_path / "catalog.csv"
    path.write_bytes(text.encode(encoding))
    return load_catalog_csv(path)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252"])
def test_french_excel_export(tmp_path: Path, encoding: str) -> None:
    text = (
        "dn_mm;pn;pn_bar;inner_diameter_mm;unit_cost;libellé\r\n"
        "110;PN12,5;12,5;93,8;1 250,40;Tube é\r\n;;;;;\r\n"
    )
    spec, = _load(tmp_path, text, encoding)
    assert (spec.pn_bar, spec.inner_diameter_mm, spec.dn_mm) == (12.5, 93.8, 110)


@pytest.mark.parametrize(
    "label,bar,expected",
    [("PN16", "", 16.0), ("PN 16", "", 16.0), ("16 bar", "", 16.0), ("16", "", 16.0),
     ("PN12.5", "", 12.5), ("SDR17", "10", 10.0), ("", "10", 10.0)],
)
def test_pressure_class_formats(tmp_path: Path, label: str, bar: str, expected: float) -> None:
    spec, = _load(tmp_path, f"{HEADER}110,{label},{bar},96.8,10,\n")
    assert spec.pn_bar == expected
    assert spec.roughness_hw == 150.0  # blank roughness is the default, not NaN


@pytest.mark.parametrize(
    "row,reason",
    [
        ("110,SDR26,,101.6,10,", "pressure class is unknown"),
        ("110,,,101.6,10,", "pressure class is unknown"),
        ("110,PN6,16,101.6,10,", "contradicts"),
        ("110,PN1600,,96.8,10,", "between 0 and 100"),
        ("110,PN10,,1000,10,", "not plausible"),
        ("110,PN10,,0.0968,10,", "not plausible"),
        ("110,PN10,,,10,", "missing"),
        ("110,PN10,,abc,10,", "not a number"),
        ('"1,250",PN10,,96.8,10,', "ambiguous"),
        ("110,PN10,,96.8,10,0", "roughness_hw"),
    ],
)
def test_bad_rows_are_refused_with_their_number(tmp_path: Path, row: str, reason: str) -> None:
    with pytest.raises(ValueError, match=f"row 2: .*{reason}"):
        _load(tmp_path, f"{HEADER}90,PN10,,79.2,8,\n{row}\n")


def test_metal_pipe_wider_than_nominal_is_accepted(tmp_path: Path) -> None:
    spec, = _load(tmp_path, f"{HEADER}100,PN16,,107.1,10,\n")
    assert spec.inner_diameter_mm == 107.1


def test_builtin_catalog_survives_csv_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "full.csv"
    catalog_to_dataframe(get_full_catalog()).to_csv(path, index=False)
    assert load_catalog_csv(path) == get_full_catalog()


def test_price_column_is_ignored(tmp_path: Path) -> None:
    for price in ("", "abc", "-5", "1,250.00"):
        spec, = _load(tmp_path, f'{HEADER}110,PN10,,96.8,"{price}",\n')
        assert not hasattr(spec, "unit_cost")


def test_sdr_labels_size_and_reload(tmp_path: Path) -> None:
    df = catalog_to_dataframe(get_full_catalog())
    df = df[df["pn_bar"].isin([6.0, 10.0])].copy()
    df["pn"] = df["pn_bar"].map({6.0: "SDR 26", 10.0: "SDR 17"})
    project = project_from_model(create_sample_network())
    result = auto_size_network(project.wn, dataframe_to_catalog(df), SizingConfig(), inp=project.inp)
    assert result.feasible and result.pipe_report["pipe_spec"].str.contains("SDR 26").any()
    saved = save_result(project, result, tmp_path / "sized.inp")
    assert saved.verified
    again = load_project(saved.path).wn
    assert {existing_pn_bar(p.tag) for _, p in again.pipes()} <= {6.0, 10.0}


def test_errors_are_said_in_the_language_of_the_user(tmp_path: Path) -> None:
    from catalogs.presets import CatalogError
    from engine.view import open_catalogue

    (tmp_path / "bad.csv").write_text("a;b\n1;2\n", encoding="utf-8")
    (tmp_path / "noise.csv").write_bytes(bytes(range(256)) * 4)
    (tmp_path / "empty.csv").write_bytes(b"")
    for name in ("bad.csv", "noise.csv", "empty.csv", "missing.csv", "."):
        with pytest.raises(CatalogError) as caught:
            open_catalogue(tmp_path / name, "fr")
        assert caught.value.text("fr").strip() and caught.value.text("en").strip()
