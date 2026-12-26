"""Abstract geometry backend & slicer data contracts for cross-slicer Paint Depth.

Any slicer adapter (OrcaSlicer, future PrusaSlicer/BambuStudio/Cura/CLI bridges)
only needs to supply:
  1. A `GeometryBackend` implementing 2D polygon offset/boolean/bbox ops over the
     host slicer's native polygon type (zero-copy C++ Clipper in OrcaSlicer, or
     pyclipper/shapely/Lua-native bindings in future adapters).
  2. A `SlicerObjectInput` snapshot extracted from the host's sliced layers.
"""

from __future__ import annotations

import math
from typing import Any, Protocol

from .config import K_PAINT_MAX_WALL_LINES, K_PAINT_MIN_WALL_LINES, normalize_min_walls

# Unified V6 Paint Depth constants (matching C++ V6 implementation).
K_MAX_PAINT_SMOOTH_LAYERS = 32
K_PAINT_WALL_MARGIN_MM = 0.02
K_PAINT_SEARCH_TOL_MM = 0.02
K_PAINT_RIM_EPS_MM = 0.20
K_PAINT_JUMP_NOISE_MM = 0.22
K_PAINT_TOUCH_EPS_MM = 0.25
K_PAINT_SEAM_EPS_MM = 0.15
K_PAINT_INSET_BRIDGE_MM = 1.80
K_PAINT_FULL_TERM_ASPECT = 0.40
K_PAINT_FULL_TERM_MIN_LAYERS = 3
K_PAINT_SIDE_SMOOTH_ASPECT = 0.60
K_PAINT_SIDE_SMOOTH_MIN_LAYERS = 4

BBox = tuple[int, int, int, int]


class GeometryBackend(Protocol):
    """Minimal 2D polygon boolean & offset contract implemented per slicer host."""

    def bbox(self, poly: Any) -> BBox | None:
        """Return (min_x, min_y, max_x, max_y) in scaled integer coords, or None."""
        ...

    def union(self, polys: list[Any]) -> list[Any]:
        """Merge a list of 2D polygons with holes into a clean union list."""
        ...

    def offset(self, polys: list[Any], delta: int) -> list[Any]:
        """Offset polygons by `delta` (positive = expand, negative = shrink)."""
        ...

    def diff(self, subject: list[Any], clip: list[Any]) -> list[Any]:
        """Boolean difference: subject \\ clip."""
        ...

    def intersect(self, a: list[Any], b: list[Any]) -> list[Any]:
        """Boolean intersection: a ∩ b."""
        ...


class WallLineSpec:
    """Extrusion line width pair (mm) for one printing region on a layer."""

    __slots__ = ("outer_wall_mm", "inner_wall_mm")

    def __init__(self, outer_wall_mm: float, inner_wall_mm: float) -> None:
        self.outer_wall_mm = outer_wall_mm
        self.inner_wall_mm = inner_wall_mm


class LayerInput:
    """Slicer-agnostic snapshot of a single sliced layer before perimeter generation."""

    __slots__ = ("slice_z_mm", "height_mm", "islands", "color_polys", "wall_specs")

    def __init__(
        self,
        slice_z_mm: float,
        height_mm: float,
        islands: list[Any],
        color_polys: dict[int, list[Any]],
        wall_specs: list[WallLineSpec] | None = None,
    ) -> None:
        self.slice_z_mm = slice_z_mm
        self.height_mm = height_mm
        self.islands = islands
        self.color_polys = color_polys
        self.wall_specs = wall_specs if wall_specs is not None else []


class SlicerObjectInput:
    """Slicer-agnostic snapshot of a multi-material painted object ready for Paint Depth."""

    __slots__ = (
        "name",
        "mm_to_scaled",
        "layers",
        "all_fids",
        "active_fids",
        "default_fid",
        "top_penetration_layers",
        "bottom_penetration_layers",
        "default_line_width_mm",
        "interlocking_beam",
        "is_mm_painted",
        "region_owner_fids",
    )

    def __init__(
        self,
        name: str,
        mm_to_scaled: float,
        layers: list[LayerInput],
        all_fids: set[int],
        active_fids: set[int],
        default_fid: int,
        top_penetration_layers: int = 4,
        bottom_penetration_layers: int = 3,
        default_line_width_mm: float = 0.42,
        interlocking_beam: bool = False,
        is_mm_painted: bool = True,
        region_owner_fids: list[int] | None = None,
    ) -> None:
        self.name = name
        self.mm_to_scaled = mm_to_scaled
        self.layers = layers
        self.all_fids = all_fids
        self.active_fids = active_fids
        self.default_fid = default_fid
        self.top_penetration_layers = top_penetration_layers
        self.bottom_penetration_layers = bottom_penetration_layers
        self.default_line_width_mm = default_line_width_mm
        self.interlocking_beam = interlocking_beam
        self.is_mm_painted = is_mm_painted
        self.region_owner_fids = list(region_owner_fids) if region_owner_fids is not None else []


def bb_overlap(a: BBox, b: BBox) -> bool:
    """Fast AABB intersection predicate."""
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def opening_polys(backend: GeometryBackend, polys: list[Any], radius: int) -> list[Any]:
    """Morphological opening: erode by `radius`, then dilate by `radius`."""
    if not polys or radius <= 0:
        return list(polys)
    eroded = backend.offset(polys, -radius)
    if not eroded:
        return []
    return backend.offset(eroded, radius)


def closing_polys(backend: GeometryBackend, polys: list[Any], radius: int) -> list[Any]:
    """Morphological closing: dilate by `radius`, then erode by `radius`."""
    if not polys or radius <= 0:
        return list(polys)
    expanded = backend.offset(polys, radius)
    if not expanded:
        return []
    return backend.offset(expanded, -radius)


def filter_overlapping_islands(backend: GeometryBackend, candidates: list[Any], anchor: list[Any]) -> list[Any]:
    """Keep only polygons in `candidates` that overlap at least one polygon in `anchor`."""
    if not candidates or not anchor:
        return []
    anchor_items = []
    for a in anchor:
        bb = backend.bbox(a)
        if bb is not None:
            anchor_items.append((a, bb))
    if not anchor_items:
        return []
    out = []
    for cand in candidates:
        cbb = backend.bbox(cand)
        if cbb is None:
            continue
        for a, abb in anchor_items:
            if bb_overlap(cbb, abb) and backend.intersect([cand], [a]):
                out.append(cand)
                break
    return out


def max_inscribed_radius(
    backend: GeometryBackend,
    polys: list[Any],
    lower_bound: int = 0,
    tol: int = 20000,
) -> int:
    """Binary-search largest inward offset radius keeping `polys` non-empty."""
    if not polys:
        return 0
    hi = 0
    for p in polys:
        bb = backend.bbox(p)
        if bb is not None:
            dim = min(bb[2] - bb[0], bb[3] - bb[1]) // 2
            if dim > hi:
                hi = dim
    if hi <= lower_bound:
        return lower_bound

    lo = max(0, lower_bound)
    for _ in range(14):
        if (hi - lo) <= tol:
            break
        mid = (lo + hi) // 2
        if mid <= 0:
            break
        if backend.offset(polys, -mid):
            lo = mid
        else:
            hi = mid
    return lo


def compute_layer_wall_metrics(
    layer: LayerInput,
    min_walls: int,
    mm_to_scaled: float,
    default_line_width_mm: float = 0.42,
) -> tuple[int, int]:
    """Compute `(d_min_scaled, min_core_radius_scaled)` matching libslic3r Flow spacing."""
    min_walls = normalize_min_walls(min_walls)
    layer_h = max(0.04, float(layer.height_mm))
    overlap_term = layer_h * (1.0 - math.pi * 0.25)

    max_strip_mm = 0.0
    max_core_r_mm = 0.0
    for spec in layer.wall_specs:
        ext_w = max(0.05, float(spec.outer_wall_mm))
        in_w = max(0.05, float(spec.inner_wall_mm))
        ext_s = max(0.05, ext_w - overlap_term)
        in_s = max(0.05, in_w - overlap_term)
        strip_mm = ext_w + ext_s + float(min_walls - 2) * in_s + K_PAINT_WALL_MARGIN_MM
        core_r_mm = 0.5 * (ext_w + ext_s)
        if strip_mm > max_strip_mm:
            max_strip_mm = strip_mm
        if core_r_mm > max_core_r_mm:
            max_core_r_mm = core_r_mm

    if max_strip_mm <= 0.0:
        lw = max(0.05, float(default_line_width_mm))
        ext_s = max(0.05, lw - overlap_term)
        max_strip_mm = lw + ext_s + float(min_walls - 2) * ext_s + K_PAINT_WALL_MARGIN_MM
        max_core_r_mm = 0.5 * (lw + ext_s)

    return (int(round(max_strip_mm * mm_to_scaled)), int(round(max_core_r_mm * mm_to_scaled)))


def compute_local_adaptive_core_for_island(
    backend: GeometryBackend,
    island: Any,
    island_safe: list[Any],
    depth_ratio: float,
    d_min: int,
    tol: int,
) -> tuple[list[Any], int]:
    """Compute local adaptive interior core for a single 2D island via multiscale MAT approximation.

    - `depth_ratio <= 0` or `r_max * depth_ratio <= d_min`: returns full `island_safe`.
    - Otherwise combines exact global inward offset `offset(island, -d_global)` with a
      geometric multiscale morphological medial-axis ladder so thin necks, wrists, and
      ring walls keep a continuous base core floored at `d_min` while thick lobes cut
      proportionally to their own local thickness.
    """
    if not island_safe:
        return ([], d_min)

    r_max = max_inscribed_radius(backend, [island], d_min, tol)
    if depth_ratio <= 0.0:
        return (list(island_safe), r_max)
    if r_max <= d_min:
        return ([], max(d_min, r_max))
    if int(round(r_max * depth_ratio)) <= d_min:
        return (list(island_safe), r_max)

    d_global = max(int(round(r_max * depth_ratio)), d_min)
    core = backend.offset([island], -d_global) if d_global < r_max else []

    if d_global > int(round(d_min * 1.15)):
        scales: list[int] = []
        r_cur = int(round(r_max * 0.85))
        while r_cur > d_min and len(scales) < 7:
            scales.append(r_cur)
            r_next = int(round(r_cur * 0.68))
            if r_next >= r_cur:
                break
            r_cur = r_next
        if not scales or scales[-1] > int(round(d_min * 1.1)):
            scales.append(int(round(d_min * 1.05)))

        seed_r = max(d_min, int(round(r_max * 0.92)))
        covered = backend.offset(backend.offset([island], -seed_r), seed_r)
        extra_cores: list[Any] = []
        for rk in scales:
            eroded = backend.offset([island], -rk)
            if not eroded:
                continue
            new_medial = backend.diff(eroded, covered) if covered else eroded
            if new_medial:
                dk = max(int(round(rk * depth_ratio)), d_min)
                rho_k = rk - dk
                if rho_k > tol:
                    cand_core = backend.offset(new_medial, rho_k)
                    if cand_core:
                        extra_cores.extend(cand_core)
            disk_k = backend.offset(eroded, rk)
            if disk_k:
                covered = backend.union(covered + disk_k) if covered else disk_k

        if extra_cores:
            core = backend.union(core + extra_cores) if core else backend.union(extra_cores)

    if not core:
        return ([], r_max)
    return (backend.intersect(core, island_safe), r_max)
