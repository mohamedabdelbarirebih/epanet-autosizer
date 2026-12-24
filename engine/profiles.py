"""Reusable JSON design profiles (hydraulic constraints + catalog defaults)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


from engine.i18n import resource_root


def get_profiles_dir() -> Path:
    """Return the directory containing built-in JSON design profiles (PyInstaller-safe)."""
    return resource_root() / "profiles"


PROFILES_DIR = get_profiles_dir()


@dataclass
class DesignProfile:
    """Named preset of hydraulic constraints and Auto-PN rules."""

    name: str
    description: str
    catalog: str = "full"
    v_max: float = 1.5
    v_min: float = 0.3
    p_min: float = 20.0
    p_max: float = 60.0
    d_min_mm: float = 63.0
    min_pn_bar: float = 4.0
    pn_safety_factor: float = 1.0
    pn_margin_bar: float = 0.0
    check_static_pressure_for_pn: bool = True
    demand_nodes_only: bool = True
    update_roughness: bool = True
    enable_cost_polish: bool = True
    use_pda: bool = False
    fire_flow_ls: float = 0.0
    fire_flow_p_min: float = 10.0


def load_profiles(profiles_dir: Path | None = None) -> dict[str, DesignProfile]:
    """Load all `.json` profiles from the profiles directory keyed by profile name."""
    directory = profiles_dir or get_profiles_dir()
    profiles: dict[str, DesignProfile] = {}
    if not directory.exists():
        return profiles
    for path in sorted(directory.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            prof = DesignProfile(**raw)
            profiles[prof.name] = prof
        except Exception:
            continue
    return profiles


def save_profile(profile: DesignProfile, profiles_dir: Path | None = None) -> Path:
    """Persist a design profile to a `.json` file."""
    directory = profiles_dir or get_profiles_dir()
    directory.mkdir(parents=True, exist_ok=True)
    slug = "".join(ch.lower() if ch.isalnum() else "_" for ch in profile.name).strip("_") or "custom"
    dest = directory / f"{slug}.json"
    dest.write_text(json.dumps(asdict(profile), indent=2), encoding="utf-8")
    return dest
