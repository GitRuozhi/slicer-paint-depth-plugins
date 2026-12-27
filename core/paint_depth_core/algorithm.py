"""Slicer-agnostic V6 Paint Depth engine.

Implements:
  1. Top/bottom penetration layer reconstruction & protection (0.35 mm opening filter)
  2. Per-island surface base exposure detection (avoids unnecessary hidden cores on 100%-painted layers)
  3. Local adaptive interior core + dynamic even minimum wall-line floor
  4. Bidirectional dual-curve Z-axis smoothing (32-layer cap: quarter-ellipse bowl + C1 cosine S-curve)
  5. Multi-color independent seam smoothing & same-color geometry step shielding
  6. Top/bottom penetration bevels (inner-corner continuity + penetration slab bevel)
  7. Explicit base filament override routing
"""

from __future__ import annotations

import math
from typing import Any, Callable

from .backend import (
    K_MAX_PAINT_SMOOTH_LAYERS,
    K_PAINT_FULL_TERM_ASPECT,
    K_PAINT_FULL_TERM_MIN_LAYERS,
    K_PAINT_INSET_BRIDGE_MM,
    K_PAINT_JUMP_NOISE_MM,
    K_PAINT_RIM_EPS_MM,
    K_PAINT_SEAM_EPS_MM,
    K_PAINT_SEARCH_TOL_MM,
    K_PAINT_SIDE_SMOOTH_ASPECT,
    K_PAINT_SIDE_SMOOTH_MIN_LAYERS,
    K_PAINT_TOUCH_EPS_MM,
    GeometryBackend,
    SlicerObjectInput,
    closing_polys,
    compute_layer_wall_metrics,
    compute_local_adaptive_core_for_island,
    filter_overlapping_islands,
    max_inscribed_radius,
    opening_polys,
)
from .config import get_effective_filament_params, has_any_active_paint_depth, normalize_min_walls


def _weld_micro_seams(
    backend: GeometryBackend,
    polys: list[Any],
    clip_islands: list[Any],
    exclude: list[Any],
    eps: int,
) -> list[Any]:
    """Weld sub-tolerance Voronoi quantization micro-gaps (<= 2*eps) between merged
    regions while staying strictly inside `clip_islands` and never overlapping `exclude`.
    """
    if not polys or eps <= 0:
        return polys
    closed = closing_polys(backend, polys, eps)
    if not closed:
        return polys
    if clip_islands:
        closed = backend.intersect(closed, clip_islands)
    if exclude and closed:
        closed = backend.diff(closed, exclude)
    return closed


def _select_fallback_base_fid(obj: SlicerObjectInput, backend: GeometryBackend) -> int:
    """Pick the highest-area base filament candidate when `default_fid` is unset/ambiguous."""
    candidates = [f for f in obj.region_owner_fids if f in obj.all_fids]
    if not candidates:
        candidates = sorted(obj.all_fids)
    if len(candidates) == 1:
        return candidates[0]

    areas: dict[int, float] = {f: 0.0 for f in candidates}
    cand_set = set(candidates)
    for layer in obj.layers:
        for fid, plist in layer.color_polys.items():
            if fid not in cand_set:
                continue
            for p in plist:
                bb = backend.bbox(p)
                if bb is not None:
                    areas[fid] += float(bb[2] - bb[0]) * float(bb[3] - bb[1])

    best_fid = candidates[0]
    best_area = areas[best_fid]
    for f in candidates[1:]:
        a = areas[f]
        if a > best_area or (a == best_area and f < best_fid and not obj.region_owner_fids):
            best_fid = f
            best_area = a
    return best_fid


class PaintDepthResult:
    """Output of running the V6 Paint Depth engine on one sliced object."""

    __slots__ = (
        "applied",
        "cancelled",
        "touched_layers",
        "total_layers",
        "base_fid",
        "message",
        "layers_modified",
        "color_polys",
    )

    def __init__(
        self,
        applied: bool = False,
        cancelled: bool = False,
        touched_layers: int = 0,
        total_layers: int = 0,
        base_fid: int = 0,
        message: str = "",
        layers_modified: list[bool] | None = None,
        color_polys: list[dict[int, list[Any]]] | None = None,
    ) -> None:
        self.applied = applied
        self.cancelled = cancelled
        self.touched_layers = touched_layers
        self.total_layers = total_layers
        self.base_fid = base_fid
        self.message = message
        self.layers_modified = layers_modified if layers_modified is not None else []
        self.color_polys = color_polys if color_polys is not None else []


def run_paint_depth(
    obj: SlicerObjectInput,
    backend: GeometryBackend,
    cfg: dict[str, Any],
    is_cancelled: Callable[[], bool] | None = None,
) -> PaintDepthResult:
    """Execute the full V6 Paint Depth pipeline on `obj` using `backend`."""
    layers = obj.layers
    num_layers = len(layers)
    cancelled_fn = is_cancelled or (lambda: False)

    if num_layers == 0 or obj.interlocking_beam or not obj.is_mm_painted:
        return PaintDepthResult(total_layers=num_layers)

    depth_percent = float(cfg["depth_percent"])
    if not has_any_active_paint_depth(cfg):
        return PaintDepthResult(total_layers=num_layers)

    if len(obj.active_fids) < 2:
        return PaintDepthResult(total_layers=num_layers)

    requested_base = int(cfg["base_filament"])
    if requested_base > 0:
        if requested_base not in obj.all_fids:
            return PaintDepthResult(
                total_layers=num_layers,
                message=(
                    f"Paint Depth skipped '{obj.name}': requested base filament {requested_base} "
                    f"has no region on this object (available: {sorted(obj.all_fids)})."
                ),
            )
        base_fid = requested_base
    else:
        if obj.default_fid in obj.all_fids:
            base_fid = obj.default_fid
        else:
            base_fid = _select_fallback_base_fid(obj, backend)

    non_base_fids = sorted(f for f in obj.active_fids if f != base_fid)
    if not non_base_fids:
        return PaintDepthResult(total_layers=num_layers, base_fid=base_fid)

    color_params: dict[int, tuple[float, int]] = {
        c: get_effective_filament_params(cfg, c) for c in non_base_fids
    }
    color_depth_pct: dict[int, float] = {c: color_params[c][0] for c in non_base_fids}
    color_min_walls: dict[int, int] = {c: color_params[c][1] for c in non_base_fids}
    cuttable_fids = [c for c in non_base_fids if color_depth_pct[c] < 100.0]
    if not cuttable_fids:
        return PaintDepthResult(total_layers=num_layers, base_fid=base_fid)

    distinct_non_base_params = {color_params[c] for c in non_base_fids}
    is_uniform_depth = len(cuttable_fids) == len(non_base_fids) and len(distinct_non_base_params) == 1

    mm_to_scaled = float(obj.mm_to_scaled)
    tol = max(1, int(round(K_PAINT_SEARCH_TOL_MM * mm_to_scaled)))
    rim_eps = max(1, int(round(K_PAINT_RIM_EPS_MM * mm_to_scaled)))
    jump_noise_r = max(1, int(round(K_PAINT_JUMP_NOISE_MM * mm_to_scaled)))
    touch_eps = max(1, int(round(K_PAINT_TOUCH_EPS_MM * mm_to_scaled)))
    seam_eps = max(1, int(round(K_PAINT_SEAM_EPS_MM * mm_to_scaled)))
    inset_bridge = max(1, int(round(K_PAINT_INSET_BRIDGE_MM * mm_to_scaled)))

    uniform_depth_ratio = (
        max(0.0, min(1.0, color_depth_pct[cuttable_fids[0]] * 0.01))
        if is_uniform_depth
        else max(0.0, min(1.0, depth_percent * 0.01))
    )
    min_walls = color_min_walls[cuttable_fids[0]] if is_uniform_depth else normalize_min_walls(int(cfg["min_walls"]))
    smooth_transition = bool(cfg["smooth_transition"])

    islands: list[list[Any]] = [list(layer.islands) for layer in layers]
    color_polys: list[dict[int, list[Any]]] = [
        {fid: list(plist) for fid, plist in layer.color_polys.items()}
        for layer in layers
    ]

    # Step 1: Reconstruct top & bottom paint penetration layer protection (`tb[c][z]`).
    # Morphological opening (0.35 mm) prevents thin slivers on sloped/twisted side walls
    # from being misclassified as horizontal top/bottom ledges.
    top_n = max(0, int(obj.top_penetration_layers))
    bot_n = max(0, int(obj.bottom_penetration_layers))
    tb: dict[int, list[list[Any]]] = {c: [[] for _ in range(num_layers)] for c in non_base_fids}

    if top_n > 0 or bot_n > 0:
        tb_open_r = max(1, int(round(0.35 * mm_to_scaled)))
        for z in range(num_layers):
            if cancelled_fn():
                return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
            if not islands[z]:
                continue
            if top_n > 0:
                if z == num_layers - 1:
                    top_exp = islands[z]
                else:
                    raw_top = backend.diff(islands[z], islands[z + 1])
                    opened_top = opening_polys(backend, raw_top, tb_open_r) if raw_top else []
                    top_exp = (
                        backend.intersect(backend.offset(opened_top, 2 * tol), raw_top)
                        if opened_top
                        else []
                    )
                if top_exp:
                    for c in non_base_fids:
                        if c not in color_polys[z]:
                            continue
                        top_c = backend.intersect(top_exp, color_polys[z][c])
                        if not top_c:
                            continue
                        for k in range(z, max(-1, z - top_n), -1):
                            if c not in color_polys[k]:
                                break
                            proj = backend.intersect(top_c, color_polys[k][c])
                            if not proj:
                                break
                            tb[c][k].extend(proj)
            if bot_n > 0:
                if z == 0:
                    bot_exp = islands[z]
                else:
                    raw_bot = backend.diff(islands[z], islands[z - 1])
                    opened_bot = opening_polys(backend, raw_bot, tb_open_r) if raw_bot else []
                    bot_exp = (
                        backend.intersect(backend.offset(opened_bot, 2 * tol), raw_bot)
                        if opened_bot
                        else []
                    )
                if bot_exp:
                    for c in non_base_fids:
                        if c not in color_polys[z]:
                            continue
                        bot_c = backend.intersect(bot_exp, color_polys[z][c])
                        if not bot_c:
                            continue
                        for k in range(z, min(num_layers, z + bot_n)):
                            if c not in color_polys[k]:
                                break
                            proj = backend.intersect(bot_c, color_polys[k][c])
                            if not proj:
                                break
                            tb[c][k].extend(proj)
        for c in non_base_fids:
            for z in range(num_layers):
                if len(tb[c][z]) > 1:
                    tb[c][z] = backend.union(tb[c][z])

    # Separate top/bottom penetration regions from side paint (mirrors C++ V6 where
    # `segmented_regions` holds side paint only and `top_and_bottom_layers` is kept intact).
    side_color_polys: list[dict[int, list[Any]]] = [
        {fid: list(plist) for fid, plist in color_polys[z].items()}
        for z in range(num_layers)
    ]
    if top_n > 0 or bot_n > 0:
        for c in non_base_fids:
            for z in range(num_layers):
                if tb[c][z] and side_color_polys[z].get(c):
                    side_color_polys[z][c] = backend.diff(side_color_polys[z][c], tb[c][z])

    # Step 2: Surface base exposure per island (`island_has_body`).
    island_has_body: list[list[bool]] = []
    any_layer_exposes_base = requested_base == 0
    for z in range(num_layers):
        if cancelled_fn():
            return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
        base_z = color_polys[z].get(base_fid, [])
        flags: list[bool] = []
        for isl in islands[z]:
            if not base_z:
                flags.append(False)
                continue
            inner = backend.offset([isl], -rim_eps)
            rim = backend.diff([isl], inner) if inner else [isl]
            exposed = bool(backend.intersect(base_z, rim))
            flags.append(exposed)
            if exposed:
                any_layer_exposes_base = True
        island_has_body.append(flags)

    # Step 3 (Phase 1): Per-layer safe interior and target local adaptive core.
    layer_d_min: list[int] = [0] * num_layers
    layer_d_min_by_color: dict[int, list[int]] = (
        {} if is_uniform_depth else {c: [0] * num_layers for c in cuttable_fids}
    )
    layer_min_core_r: list[int] = [0] * num_layers
    safe_inner: list[list[Any]] = [[] for _ in range(num_layers)]
    safe_inner_by_color: dict[int, list[list[Any]]] = (
        {} if is_uniform_depth else {c: [[] for _ in range(num_layers)] for c in cuttable_fids}
    )
    raw_core: list[list[Any]] = [[] for _ in range(num_layers)]
    raw_core_by_color: dict[int, list[list[Any]]] = (
        {} if is_uniform_depth else {c: [[] for _ in range(num_layers)] for c in cuttable_fids}
    )
    actual_raw_base: list[list[Any]] = [[] for _ in range(num_layers)]
    raw_body_in_safe: list[list[Any]] = [[] for _ in range(num_layers)]
    layer_max_depth: list[int] = [0] * num_layers
    layer_max_depth_by_color: dict[int, list[int]] = (
        {} if is_uniform_depth else {c: [0] * num_layers for c in cuttable_fids}
    )
    layer_has_paint: list[bool] = [False] * num_layers

    unique_cuttable_walls: list[int] = (
        [min_walls] if is_uniform_depth else sorted({color_min_walls[c] for c in cuttable_fids})
    )
    widest_walls = unique_cuttable_walls[0]

    for z in range(num_layers):
        if cancelled_fn():
            return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")

        has_any_non_base_full = any(bool(color_polys[z].get(c)) for c in non_base_fids)
        active_cuttable_z = [c for c in cuttable_fids if color_polys[z].get(c)]
        has_cuttable = bool(active_cuttable_z)
        layer_has_paint[z] = has_any_non_base_full if is_uniform_depth else has_cuttable

        if is_uniform_depth:
            d_min, min_core_r = compute_layer_wall_metrics(
                layers[z], min_walls, mm_to_scaled, obj.default_line_width_mm
            )
            layer_d_min[z] = d_min
            layer_min_core_r[z] = min_core_r

            for idx, isl in enumerate(islands[z]):
                isl_safe = backend.offset([isl], -d_min) if d_min > 0 else [isl]
                if not isl_safe:
                    continue
                safe_inner[z].extend(isl_safe)

                has_surface_body = (not any_layer_exposes_base) or (
                    idx < len(island_has_body[z]) and island_has_body[z][idx]
                )
                if not layer_has_paint[z] or not has_surface_body:
                    continue

                isl_core, r_max = compute_local_adaptive_core_for_island(
                    backend, isl, isl_safe, uniform_depth_ratio, d_min, tol
                )
                d_target = max(int(round(r_max * uniform_depth_ratio)), d_min)
                if d_target > layer_max_depth[z]:
                    layer_max_depth[z] = d_target
                if isl_core:
                    raw_core[z].extend(isl_core)

            if len(safe_inner[z]) > 1:
                safe_inner[z] = backend.union(safe_inner[z])
            if len(raw_core[z]) > 1:
                raw_core[z] = backend.union(raw_core[z])
            if smooth_transition and safe_inner[z]:
                if not has_any_non_base_full:
                    raw_body_in_safe[z] = list(safe_inner[z])
                else:
                    body_z = list(color_polys[z].get(base_fid, []))
                    if raw_core[z]:
                        body_z.extend(raw_core[z])
                    if body_z:
                        raw_body_in_safe[z] = backend.intersect(backend.union(body_z), safe_inner[z])
        else:
            d_min_by_w: dict[int, int] = {}
            min_core_r = 0
            for w in unique_cuttable_walls:
                dm_w, mcr = compute_layer_wall_metrics(
                    layers[z], w, mm_to_scaled, obj.default_line_width_mm
                )
                d_min_by_w[w] = dm_w
                if mcr > min_core_r:
                    min_core_r = mcr
            layer_d_min[z] = d_min_by_w[widest_walls]
            layer_min_core_r[z] = min_core_r
            for c in cuttable_fids:
                layer_d_min_by_color[c][z] = d_min_by_w[color_min_walls[c]]

            needed_pairs_z = sorted(
                {(max(0.0, min(1.0, color_depth_pct[c] * 0.01)), color_min_walls[c]) for c in active_cuttable_z}
            )

            for idx, isl in enumerate(islands[z]):
                isl_safe_by_w: dict[int, list[Any]] = {}
                for w in unique_cuttable_walls:
                    dm_w = d_min_by_w[w]
                    isl_safe_by_w[w] = backend.offset([isl], -dm_w) if dm_w > 0 else [isl]

                wide_safe = isl_safe_by_w[widest_walls]
                if wide_safe:
                    safe_inner[z].extend(wide_safe)
                for c in cuttable_fids:
                    sc = isl_safe_by_w[color_min_walls[c]]
                    if sc:
                        safe_inner_by_color[c][z].extend(sc)

                has_surface_body = (not any_layer_exposes_base) or (
                    idx < len(island_has_body[z]) and island_has_body[z][idx]
                )
                if not has_cuttable or not has_surface_body:
                    continue

                pair_cache: dict[tuple[float, int], tuple[list[Any], int]] = {}
                for ratio, w in needed_pairs_z:
                    sc_w = isl_safe_by_w[w]
                    if not sc_w:
                        pair_cache[(ratio, w)] = ([], d_min_by_w[w])
                    else:
                        pair_cache[(ratio, w)] = compute_local_adaptive_core_for_island(
                            backend, isl, sc_w, ratio, d_min_by_w[w], tol
                        )

                for c in active_cuttable_z:
                    ratio_c = max(0.0, min(1.0, color_depth_pct[c] * 0.01))
                    w_c = color_min_walls[c]
                    isl_core_c, r_max_c = pair_cache[(ratio_c, w_c)]
                    d_target_c = max(int(round(r_max_c * ratio_c)), d_min_by_w[w_c])
                    if d_target_c > layer_max_depth_by_color[c][z]:
                        layer_max_depth_by_color[c][z] = d_target_c
                    if d_target_c > layer_max_depth[z]:
                        layer_max_depth[z] = d_target_c
                    if isl_core_c:
                        raw_core_by_color[c][z].extend(isl_core_c)

            if len(safe_inner[z]) > 1:
                safe_inner[z] = backend.union(safe_inner[z])
            for c in cuttable_fids:
                if len(safe_inner_by_color[c][z]) > 1:
                    safe_inner_by_color[c][z] = backend.union(safe_inner_by_color[c][z])

            body_z = list(color_polys[z].get(base_fid, []))
            kept_non_base_z: list[Any] = []
            for c in non_base_fids:
                seg_c = color_polys[z].get(c)
                if not seg_c:
                    continue
                if c in active_cuttable_z:
                    if len(raw_core_by_color[c][z]) > 1:
                        raw_core_by_color[c][z] = backend.union(raw_core_by_color[c][z])
                    if raw_core_by_color[c][z]:
                        reclaimed_c = backend.intersect(seg_c, raw_core_by_color[c][z])
                        if reclaimed_c:
                            body_z.extend(reclaimed_c)
                        kept_c = backend.diff(seg_c, raw_core_by_color[c][z])
                        if kept_c:
                            kept_non_base_z.extend(kept_c)
                    else:
                        kept_non_base_z.extend(seg_c)
                else:
                    kept_non_base_z.extend(seg_c)
            if len(body_z) > 1:
                body_z = backend.union(body_z)
                kept_u = backend.union(kept_non_base_z) if len(kept_non_base_z) > 1 else kept_non_base_z
                body_z = _weld_micro_seams(backend, body_z, islands[z], kept_u, tol)
            actual_raw_base[z] = body_z
            if smooth_transition and safe_inner[z]:
                if not has_any_non_base_full:
                    raw_body_in_safe[z] = list(safe_inner[z])
                elif body_z:
                    raw_body_in_safe[z] = backend.intersect(body_z, safe_inner[z])

    # Helper: same-color step shield.
    def same_color_step_shield(z0: int, z_next: int, single_color: int) -> list[Any]:
        if not layer_has_paint[z_next]:
            return []
        c_list = [single_color] if single_color >= 1 else cuttable_fids
        shield: list[Any] = []
        for c in c_list:
            if c not in cuttable_fids:
                continue
            safe_next_c = safe_inner[z_next] if is_uniform_depth else safe_inner_by_color[c][z_next]
            if not safe_next_c:
                continue
            seg_next = color_polys[z_next].get(c)
            if not seg_next:
                continue
            tb_z0 = tb[c][z0]
            if not tb_z0:
                continue
            tb_z0_touch = backend.offset(tb_z0, touch_eps)
            if not backend.intersect(seg_next, tb_z0_touch):
                continue
            core_next_c = raw_core[z_next] if is_uniform_depth else raw_core_by_color[c][z_next]
            side_c_next = backend.diff(seg_next, core_next_c) if core_next_c else seg_next
            side_c_next = backend.intersect(side_c_next, safe_next_c)
            if not side_c_next:
                continue
            max_depth_c = layer_max_depth[z_next] if is_uniform_depth else layer_max_depth_by_color[c][z_next]
            d_min_next_c = layer_d_min[z_next] if is_uniform_depth else layer_d_min_by_color[c][z_next]
            if max_depth_c > 0:
                base_reach = max_depth_c
            else:
                base_reach = d_min_next_c + 2 * max_inscribed_radius(backend, side_c_next, 0, tol)
            reach = base_reach + touch_eps
            local_shield = backend.intersect(side_c_next, backend.offset(tb_z0, reach))
            if local_shield:
                shield.extend(local_shield)
        return backend.union(shield) if len(shield) > 1 else shield

    # Step 4 (Phase 2A & 2B): Bidirectional dual-curve Z-smoothing (32-layer cap).
    def propagate_field(
        field_in_safe: list[list[Any]],
        safe_fence: list[list[Any]],
        single_color: int = -1,
    ) -> list[list[Any]]:
        out_extra: list[list[Any]] = [[] for _ in range(num_layers)]
        for direction in (+1, -1):
            for z0 in range(num_layers):
                if cancelled_fn():
                    return out_extra
                z_next = z0 + direction
                if z_next < 0 or z_next >= num_layers:
                    continue
                if not field_in_safe[z0] or not safe_fence[z_next]:
                    continue

                dz_ref = max(0.05, float(layers[z_next].height_mm))
                z0_mm = float(layers[z0].slice_z_mm)
                raw_cap_z = z0 + direction * K_MAX_PAINT_SMOOTH_LAYERS
                has_cap_span = 0 <= raw_cap_z < num_layers
                max_z_span = abs(float(layers[raw_cap_z].slice_z_mm) - z0_mm) if has_cap_span else 0.0

                clipped_sources = backend.intersect(field_in_safe[z0], safe_fence[z_next])
                if not clipped_sources:
                    continue
                shield = same_color_step_shield(z0, z_next, single_color)
                if shield:
                    clipped_sources = backend.diff(clipped_sources, shield)
                    if not clipped_sources:
                        continue

                for src_island in clipped_sources:
                    overlap_next = (
                        backend.intersect([src_island], field_in_safe[z_next])
                        if field_in_safe[z_next]
                        else []
                    )
                    jump = [src_island] if not overlap_next else backend.diff([src_island], overlap_next)
                    if not jump:
                        continue
                    jump = opening_polys(backend, jump, jump_noise_r)
                    if not jump:
                        continue

                    r_src = max_inscribed_radius(backend, [src_island], 0, tol)
                    if r_src <= tol:
                        continue

                    is_full_termination = len(overlap_next) == 0
                    if is_full_termination:
                        width_scaled = r_src
                    else:
                        r_jump = max_inscribed_radius(backend, jump, 0, tol)
                        width_scaled = min(r_src, 2 * r_jump)
                    if width_scaled <= tol:
                        continue

                    width_mm = float(width_scaled) / mm_to_scaled
                    aspect = K_PAINT_FULL_TERM_ASPECT if is_full_termination else K_PAINT_SIDE_SMOOTH_ASPECT
                    min_l = K_PAINT_FULL_TERM_MIN_LAYERS if is_full_termination else K_PAINT_SIDE_SMOOTH_MIN_LAYERS
                    dome_layers = max(min_l, min(K_MAX_PAINT_SMOOTH_LAYERS, int(round(aspect * width_mm / dz_ref))))
                    dome_h = float(dome_layers) * dz_ref
                    if has_cap_span and max_z_span < dome_h:
                        dome_h = max_z_span
                    if dome_h <= 1e-6:
                        continue

                    z = z_next
                    steps_taken = 0
                    while 0 <= z < num_layers and steps_taken < K_MAX_PAINT_SMOOTH_LAYERS:
                        if cancelled_fn():
                            return out_extra
                        h_mm = abs(float(layers[z].slice_z_mm) - z0_mm)
                        if h_mm >= dome_h or not safe_fence[z]:
                            break
                        t = h_mm / dome_h
                        if is_full_termination:
                            erosion = int(round(width_scaled * (1.0 - math.sqrt(max(0.0, 1.0 - t * t)))))
                        else:
                            erosion = int(round(width_scaled * 0.5 * (1.0 - math.cos(math.pi * t))))
                        eroded = backend.offset([src_island], -erosion) if erosion > 0 else [src_island]
                        if not eroded:
                            break
                        prop = backend.intersect(eroded, safe_fence[z])
                        if not prop:
                            break
                        if field_in_safe[z] and not backend.diff(prop, field_in_safe[z]):
                            break
                        out_extra[z].extend(prop)
                        z += direction
                        steps_taken += 1
        return out_extra

    smoothed_extra: list[list[Any]] = [[] for _ in range(num_layers)]
    color_smoothed_extra: dict[int, list[list[Any]]] = {}

    if smooth_transition and num_layers > 1:
        smoothed_extra = propagate_field(raw_body_in_safe, safe_inner, -1)

        # Phase 2B: Per-color independent smoothing when >= 2 non-base side colors exist inside safe_inner.
        color_in_safe: dict[int, list[list[Any]]] = {c: [[] for _ in range(num_layers)] for c in cuttable_fids}
        active_multi_colors: list[int] = []
        active_any_colors: int = 0
        for c in non_base_fids:
            any_c = False
            is_cut = c in cuttable_fids
            fence_c = safe_inner if (is_uniform_depth or not is_cut) else safe_inner_by_color[c]
            for z in range(num_layers):
                if not fence_c[z]:
                    continue
                seg_c = color_polys[z].get(c)
                if not seg_c:
                    continue
                if is_cut:
                    if not layer_has_paint[z]:
                        continue
                    core_c = raw_core[z] if is_uniform_depth else raw_core_by_color[c][z]
                    non_base = backend.diff(seg_c, core_c) if core_c else seg_c
                    if not non_base:
                        continue
                    in_safe = backend.intersect(non_base, fence_c[z])
                    if in_safe:
                        color_in_safe[c][z] = in_safe
                        any_c = True
                else:
                    if backend.intersect(seg_c, fence_c[z]):
                        any_c = True
            if any_c:
                active_any_colors += 1
                if is_cut:
                    active_multi_colors.append(c)

        if active_any_colors >= 2 and active_multi_colors:
            for c in active_multi_colors:
                fence_c = safe_inner if is_uniform_depth else safe_inner_by_color[c]
                non_color_in_safe = [
                    (
                        list(fence_c[z])
                        if not color_in_safe[c][z]
                        else backend.diff(fence_c[z], color_in_safe[c][z])
                    )
                    if fence_c[z]
                    else []
                    for z in range(num_layers)
                ]
                color_smoothed_extra[c] = propagate_field(non_color_in_safe, fence_c, c)

    # Step 5 (Phase 3): Apply cut masks while keeping top/bottom penetration layers untouched.
    layers_modified = [False] * num_layers
    for z in range(num_layers):
        if cancelled_fn():
            return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
        if not layer_has_paint[z] or not safe_inner[z]:
            continue

        if is_uniform_depth:
            cut_mask = list(raw_core[z])
            if smoothed_extra[z]:
                cut_mask.extend(smoothed_extra[z])

            total_base = list(color_polys[z].get(base_fid, []))
            if cut_mask:
                total_base.extend(cut_mask)
        else:
            total_base = list(actual_raw_base[z])
            if smoothed_extra[z]:
                total_base.extend(smoothed_extra[z])

        if not total_base:
            continue
        total_base = opening_polys(backend, backend.union(total_base), layer_min_core_r[z])
        if not total_base:
            continue
        global_cut_mask = backend.intersect(total_base, safe_inner[z]) if is_uniform_depth else []

        added_to_base: list[Any] = []
        for c in cuttable_fids:
            seg_c = color_polys[z].get(c)
            if not seg_c:
                continue
            safe_c_z = safe_inner[z] if is_uniform_depth else safe_inner_by_color[c][z]
            if not safe_c_z:
                continue
            per_color_extra = color_smoothed_extra.get(c, None)
            if per_color_extra and per_color_extra[z]:
                cand_base = backend.union(total_base + per_color_extra[z])
                cand_base = opening_polys(backend, cand_base, layer_min_core_r[z])
                cand_base = filter_overlapping_islands(backend, cand_base, total_base)
                active_mask = backend.intersect(cand_base, safe_c_z)
            else:
                active_mask = global_cut_mask if is_uniform_depth else backend.intersect(total_base, safe_c_z)
            if not active_mask:
                continue
            if tb[c][z]:
                active_mask = backend.diff(active_mask, tb[c][z])
                if not active_mask:
                    continue
            stolen = backend.intersect(seg_c, active_mask)
            if not stolen:
                continue
            added_to_base.extend(stolen)
            color_polys[z][c] = backend.diff(seg_c, active_mask)
            if side_color_polys[z].get(c):
                side_color_polys[z][c] = backend.diff(side_color_polys[z][c], active_mask)
            layers_modified[z] = True

        if added_to_base:
            cur_base = color_polys[z].get(base_fid, [])
            merged_base = backend.union(cur_base + added_to_base)
            rem_non_base: list[Any] = []
            for c in non_base_fids:
                if color_polys[z].get(c):
                    rem_non_base.extend(color_polys[z][c])
            rem_non_base_u = backend.union(rem_non_base) if len(rem_non_base) > 1 else rem_non_base
            color_polys[z][base_fid] = _weld_micro_seams(
                backend, merged_base, islands[z], rem_non_base_u, tol
            )

    # Step 6: Per-island & localized top/bottom penetration bevels (Source 1 inner-corner + Source 2 slab bevel).
    if smooth_transition and num_layers > 1 and (top_n > 0 or bot_n > 0):
        base_available: list[list[Any]] = [[] for _ in range(num_layers)]
        for z in range(num_layers):
            if not safe_inner[z]:
                continue
            non_base_all: list[Any] = []
            for c in non_base_fids:
                if color_polys[z].get(c):
                    non_base_all.extend(color_polys[z][c])
            base_available[z] = (
                backend.diff(safe_inner[z], backend.union(non_base_all))
                if non_base_all
                else list(safe_inner[z])
            )

        bevel_additions: list[dict[int, list[Any]]] = [{} for _ in range(num_layers)]
        for c in cuttable_fids:
            tb_c = tb[c]
            if not any(tb_c):
                continue

            painted_islands: list[list[Any]] = []
            for z in range(num_layers):
                p_isl: list[Any] = []
                side_cz = side_color_polys[z].get(c)
                full_cz = color_polys[z].get(c)
                if full_cz:
                    for isl in islands[z]:
                        if side_cz and backend.intersect([isl], side_cz):
                            p_isl.append(isl)
                        else:
                            inner_i = backend.offset([isl], -rim_eps)
                            rim_i = backend.diff([isl], inner_i) if inner_i else [isl]
                            if backend.intersect(full_cz, rim_i):
                                p_isl.append(isl)
                painted_islands.append(p_isl)

            for z0 in range(num_layers):
                if cancelled_fn():
                    return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
                if not tb_c[z0] or not islands[z0]:
                    continue

                side_z0_all = color_polys[z0].get(c, [])
                for island_z0 in islands[z0]:
                    if cancelled_fn():
                        return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
                    tb_island = backend.intersect(tb_c[z0], [island_z0])
                    if not tb_island:
                        continue

                    side_z0_isl = backend.intersect(side_z0_all, [island_z0]) if side_z0_all else []
                    if side_z0_isl:
                        side_near_tb = backend.intersect(
                            side_z0_isl, backend.offset(tb_island, 2 * inset_bridge)
                        )
                        bridge_src = (
                            backend.union(tb_island + side_near_tb) if side_near_tb else list(tb_island)
                        )
                    else:
                        bridge_src = list(tb_island)

                    closed_z0_isl = backend.intersect(
                        closing_polys(backend, bridge_src, inset_bridge), [island_z0]
                    )
                    if side_z0_isl:
                        closed_z0_isl = (
                            backend.union(closed_z0_isl + side_z0_isl)
                            if closed_z0_isl
                            else list(side_z0_isl)
                        )
                    if not closed_z0_isl:
                        continue

                    raw_inner_z0 = backend.diff([island_z0], closed_z0_isl)
                    inner_core_z0 = opening_polys(backend, raw_inner_z0, tol) if raw_inner_z0 else []

                    for direction in (-1, +1):
                        if cancelled_fn():
                            return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
                        z_next = z0 + direction
                        if z_next < 0 or z_next >= num_layers:
                            continue
                        if not painted_islands[z_next] or not base_available[z_next]:
                            continue

                        raw_cap_z = z0 + direction * K_MAX_PAINT_SMOOTH_LAYERS
                        has_cap_span = 0 <= raw_cap_z < num_layers
                        z0_mm = float(layers[z0].slice_z_mm)
                        max_z_span = abs(float(layers[raw_cap_z].slice_z_mm) - z0_mm) if has_cap_span else 0.0

                        # Source 1: Same-color inner-corner continuity across a painted geometry step.
                        z_prev = z0 - direction
                        prev_c_polys = (
                            (side_color_polys[z_prev].get(c) or color_polys[z_prev].get(c))
                            if 0 <= z_prev < num_layers and painted_islands[z_prev]
                            else None
                        )
                        if (
                            prev_c_polys
                            and side_z0_isl
                            and painted_islands[z0]
                            and base_available[z0]
                            and (not tb_c[z_prev] or bool(backend.diff(tb_island, tb_c[z_prev])))
                        ):
                            side_prev = prev_c_polys
                            touch = backend.intersect(side_prev, backend.offset(tb_island, touch_eps))
                            if touch:
                                adj_wall = filter_overlapping_islands(backend, side_prev, touch)
                                adj_reach = 2 * max_inscribed_radius(backend, adj_wall, 0, tol) + touch_eps
                                adj_local = backend.intersect(adj_wall, backend.offset(tb_island, adj_reach))
                                if adj_local:
                                    corner_z0 = backend.intersect(
                                        closing_polys(backend, backend.union(closed_z0_isl + adj_local), seam_eps),
                                        [island_z0],
                                    )
                                    jump_c = (
                                        opening_polys(
                                            backend,
                                            backend.intersect(
                                                corner_z0, backend.intersect(base_available[z0], [island_z0])
                                            ),
                                            jump_noise_r,
                                        )
                                        if corner_z0
                                        else []
                                    )
                                    raw_inner_c = backend.diff([island_z0], corner_z0) if jump_c else []
                                    inner_core_c = opening_polys(backend, raw_inner_c, tol) if raw_inner_c else []
                                    r_jump_c = max_inscribed_radius(backend, jump_c, 0, tol) if inner_core_c else 0
                                    if r_jump_c > tol:
                                        width_sc = 2 * r_jump_c
                                        width_mm_c = float(width_sc) / mm_to_scaled
                                        dz_c = max(0.05, float(layers[z0].height_mm))
                                        dome_l = max(
                                            K_PAINT_SIDE_SMOOTH_MIN_LAYERS,
                                            min(
                                                K_MAX_PAINT_SMOOTH_LAYERS,
                                                int(round(K_PAINT_SIDE_SMOOTH_ASPECT * width_mm_c / dz_c)),
                                            ),
                                        )
                                        dome_h_c = float(dome_l) * dz_c
                                        if has_cap_span and max_z_span < dome_h_c:
                                            dome_h_c = max_z_span
                                        if dome_h_c > 1e-6:
                                            z = z0
                                            steps_taken = 0
                                            while 0 <= z < num_layers and steps_taken < K_MAX_PAINT_SMOOTH_LAYERS:
                                                if cancelled_fn():
                                                    return PaintDepthResult(
                                                        cancelled=True, total_layers=num_layers, message="cancelled"
                                                    )
                                                h_mm = abs(float(layers[z].slice_z_mm) - z0_mm)
                                                if h_mm >= dome_h_c:
                                                    break
                                                if not painted_islands[z] or not base_available[z]:
                                                    break
                                                p_isl_z = painted_islands[z]
                                                t = h_mm / dome_h_c
                                                erosion = int(round(width_sc * 0.5 * (1.0 - math.cos(math.pi * t))))
                                                exp_core = (
                                                    backend.offset(inner_core_c, erosion)
                                                    if erosion > 0
                                                    else inner_core_c
                                                )
                                                bevel = backend.intersect(
                                                    corner_z0, backend.intersect(base_available[z], p_isl_z)
                                                )
                                                if exp_core and bevel:
                                                    bevel = backend.diff(bevel, exp_core)
                                                if not bevel:
                                                    break
                                                if tb_c[z]:
                                                    bevel = backend.diff(bevel, tb_c[z])
                                                if bevel:
                                                    bevel_additions[z].setdefault(c, []).extend(bevel)
                                                z += direction
                                                steps_taken += 1

                        # Source 2: Penetration-slab bottom/top bevel (strictly per island).
                        if not inner_core_z0:
                            continue
                        p_isl_next = painted_islands[z_next]
                        if not p_isl_next:
                            continue
                        jump = backend.intersect(
                            closed_z0_isl, backend.intersect(base_available[z_next], p_isl_next)
                        )
                        if tb_c[z_next] and jump:
                            jump = backend.diff(jump, tb_c[z_next])
                        if not jump:
                            continue
                        jump = opening_polys(backend, jump, jump_noise_r)
                        if not jump:
                            continue
                        r_jump = max_inscribed_radius(backend, jump, 0, tol)
                        if r_jump <= tol:
                            continue
                        width_sc = 2 * r_jump
                        width_mm = float(width_sc) / mm_to_scaled
                        dz_ref = max(0.05, float(layers[z_next].height_mm))
                        dome_l = max(
                            K_PAINT_SIDE_SMOOTH_MIN_LAYERS,
                            min(
                                K_MAX_PAINT_SMOOTH_LAYERS,
                                int(round(K_PAINT_SIDE_SMOOTH_ASPECT * width_mm / dz_ref)),
                            ),
                        )
                        dome_h = float(dome_l) * dz_ref
                        if has_cap_span and max_z_span < dome_h:
                            dome_h = max_z_span
                        if dome_h <= 1e-6:
                            continue

                        z = z_next
                        steps_taken = 0
                        while 0 <= z < num_layers and steps_taken < K_MAX_PAINT_SMOOTH_LAYERS:
                            if cancelled_fn():
                                return PaintDepthResult(
                                    cancelled=True, total_layers=num_layers, message="cancelled"
                                )
                            h_mm = abs(float(layers[z].slice_z_mm) - z0_mm)
                            if h_mm >= dome_h:
                                break
                            if not painted_islands[z] or not base_available[z]:
                                break
                            p_isl_z = painted_islands[z]
                            t = h_mm / dome_h
                            erosion = int(round(width_sc * 0.5 * (1.0 - math.cos(math.pi * t))))
                            exp_core = backend.offset(inner_core_z0, erosion) if erosion > 0 else inner_core_z0
                            bevel = backend.intersect(closed_z0_isl, backend.intersect(base_available[z], p_isl_z))
                            if exp_core and bevel:
                                bevel = backend.diff(bevel, exp_core)
                            if tb_c[z] and bevel:
                                bevel = backend.diff(bevel, tb_c[z])
                            if not bevel:
                                break
                            bevel_additions[z].setdefault(c, []).extend(bevel)
                            z += direction
                            steps_taken += 1

        for z in range(num_layers):
            if not bevel_additions[z]:
                continue
            claimed: list[Any] = []
            for c in non_base_fids:
                adds = bevel_additions[z].get(c)
                if not adds:
                    continue
                add_u = backend.union(adds)
                if claimed:
                    add_u = backend.diff(add_u, claimed)
                if not add_u:
                    continue
                claimed.extend(add_u)
                color_polys[z][c] = backend.union(color_polys[z].get(c, []) + add_u)
                layers_modified[z] = True
            if claimed and color_polys[z].get(base_fid):
                color_polys[z][base_fid] = backend.diff(color_polys[z][base_fid], backend.union(claimed))

    touched = sum(1 for flag in layers_modified if flag)
    ov_str = ""
    if not is_uniform_depth or any(
        color_depth_pct[c] != depth_percent or color_min_walls[c] != min_walls for c in non_base_fids
    ):
        parts = ", ".join(f"#{c}={color_depth_pct[c]:g}%/{color_min_walls[c]}w" for c in non_base_fids)
        ov_str = f", per_filament=[{parts}]"
    msg = (
        f"Paint Depth applied to '{obj.name}': {touched}/{num_layers} layers "
        f"(depth={depth_percent:g}%, min_walls={min_walls}, smooth={smooth_transition}, base={base_fid}{ov_str})"
    )
    return PaintDepthResult(
        applied=touched > 0,
        touched_layers=touched,
        total_layers=num_layers,
        base_fid=base_fid,
        message=msg,
        layers_modified=layers_modified,
        color_polys=color_polys,
    )
