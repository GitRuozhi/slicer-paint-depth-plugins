"""Configuration parsing, normalization, and hierarchical per-filament / per-object resolution.

Resolution chain:
  1. Global 4 options (`depth_percent`, `min_walls`, `smooth_transition`, `base_filament`)
  2. Optional Global per-filament table (`per_filament_enabled` + `filament_overrides[slot]`),
     where each slot row has `follow_global`, `depth_percent`, `min_walls`.
  3. Optional Per-object table (`object_overrides_map[obj_name]`), where each object row has:
       - `follow_global` (controls object's base depth/walls/smooth/base)
       - `per_filament_enabled` (reveals per-filament sub-rows under that object)
       - `filament_overrides[slot]` with `follow_prev`, `depth_percent`, `min_walls`.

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
    "per_filament_enabled": False,
    "filament_overrides": {},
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


def _parse_slot_key(k: Any) -> str | None:
    if isinstance(k, bool):
        return None
    if isinstance(k, int):
        slot = k
    elif isinstance(k, str):
        ks = k.strip()
        if not ks.isdigit():
            return None
        slot = int(ks)
    else:
        return None
    return str(slot) if slot > 0 else None


def _sanitize_filament_entry(raw: Any, follow_key: str) -> dict[str, Any]:
    """Validate one filament override row `{follow_key, depth_percent?, min_walls?}`."""
    if not isinstance(raw, dict):
        # Legacy shorthand: bare numeric depth_percent
        if not isinstance(raw, bool):
            try:
                f = float(raw)
                if math.isfinite(f):
                    return {follow_key: False, "depth_percent": max(0.0, min(100.0, f))}
            except (TypeError, ValueError, OverflowError):
                pass
        return {}

    follow = parse_bool(raw.get(follow_key, False), False)
    out: dict[str, Any] = {follow_key: follow}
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
    return out


def _sanitize_filament_overrides(raw: Any, follow_key: str) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for k, v in raw.items():
        sk = _parse_slot_key(k)
        if sk is None:
            continue
        entry = _sanitize_filament_entry(v, follow_key)
        if not entry:
            continue
        # Only store active custom overrides (follow == False) with at least one param or explicit flag
        if not entry.get(follow_key, True):
            out[sk] = entry
    return out


def _sanitize_override_entry(raw: Any) -> dict[str, Any]:
    """Validate and clamp a single structured per-object override entry dict."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    if "follow_global" in raw:
        out["follow_global"] = parse_bool(raw["follow_global"], False)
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
    if "per_filament_enabled" in raw:
        out["per_filament_enabled"] = parse_bool(raw["per_filament_enabled"], False)
    if "filament_overrides" in raw:
        sub = _sanitize_filament_overrides(raw["filament_overrides"], "follow_prev")
        if sub:
            out["filament_overrides"] = sub
    return out


def get_effective_filament_params(cfg: dict[str, Any], fid: int) -> tuple[float, int]:
    """Resolve effective `(depth_percent, min_walls)` for 1-based filament slot `fid`."""
    base_depth = max(0.0, min(100.0, float(cfg.get("depth_percent", DEFAULTS["depth_percent"]))))
    base_walls = normalize_min_walls(int(cfg.get("min_walls", DEFAULTS["min_walls"])))

    if not cfg.get("per_filament_enabled", False) or fid <= 0:
        return (base_depth, base_walls)

    ov = cfg.get("filament_overrides")
    if isinstance(ov, dict):
        entry = ov.get(str(fid))
        if entry is None:
            entry = ov.get(fid)
        if isinstance(entry, dict):
            # Support both global ("follow_global") and resolved/object ("follow_prev") keys
            if not entry.get("follow_global", False) and not entry.get("follow_prev", False):
                d = base_depth
                w = base_walls
                if "depth_percent" in entry and not isinstance(entry["depth_percent"], bool):
                    try:
                        f = float(entry["depth_percent"])
                        if math.isfinite(f):
                            d = max(0.0, min(100.0, f))
                    except (TypeError, ValueError, OverflowError):
                        pass
                if "min_walls" in entry and not isinstance(entry["min_walls"], bool):
                    try:
                        f = float(entry["min_walls"])
                        if math.isfinite(f):
                            w = normalize_min_walls(int(round(f)))
                    except (TypeError, ValueError, OverflowError):
                        pass
                return (d, w)
    return (base_depth, base_walls)


def get_effective_filament_depth(cfg: dict[str, Any], fid: int) -> float:
    """Resolve effective `depth_percent` (0..100) for 1-based filament slot `fid`."""
    return get_effective_filament_params(cfg, fid)[0]


def get_effective_filament_min_walls(cfg: dict[str, Any], fid: int) -> int:
    """Resolve effective `min_walls` (even in [2, 100]) for 1-based filament slot `fid`."""
    return get_effective_filament_params(cfg, fid)[1]


def has_any_active_paint_depth(cfg: dict[str, Any], fids: Iterable[int] | None = None) -> bool:
    """Return True if global depth or any enabled per-filament depth is < 100%."""
    if fids is not None:
        return any(get_effective_filament_depth(cfg, int(f)) < 100.0 for f in fids)
    if float(cfg.get("depth_percent", DEFAULTS["depth_percent"])) < 100.0:
        return True
    if cfg.get("per_filament_enabled", False):
        ov = cfg.get("filament_overrides")
        if isinstance(ov, dict):
            for entry in ov.values():
                if not isinstance(entry, dict):
                    continue
                if entry.get("follow_global", False) or entry.get("follow_prev", False):
                    continue
                v = entry.get("depth_percent")
                if v is not None and not isinstance(v, bool):
                    try:
                        f = float(v)
                        if math.isfinite(f) and f < 100.0:
                            return True
                    except (TypeError, ValueError, OverflowError):
                        pass
    return False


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

    per_fil_enabled = parse_bool(src.get("per_filament_enabled", DEFAULTS["per_filament_enabled"]), False)
    fil_ov = _sanitize_filament_overrides(src.get("filament_overrides", {}), "follow_global")

    # Backward compatibility with v1.2.0-beta.1 `filament_depth_overrides`
    if not fil_ov and isinstance(src.get("filament_depth_overrides"), dict):
        legacy_fil = _sanitize_filament_overrides(src["filament_depth_overrides"], "follow_global")
        if legacy_fil:
            fil_ov = legacy_fil
            if "per_filament_enabled" not in src:
                per_fil_enabled = True

    return {
        "depth_percent": _f("depth_percent", 0.0, 100.0),
        "min_walls": normalize_min_walls(_i("min_walls", K_PAINT_MIN_WALL_LINES, K_PAINT_MAX_WALL_LINES)),
        "smooth_transition": parse_bool(src.get("smooth_transition", DEFAULTS["smooth_transition"]), True),
        "base_filament": _i("base_filament", 0, None),
        "per_filament_enabled": per_fil_enabled,
        "filament_overrides": fil_ov,
        "object_overrides": overrides_raw,
        "object_overrides_map": overrides_map,
    }


def resolve_object_config(base_cfg: dict[str, Any], object_name: str) -> dict[str, Any]:
    """Resolve effective config for `object_name` across Global -> Global Filament Table -> Object -> Object Sub-rows."""
    if not object_name:
        return base_cfg

    raw = (base_cfg.get("object_overrides") or "").strip()
    ov_map = base_cfg.get("object_overrides_map")
    exact_entry = ov_map.get(object_name) if isinstance(ov_map, dict) else None
    if not raw and not isinstance(exact_entry, dict):
        return base_cfg

    resolved = dict(base_cfg)
    global_per_fil = bool(base_cfg.get("per_filament_enabled", False))
    global_fil_ov: dict[str, dict[str, Any]] = {}
    if global_per_fil and isinstance(base_cfg.get("filament_overrides"), dict):
        for sk, ent in base_cfg["filament_overrides"].items():
            if isinstance(ent, dict) and not ent.get("follow_global", False):
                global_fil_ov[str(sk)] = dict(ent)

    resolved["per_filament_enabled"] = global_per_fil
    resolved["filament_overrides"] = {k: dict(v) for k, v in global_fil_ov.items()}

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

    obj_per_fil = False
    if isinstance(exact_entry, dict):
        cleaned = _sanitize_override_entry(exact_entry)
        # Backward compatibility: legacy entries without `follow_global` mean custom object override (False)
        obj_follow_global = cleaned.get("follow_global", False)
        if not obj_follow_global:
            for field in ("depth_percent", "min_walls", "smooth_transition", "base_filament"):
                if field in cleaned:
                    resolved[field] = cleaned[field]
            if "depth_percent" in cleaned:
                explicit_depth_set = True

        obj_per_fil = bool(cleaned.get("per_filament_enabled", False))
        if obj_per_fil:
            # Start from front-table custom overrides (slots with `follow_prev=True` inherit them,
            # or fall back to this object's base depth/walls if not overridden in front table).
            merged_fil = {k: dict(v) for k, v in global_fil_ov.items()}
            sub_ov = cleaned.get("filament_overrides")
            if isinstance(sub_ov, dict):
                for sk, ent in sub_ov.items():
                    if isinstance(ent, dict) and not ent.get("follow_prev", False):
                        merged_fil[str(sk)] = {
                            "follow_global": False,
                            "depth_percent": ent.get("depth_percent", resolved["depth_percent"]),
                            "min_walls": ent.get("min_walls", resolved["min_walls"]),
                        }
            resolved["per_filament_enabled"] = bool(merged_fil)
            resolved["filament_overrides"] = merged_fil

    # If an object explicitly disables Paint Depth via depth=100% AND did not enable
    # its own per-filament overrides, disable Paint Depth completely on this object.
    if not obj_per_fil and explicit_depth_set and float(resolved.get("depth_percent", 100.0)) >= 100.0:
        resolved["per_filament_enabled"] = False
        resolved["filament_overrides"] = {}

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
