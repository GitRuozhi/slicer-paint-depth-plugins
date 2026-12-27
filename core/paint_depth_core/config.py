"""Configuration parsing, normalization, and per-object override resolution.

Completely slicer-agnostic (Python 3.12 stdlib only).
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Iterable

K_PAINT_MIN_WALL_LINES = 2
K_PAINT_MAX_WALL_LINES = 100

DEFAULTS: dict[str, Any] = {
    "depth_percent": 15.0,
    "min_walls": 2,
    "smooth_transition": True,
    "base_filament": 0,
    "filament_depth_overrides": {},
    "object_overrides": "",
    "object_overrides_map": {},
}


def normalize_min_walls(val: int) -> int:
    """Normalize minimum paint wall count to an even integer in [2, 100]."""
    if val < K_PAINT_MIN_WALL_LINES:
        return K_PAINT_MIN_WALL_LINES
    if val >= K_PAINT_MAX_WALL_LINES:
        return K_PAINT_MAX_WALL_LINES
    return val + 1 if (val % 2 != 0) else val


def parse_bool(val: Any, default: bool = False) -> bool:
    """Parse booleans from native bools, finite numbers, or common string literals."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        if isinstance(val, float) and not math.isfinite(val):
            return default
        return val != 0
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off", ""):
            return False
    return default


def _sanitize_filament_depth_overrides(raw: Any) -> dict[str, float]:
    """Validate a per-filament depth map `{slot_str: depth_percent}` (1-based slots)."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for k, v in raw.items():
        if isinstance(k, bool):
            continue
        if isinstance(k, int):
            slot = k
        elif isinstance(k, str):
            ks = k.strip()
            if not ks.isdigit():
                continue
            slot = int(ks)
        else:
            continue
        if slot <= 0:
            continue
        if isinstance(v, bool):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(f):
            out[str(slot)] = max(0.0, min(100.0, f))
    return out


def get_effective_filament_depth(cfg: dict[str, Any], fid: int) -> float:
    """Resolve effective depth_percent (0..100) for 1-based filament slot `fid`."""
    ov = cfg.get("filament_depth_overrides")
    if isinstance(ov, dict) and fid > 0:
        val = ov.get(str(fid))
        if val is None:
            val = ov.get(fid)
        if val is not None and not isinstance(val, bool):
            try:
                f = float(val)
                if math.isfinite(f):
                    return max(0.0, min(100.0, f))
            except (TypeError, ValueError, OverflowError):
                pass
    return max(0.0, min(100.0, float(cfg.get("depth_percent", DEFAULTS["depth_percent"]))))


def has_any_active_paint_depth(cfg: dict[str, Any], fids: Iterable[int] | None = None) -> bool:
    """Return True if global depth or any applicable per-filament depth is < 100%."""
    if fids is not None:
        return any(get_effective_filament_depth(cfg, int(f)) < 100.0 for f in fids)
    if float(cfg.get("depth_percent", DEFAULTS["depth_percent"])) < 100.0:
        return True
    ov = cfg.get("filament_depth_overrides")
    if isinstance(ov, dict):
        for v in ov.values():
            if not isinstance(v, bool):
                try:
                    f = float(v)
                    if math.isfinite(f) and f < 100.0:
                        return True
                except (TypeError, ValueError, OverflowError):
                    pass
    return False


def _sanitize_override_entry(raw: Any) -> dict[str, Any]:
    """Validate and clamp a single structured per-object override entry dict."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    if "depth_percent" in raw:
        v = raw["depth_percent"]
        if not isinstance(v, bool):
            try:
                f = float(v)
                if math.isfinite(f):
                    out["depth_percent"] = max(0.0, min(100.0, f))
            except (TypeError, ValueError, OverflowError):
                pass
    if "min_walls" in raw:
        v = raw["min_walls"]
        if not isinstance(v, bool):
            try:
                f = float(v)
                if math.isfinite(f):
                    out["min_walls"] = normalize_min_walls(int(round(f)))
            except (TypeError, ValueError, OverflowError):
                pass
    if "smooth_transition" in raw:
        out["smooth_transition"] = parse_bool(raw["smooth_transition"], True)
    if "base_filament" in raw:
        v = raw["base_filament"]
        if not isinstance(v, bool):
            try:
                f = float(v)
                if math.isfinite(f):
                    out["base_filament"] = max(0, int(round(f)))
            except (TypeError, ValueError, OverflowError):
                pass
    return out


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
        raw = src.get(key, DEFAULTS[key])
        if isinstance(raw, bool):
            v = float(DEFAULTS[key])
        else:
            try:
                v = float(raw)
                if not math.isfinite(v):
                    v = float(DEFAULTS[key])
            except (TypeError, ValueError, OverflowError):
                v = float(DEFAULTS[key])
        return max(lo, min(hi, v))

    def _i(key: str, lo: int, hi: int | None = None) -> int:
        raw = src.get(key, DEFAULTS[key])
        if isinstance(raw, bool):
            v = int(DEFAULTS[key])
        else:
            try:
                f = float(raw)
                v = int(round(f)) if math.isfinite(f) else int(DEFAULTS[key])
            except (TypeError, ValueError, OverflowError):
                v = int(DEFAULTS[key])
        if v < lo:
            v = lo
        if hi is not None and v > hi:
            v = hi
        return v

    overrides_raw = src.get("object_overrides", DEFAULTS["object_overrides"])
    if not isinstance(overrides_raw, str):
        overrides_raw = ""

    overrides_map_raw = src.get("object_overrides_map", DEFAULTS["object_overrides_map"])
    overrides_map: dict[str, dict[str, Any]] = {}
    if isinstance(overrides_map_raw, dict):
        for k, v in overrides_map_raw.items():
            if not isinstance(k, str) or not k:
                continue
            cleaned = _sanitize_override_entry(v)
            if cleaned:
                overrides_map[k] = cleaned

    filament_depths = _sanitize_filament_depth_overrides(
        src.get("filament_depth_overrides", DEFAULTS["filament_depth_overrides"])
    )

    return {
        "depth_percent": _f("depth_percent", 0.0, 100.0),
        "min_walls": normalize_min_walls(_i("min_walls", K_PAINT_MIN_WALL_LINES, K_PAINT_MAX_WALL_LINES)),
        "smooth_transition": parse_bool(src.get("smooth_transition", DEFAULTS["smooth_transition"]), True),
        "base_filament": _i("base_filament", 0, None),
        "filament_depth_overrides": filament_depths,
        "object_overrides": overrides_raw,
        "object_overrides_map": overrides_map,
    }


def resolve_object_config(base_cfg: dict[str, Any], object_name: str) -> dict[str, Any]:
    """Apply per-object overrides for `object_name`.

    Checks legacy text `object_overrides` (wildcards/comments/older configs) first:
        Head_100pct: depth=100
        Body_0pct: depth=0, walls=2, smooth=1, base=2
        Sample_*: depth=10, walls=4

    Then applies structured exact-match `object_overrides_map[object_name]` (primary
    lookup; preserves exact case and special characters such as `:`, `#`, `*`, newlines).
    """
    if not object_name:
        return base_cfg

    raw = (base_cfg.get("object_overrides") or "").strip()
    ov_map = base_cfg.get("object_overrides_map")
    exact_entry = ov_map.get(object_name) if isinstance(ov_map, dict) else None
    if not raw and not isinstance(exact_entry, dict):
        return base_cfg

    resolved = dict(base_cfg)
    if isinstance(resolved.get("filament_depth_overrides"), dict):
        resolved["filament_depth_overrides"] = dict(resolved["filament_depth_overrides"])
    explicit_depth_set = False
    if raw:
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
                        f = float(v)
                        if math.isfinite(f):
                            resolved["depth_percent"] = max(0.0, min(100.0, f))
                            explicit_depth_set = True
                    elif k in ("walls", "min_walls"):
                        f = float(v)
                        if math.isfinite(f):
                            resolved["min_walls"] = normalize_min_walls(int(round(f)))
                    elif k in ("smooth", "smooth_transition"):
                        resolved["smooth_transition"] = parse_bool(v, resolved["smooth_transition"])
                    elif k in ("base", "base_filament"):
                        f = float(v)
                        if math.isfinite(f):
                            resolved["base_filament"] = max(0, int(round(f)))
                except (ValueError, OverflowError):
                    pass

    if isinstance(exact_entry, dict):
        cleaned = _sanitize_override_entry(exact_entry)
        if "depth_percent" in cleaned:
            explicit_depth_set = True
        resolved.update(cleaned)

    # Explicitly setting an object override to 100% disables Paint Depth on that object
    # even if global per-filament depth overrides are active.
    if explicit_depth_set and float(resolved.get("depth_percent", 100.0)) >= 100.0:
        resolved["filament_depth_overrides"] = {}

    return resolved


def parse_first_float(serialized: str | None, fallback: float) -> float:
    """Parse the first finite numeric token from a slicer serialized setting string."""
    if not serialized:
        return fallback
    token = re.split(r"[,;\s]+", str(serialized).strip())[0]
    if not token:
        return fallback
    try:
        val = float(token.rstrip("%"))
        return val if math.isfinite(val) else fallback
    except (ValueError, OverflowError):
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
    except (ValueError, OverflowError):
        return fallback_mm
    if not math.isfinite(num) or num <= 0.0:
        return fallback_mm
    return (nozzle_mm * num * 0.01) if is_pct else num
