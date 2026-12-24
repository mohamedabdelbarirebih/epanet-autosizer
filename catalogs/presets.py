"""Unified commercial pipe catalog built from the provided PN/DN table.

Every nominal diameter (DN16 to DN1600) has its exact set of available
pressure classes (PN4, PN5, PN6, PN8, PN10, PN12.5, PN16, PN20, PN25, PN32)
from the specification table, with hydraulic inner diameters computed as
DN - 2 * W.T. so EPANET 2.2 simulates each (DN, PN) pipe accurately.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Iterable

import pandas as pd


class CatalogError(ValueError):
    """A catalogue that cannot be used, explained in English and French."""

    def __init__(self, english: str, french: str) -> None:
        super().__init__(english)
        self.texts = {"en": english, "fr": french}

    def text(self, lang: str) -> str:
        return self.texts.get(lang, self.texts["en"])


@dataclass(frozen=True)
class PipeSpec:
    """Single commercial pipe entry (DN + PN)."""

    pn: str
    pn_bar: float
    dn_mm: float
    inner_diameter_mm: float
    roughness_hw: float  # Hazen-Williams C coefficient
    roughness_dw_mm: float  # Darcy-Weisbach roughness height (mm)

    @property
    def inner_diameter_m(self) -> float:
        return self.inner_diameter_mm / 1000.0

    @property
    def label(self) -> str:
        return f"DN{self.dn_mm:g} {self.pn}"


def _build_pn_catalog(
    pn_label: str,
    pn_bar: float,
    dn_wt_pairs: list[tuple[float, float]],
) -> list[PipeSpec]:
    """Build PipeSpec entries for one PN column using exact (DN, W.T.) pairs."""
    specs: list[PipeSpec] = []
    for dn, wt in dn_wt_pairs:
        inner = round(dn - 2.0 * wt, 1)
        specs.append(
            PipeSpec(
                pn=pn_label,
                pn_bar=float(pn_bar),
                dn_mm=float(dn),
                inner_diameter_mm=inner,
                roughness_hw=150.0,
                roughness_dw_mm=0.01,
            )
        )
    return specs


_PN4 = _build_pn_catalog(
    "PN4",
    4.0,
    [
        (63, 1.8), (75, 1.9), (90, 2.3), (110, 2.7), (125, 3.1), (140, 3.5),
        (160, 4.0), (180, 4.4), (200, 4.9), (225, 5.5), (250, 6.2), (280, 6.9),
        (315, 7.7), (355, 8.7), (400, 9.8), (450, 11.0), (500, 12.3), (560, 13.7),
        (630, 15.4), (710, 17.4), (800, 19.6), (900, 22.0), (1000, 24.5),
        (1200, 29.4), (1400, 34.3), (1600, 39.2),
    ],
)

_PN5 = _build_pn_catalog(
    "PN5",
    5.0,
    [
        (63, 2.0), (75, 2.3), (90, 2.8), (110, 3.4), (125, 3.9), (140, 4.3),
        (160, 4.9), (180, 5.5), (200, 6.2), (225, 6.9), (250, 7.7), (280, 8.6),
        (315, 9.7), (355, 10.9), (400, 12.3), (450, 13.8), (500, 15.3), (560, 17.2),
        (630, 19.3), (710, 21.8), (800, 24.5), (900, 27.6), (1000, 30.6),
        (1200, 36.7), (1400, 42.9), (1600, 49.0),
    ],
)

_PN6 = _build_pn_catalog(
    "PN6",
    6.0,
    [
        (50, 1.8), (63, 2.4), (75, 2.7), (90, 3.3), (110, 4.0), (125, 4.5),
        (140, 5.1), (160, 5.8), (180, 6.5), (200, 7.2), (225, 8.2), (250, 9.1),
        (280, 10.1), (315, 11.4), (355, 12.9), (400, 14.5), (450, 16.3),
        (500, 18.1), (560, 20.3), (630, 22.8), (710, 25.7), (800, 29.0),
        (900, 32.6), (1000, 36.2), (1200, 43.5), (1400, 50.7), (1600, 58.0),
    ],
)

_PN8 = _build_pn_catalog(
    "PN8",
    8.0,
    [
        (20, 1.0), (25, 1.2), (32, 1.5), (40, 2.0), (50, 2.4), (63, 3.0),
        (75, 3.6), (90, 4.3), (110, 5.3), (125, 6.0), (140, 6.7), (160, 7.7),
        (180, 8.6), (200, 9.6), (225, 10.8), (250, 11.9), (280, 13.4), (315, 15.0),
        (355, 16.9), (400, 19.1), (450, 21.5), (500, 23.9), (560, 26.7),
        (630, 30.0), (710, 33.9), (800, 38.1), (900, 42.9), (1000, 47.7),
        (1200, 57.2), (1400, 66.7), (1600, 76.2),
    ],
)

_PN10 = _build_pn_catalog(
    "PN10",
    10.0,
    [
        (20, 1.2), (25, 1.5), (32, 2.0), (40, 2.4), (50, 3.0), (63, 3.8),
        (75, 4.5), (90, 5.4), (110, 6.6), (125, 7.4), (140, 8.3), (160, 9.5),
        (180, 10.7), (200, 11.9), (225, 13.4), (250, 14.8), (280, 16.6),
        (315, 18.7), (355, 21.1), (400, 23.7), (450, 26.7), (500, 29.7),
        (560, 33.2), (630, 37.4), (710, 42.1), (800, 47.4), (900, 53.3),
        (1000, 59.3), (1200, 70.6), (1400, 82.4), (1600, 94.1),
    ],
)

_PN12_5 = _build_pn_catalog(
    "PN12.5",
    12.5,
    [
        (20, 1.5), (25, 2.0), (32, 2.4), (40, 3.0), (50, 3.7), (63, 4.7),
        (75, 5.6), (90, 6.7), (110, 8.1), (125, 9.2), (140, 10.3), (160, 11.8),
        (180, 13.3), (200, 14.7), (225, 16.6), (250, 18.4), (280, 20.6),
        (315, 23.2), (355, 26.1), (400, 29.4), (450, 33.1), (500, 36.8),
        (560, 41.2), (630, 46.3), (710, 52.2), (800, 58.8), (900, 66.2),
        (1000, 73.5), (1200, 88.2), (1400, 102.9),
    ],
)

_PN16 = _build_pn_catalog(
    "PN16",
    16.0,
    [
        (20, 2.0), (25, 2.3), (32, 3.0), (40, 3.7), (50, 4.6), (63, 5.8),
        (75, 6.8), (90, 8.2), (110, 10.0), (125, 11.4), (140, 12.7), (160, 14.6),
        (180, 16.4), (200, 18.2), (225, 20.3), (250, 22.7), (280, 25.4),
        (315, 28.6), (355, 32.2), (400, 36.3), (450, 40.9), (500, 45.4),
        (560, 50.8), (630, 57.2), (710, 64.5), (800, 72.6), (900, 81.7),
        (1000, 90.2),
    ],
)

_PN20 = _build_pn_catalog(
    "PN20",
    20.0,
    [
        (20, 2.3), (25, 3.0), (32, 3.6), (40, 4.5), (50, 5.6), (63, 7.1),
        (75, 8.4), (90, 10.1), (110, 12.3), (125, 14.0), (140, 15.7), (160, 17.9),
        (180, 20.1), (200, 22.4), (225, 25.2), (250, 27.9), (280, 31.3),
        (315, 35.2), (355, 39.7), (400, 44.7), (450, 50.3), (500, 55.8),
        (560, 62.2), (630, 70.3), (710, 79.3), (800, 89.3),
    ],
)

_PN25 = _build_pn_catalog(
    "PN25",
    25.0,
    [
        (20, 3.0), (25, 3.5), (32, 4.4), (40, 5.5), (50, 6.9), (63, 8.6),
        (75, 10.3), (90, 12.3), (110, 15.1), (125, 17.1), (140, 19.2), (160, 21.9),
        (180, 24.6), (200, 27.4), (225, 30.8), (250, 34.2), (280, 38.3),
        (315, 43.1), (355, 48.5), (400, 54.7), (450, 61.5), (500, 67.6),
        (560, 75.7), (630, 85.1), (710, 95.9),
    ],
)

_PN32 = _build_pn_catalog(
    "PN32",
    32.0,
    [
        (16, 3.0), (20, 3.4), (25, 4.2), (32, 5.4), (40, 6.7), (50, 8.3),
        (63, 10.3), (75, 12.5), (90, 15.0), (110, 18.3), (125, 20.8), (140, 23.3),
        (160, 26.6), (180, 29.9), (200, 33.2), (225, 37.4), (250, 41.5),
        (280, 46.5), (315, 52.3), (355, 59.0), (400, 66.7),
    ],
)

CATALOG_PRESETS: dict[str, list[PipeSpec]] = {
    "pn4": _PN4,
    "pn5": _PN5,
    "pn6": _PN6,
    "pn8": _PN8,
    "pn10": _PN10,
    "pn12_5": _PN12_5,
    "pn16": _PN16,
    "pn20": _PN20,
    "pn25": _PN25,
    "pn32": _PN32,
}

PN_ORDER: list[str] = [
    "PN4", "PN5", "PN6", "PN8", "PN10", "PN12.5", "PN16", "PN20", "PN25", "PN32"
]


def _is_blank(value: object) -> bool:
    return value is None or bool(pd.isna(value)) or not str(value).strip()


def _to_number(value: object, column: str) -> float:
    """Read a catalog number, accepting a decimal comma (`12,5`) and grouping spaces."""
    text = re.sub(r"\s", "", str(value))
    if re.fullmatch(r"[1-9]\d{0,2}(,\d{3})+", text):
        raise CatalogError(
            f"{column} '{value}' is ambiguous (thousands or decimals?)",
            f"{column} « {value} » est ambigu (milliers ou décimales ?)",
        )
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        raise CatalogError(f"{column} '{value}' is not a number", f"{column} « {value} » n'est pas un nombre") from None
    if not math.isfinite(number):
        raise CatalogError(f"{column} '{value}' is not a number", f"{column} « {value} » n'est pas un nombre")
    return number


def _parse_pn_bar(label: str) -> float | None:
    """Read the pressure class (bar) from a label such as `PN16`, `PN 12,5` or `16 bar`."""
    text = label.upper()
    match = re.search(r"PN\s*(\d+(?:[.,]\d+)?)", text) or re.fullmatch(
        r"\s*(\d+(?:[.,]\d+)?)\s*(?:BARS?)?\s*", text
    )
    return float(match.group(1).replace(",", ".")) if match else None


def _resolve_pn(raw_label: object, raw_bar: object) -> tuple[str, float]:
    """Return (label, PN in bar). An unknown pressure class is an error, never a guess."""
    label = "" if _is_blank(raw_label) else str(raw_label).strip()
    label_bar = _parse_pn_bar(label) if label else None
    if _is_blank(raw_bar):
        if label_bar is None:
            shown = f"'{label}'" if label else "missing"
            raise CatalogError(
            f"pressure class is unknown (pn {shown}): fill in pn_bar",
            f"classe de pression inconnue (pn {shown}) : remplissez pn_bar",
        )
        pn_bar = label_bar
    else:
        pn_bar = _to_number(raw_bar, "pn_bar")
        if label_bar is not None and abs(label_bar - pn_bar) > 1e-6:
            raise CatalogError(
            f"pn '{label}' contradicts pn_bar {pn_bar:g}",
            f"pn « {label} » contredit pn_bar {pn_bar:g}",
        )
    if not 0 < pn_bar <= 100:
        raise CatalogError(
            f"pressure class must be between 0 and 100 bar (got {pn_bar:g})",
            f"la classe de pression doit être entre 0 et 100 bar (reçu {pn_bar:g})",
        )
    if not label or re.fullmatch(r"[\d.,\s]+(BARS?)?\s*", label.upper()):
        label = f"PN{pn_bar:g}"
    return label, pn_bar


def get_full_catalog() -> list[PipeSpec]:
    """Return the single unified catalog of all 271 (DN, PN) commercial pipes."""
    all_specs: list[PipeSpec] = []
    for specs in CATALOG_PRESETS.values():
        all_specs.extend(specs)
    return sorted(all_specs, key=lambda p: (p.dn_mm, p.pn_bar))


def get_preset_catalog(name: str) -> list[PipeSpec]:
    """Return the full catalog ('full') or a single PN slice ('pn16', 'pn12.5', etc.)."""
    key = name.strip().lower().replace("-", "_").replace(".", "_")
    if key in {"full", "all", "auto"}:
        return get_full_catalog()
    if key not in CATALOG_PRESETS:
        raise ValueError(
            f"Unknown catalog '{name}'. Use 'full' or one of: {', '.join(CATALOG_PRESETS)}"
        )
    return sorted(CATALOG_PRESETS[key], key=lambda p: p.inner_diameter_mm)


def catalog_to_dataframe(catalog: Iterable[PipeSpec]) -> pd.DataFrame:
    """Convert a sequence of PipeSpec entries into a flat (DN, PN) DataFrame."""
    rows = [
        {
            "dn_mm": p.dn_mm,
            "pn": p.pn,
            "pn_bar": p.pn_bar,
            "inner_diameter_mm": p.inner_diameter_mm,
            "roughness_hw": p.roughness_hw,
            "roughness_dw_mm": p.roughness_dw_mm,
        }
        for p in catalog
    ]
    return pd.DataFrame(rows).sort_values(["dn_mm", "pn_bar"]).reset_index(drop=True)


def catalog_to_matrix_dataframe(catalog: Iterable[PipeSpec]) -> pd.DataFrame:
    """Build a DN x PN availability matrix (matching the picture layout) showing inner diameter (mm)."""
    df = catalog_to_dataframe(catalog)
    pivot = df.pivot_table(
        index="dn_mm",
        columns="pn",
        values="inner_diameter_mm",
        aggfunc="first",
    )
    ordered_cols = [c for c in PN_ORDER if c in pivot.columns] + [
        c for c in pivot.columns if c not in PN_ORDER
    ]
    pivot = pivot[ordered_cols]
    pivot.index = [f"DN{int(d)}" if float(d).is_integer() else f"DN{d:g}" for d in pivot.index]
    pivot.index.name = "DN (mm)"
    return pivot.map(lambda v: f"Di {v:.1f}" if pd.notna(v) else "—")


def _row_to_spec(row: pd.Series) -> PipeSpec:
    for column in ("dn_mm", "inner_diameter_mm"):
        if _is_blank(row[column]):
            raise CatalogError(
            f"{column} is missing",
            f"{column} manque",
        )
    dn = _to_number(row["dn_mm"], "dn_mm")
    inner = _to_number(row["inner_diameter_mm"], "inner_diameter_mm")
    if dn <= 0:
        raise CatalogError(
            f"dn_mm must be > 0 (got {dn:g})",
            f"dn_mm doit être > 0 (reçu {dn:g})",
        )
    # Metal pipes can be slightly wider inside than their nominal DN; beyond that it is a typo
    if not 0.5 * dn <= inner <= 1.3 * dn:
        raise CatalogError(
            f"inner_diameter_mm {inner:g} is not plausible for DN{dn:g} (mm expected)",
            f"inner_diameter_mm {inner:g} n'est pas plausible pour DN{dn:g} (en mm)",
        )

    roughness = {"roughness_hw": 150.0, "roughness_dw_mm": 0.01}
    for column in roughness:
        if not _is_blank(row.get(column)):
            roughness[column] = _to_number(row[column], column)
    if roughness["roughness_hw"] <= 0:
        raise CatalogError(
            "roughness_hw must be > 0",
            "roughness_hw doit être > 0",
        )
    if roughness["roughness_dw_mm"] < 0:
        raise CatalogError(
            "roughness_dw_mm must be >= 0",
            "roughness_dw_mm doit être >= 0",
        )

    pn_label, pn_bar = _resolve_pn(row.get("pn"), row.get("pn_bar"))
    return PipeSpec(
        pn=pn_label,
        pn_bar=pn_bar,
        dn_mm=dn,
        inner_diameter_mm=inner,
        **roughness,
    )


def dataframe_to_catalog(df: pd.DataFrame) -> list[PipeSpec]:
    """Parse and validate a DataFrame into a sorted list of PipeSpec entries.

    Empty rows are skipped. Any incomplete or inconsistent row is reported, not guessed or dropped.
    Other columns (prices, supplier references...) are allowed and ignored.
    """
    required = {"dn_mm", "inner_diameter_mm"}
    missing = required - set(df.columns)
    if missing:
        raise CatalogError(
            f"Missing column(s): {', '.join(sorted(missing))}",
            f"Colonne(s) manquante(s) : {', '.join(sorted(missing))}",
        )

    specs: list[PipeSpec] = []
    problems: list[tuple[int, CatalogError]] = []
    for number, (_, row) in enumerate(df.iterrows(), start=1):
        if all(_is_blank(value) for value in row):
            continue
        try:
            specs.append(_row_to_spec(row))
        except CatalogError as exc:
            problems.append((number, exc))

    if problems:
        extra = len(problems) - 5
        lines = {
            lang: "; ".join(f"{word} {number}: {exc.text(lang)}" for number, exc in problems[:5])
            for lang, word in (("en", "row"), ("fr", "ligne"))
        }
        raise CatalogError(
            lines["en"] + (f" (+{extra} more)" if extra > 0 else "") + ".",
            lines["fr"] + (f" (+{extra} autres)" if extra > 0 else "") + ".",
        )
    if not specs:
        raise CatalogError(
            "The table has no pipe.",
            "Le tableau ne contient aucune conduite.",
        )

    return sorted(specs, key=lambda p: (p.dn_mm, p.pn_bar))


def read_catalog_csv(source: str | Path | IO[bytes]) -> pd.DataFrame:
    """Read a catalog CSV as exported by Excel: `,` or `;` separated, UTF-8 or Windows-1252."""
    raw = Path(source).read_bytes() if isinstance(source, (str, Path)) else source.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    header = text.lstrip().split("\n", 1)[0]
    separator = ";" if header.count(";") > header.count(",") else ","
    df = pd.read_csv(io.StringIO(text), sep=separator, dtype=str, skipinitialspace=True)
    df.columns = [str(c).strip() for c in df.columns]
    for column in df.columns:
        # Plain numeric columns become numbers, so the Studio table can edit them as such
        with_dot = df[column].str.replace(",", ".", regex=False) if separator == ";" else df[column]
        numbers = pd.to_numeric(with_dot, errors="coerce")
        if column != "pn" and (numbers.notna() | df[column].isna()).all():
            df[column] = numbers
    return df


def load_catalog_csv(path: str | Path) -> list[PipeSpec]:
    """Load a custom commercial pipe catalog from a CSV file."""
    return dataframe_to_catalog(read_catalog_csv(path))
