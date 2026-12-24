"""Unified commercial pipe catalog and CSV helpers."""

from .presets import (
    CATALOG_PRESETS,
    PN_ORDER,
    CatalogError,
    PipeSpec,
    catalog_to_dataframe,
    catalog_to_matrix_dataframe,
    dataframe_to_catalog,
    get_full_catalog,
    get_preset_catalog,
    load_catalog_csv,
    read_catalog_csv,
)

__all__ = [
    "CATALOG_PRESETS",
    "PN_ORDER",
    "CatalogError",
    "PipeSpec",
    "catalog_to_dataframe",
    "catalog_to_matrix_dataframe",
    "dataframe_to_catalog",
    "get_full_catalog",
    "get_preset_catalog",
    "load_catalog_csv",
    "read_catalog_csv",
]
