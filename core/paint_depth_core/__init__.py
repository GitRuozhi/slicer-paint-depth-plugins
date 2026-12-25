"""Slicer-agnostic Paint Depth core engine (V6 algorithm)."""

from .algorithm import K_MAX_PAINT_SMOOTH_LAYERS, PaintDepthResult, run_paint_depth
from .backend import (
    GeometryBackend,
    LayerInput,
    SlicerObjectInput,
    compute_layer_wall_metrics,
    compute_local_adaptive_core_for_island,
    max_inscribed_radius,
)
from .config import (
    DEFAULTS,
    normalize_min_walls,
    parse_bool,
    parse_config,
    parse_first_float,
    resolve_line_width_mm,
    resolve_object_config,
)
from .ui_html import render_config_ui

__all__ = [
    "DEFAULTS",
    "K_MAX_PAINT_SMOOTH_LAYERS",
    "GeometryBackend",
    "LayerInput",
    "SlicerObjectInput",
    "PaintDepthResult",
    "normalize_min_walls",
    "parse_bool",
    "parse_config",
    "parse_first_float",
    "resolve_line_width_mm",
    "resolve_object_config",
    "compute_layer_wall_metrics",
    "compute_local_adaptive_core_for_island",
    "max_inscribed_radius",
    "run_paint_depth",
    "render_config_ui",
]
