"""Configuration parsing, normalization, and per-object override resolution.

Completely slicer-agnostic (Python 3.12 stdlib only).
"""

from __future__ import annotations

import json
import re
from typing import Any

DEFAULTS: dict[str, Any] = {
    "depth_percent": 15.0,
    "min_walls": 2,
    "smooth_transition": True,
    "base_filament": 0,
    "object_overrides": "",
}


def normalize_min_walls(val: int) -> int:
    """Normalize minimum paint wall count to a positive even integer >= 2."""
    if val < 2:
        return 2
    return val + 1 if (val % 2 != 0) else val


def parse_bool(val: Any, default: bool = False) -> bool:
    """Parse booleans from native bools, numbers, or common string literals."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off", ""):
            return False
    return default


def parse_config(raw_json: str | dict[str, Any] | None) -> dict[str, Any]:
    """Parse and clamp a JSON string or dict into a validated config dictionary."""
    if isinstance(raw_json, dict):
        src = raw_json
    else:
        try:
            src = json.loads(raw_json) if raw_json else {}
            if not isinstance(src, dict):
                src = {}
        except (TypeError, ValueError):
            src = {}

    def _f(key: str, lo: float, hi: float) -> float:
        try:
            v = float(src.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            v = float(DEFAULTS[key])
        return max(lo, min(hi, v))

    def _i(key: str, lo: int, hi: int) -> int:
        try:
            v = int(round(float(src.get(key, DEFAULTS[key]))))
        except (TypeError, ValueError):
            v = int(DEFAULTS[key])
        return max(lo, min(hi, v))

    overrides_raw = src.get("object_overrides", DEFAULTS["object_overrides"])
    if not isinstance(overrides_raw, str):
        overrides_raw = ""

    return {
        "depth_percent": _f("depth_percent", 0.0, 100.0),
        "min_walls": normalize_min_walls(_i("min_walls", 2, 100)),
        "smooth_transition": parse_bool(src.get("smooth_transition", DEFAULTS["smooth_transition"]), True),
        "base_filament": _i("base_filament", 0, 64),
        "object_overrides": overrides_raw,
    }


def resolve_object_config(base_cfg: dict[str, Any], object_name: str) -> dict[str, Any]:
    """Apply optional per-object override lines such as:

        Head_100pct: depth=100
        Body_0pct: depth=0, walls=2, smooth=1, base=2
        Gear_*: depth=10, walls=4
    """
    raw = (base_cfg.get("object_overrides") or "").strip()
    if not raw or not object_name:
        return base_cfg

    resolved = dict(base_cfg)
    obj_lower = object_name.strip().lower()
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        pattern, spec = line.split(":", 1)
        pattern = pattern.strip().lower()
        if not pattern:
            continue
        if pattern != obj_lower and not (pattern.endswith("*") and obj_lower.startswith(pattern[:-1])):
            continue
        for token in re.split(r"[,;\s]+", spec.strip()):
            if "=" not in token:
                continue
            k, v = token.split("=", 1)
            k = k.strip().lower()
            v = v.strip().rstrip("%")
            try:
                if k in ("depth", "depth_percent"):
                    resolved["depth_percent"] = max(0.0, min(100.0, float(v)))
                elif k in ("walls", "min_walls"):
                    resolved["min_walls"] = normalize_min_walls(max(2, min(100, int(round(float(v))))))
                elif k in ("smooth", "smooth_transition"):
                    resolved["smooth_transition"] = parse_bool(v, resolved["smooth_transition"])
                elif k in ("base", "base_filament"):
                    resolved["base_filament"] = max(0, min(64, int(round(float(v)))))
            except ValueError:
                pass
    return resolved


def parse_first_float(serialized: str | None, fallback: float) -> float:
    """Parse the first numeric token from a slicer serialized setting string."""
    if not serialized:
        return fallback
    token = re.split(r"[,;\s]+", str(serialized).strip())[0]
    if not token:
        return fallback
    try:
        return float(token.rstrip("%"))
    except ValueError:
        return fallback


def resolve_line_width_mm(raw_val: str | None, nozzle_mm: float, fallback_mm: float) -> float:
    """Resolve an absolute mm or percentage-of-nozzle line width setting."""
    if not raw_val:
        return fallback_mm
    token = re.split(r"[,;\s]+", str(raw_val).strip())[0]
    if not token:
        return fallback_mm
    is_pct = token.endswith("%")
    try:
        num = float(token.rstrip("%"))
    except ValueError:
        return fallback_mm
    if num <= 0.0:
        return fallback_mm
    return (nozzle_mm * num * 0.01) if is_pct else num
