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
    GeometryBackend,
    SlicerObjectInput,
    closing_polys,
    compute_layer_wall_metrics,
    compute_local_adaptive_core_for_island,
    filter_overlapping_islands,
    max_inscribed_radius,
    opening_polys,
)
from .config import normalize_min_walls

K_MAX_PAINT_SMOOTH_LAYERS = 32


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
    if depth_percent >= 100.0:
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
        base_fid = obj.default_fid if obj.default_fid in obj.all_fids else min(obj.all_fids)

    non_base_fids = sorted(f for f in obj.active_fids if f != base_fid)
    if not non_base_fids:
        return PaintDepthResult(total_layers=num_layers, base_fid=base_fid)

    mm_to_scaled = float(obj.mm_to_scaled)
    tol = max(1, int(round(0.02 * mm_to_scaled)))
    rim_eps = max(1, int(round(0.20 * mm_to_scaled)))
    jump_noise_r = max(1, int(round(0.22 * mm_to_scaled)))
    touch_eps = max(1, int(round(0.25 * mm_to_scaled)))
    seam_eps = max(1, int(round(0.15 * mm_to_scaled)))
    inset_bridge = max(1, int(round(1.80 * mm_to_scaled)))

    depth_ratio = max(0.0, min(1.0, depth_percent * 0.01))
    min_walls = normalize_min_walls(int(cfg["min_walls"]))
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
                top_exp = (
                    islands[z]
                    if z == num_layers - 1
                    else opening_polys(backend, backend.diff(islands[z], islands[z + 1]), tb_open_r)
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
                bot_exp = (
                    islands[z]
                    if z == 0
                    else opening_polys(backend, backend.diff(islands[z], islands[z - 1]), tb_open_r)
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
    layer_min_core_r: list[int] = [0] * num_layers
    safe_inner: list[list[Any]] = [[] for _ in range(num_layers)]
    raw_core: list[list[Any]] = [[] for _ in range(num_layers)]
    raw_body_in_safe: list[list[Any]] = [[] for _ in range(num_layers)]
    layer_max_depth: list[int] = [0] * num_layers
    layer_has_paint: list[bool] = [False] * num_layers

    for z in range(num_layers):
        if cancelled_fn():
            return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
        d_min, min_core_r = compute_layer_wall_metrics(
            layers[z], min_walls, mm_to_scaled, obj.default_line_width_mm
        )
        layer_min_core_r[z] = min_core_r

        has_non_base = any(bool(color_polys[z].get(c)) for c in non_base_fids)
        layer_has_paint[z] = has_non_base

        for idx, isl in enumerate(islands[z]):
            isl_safe = backend.offset([isl], -d_min) if d_min > 0 else [isl]
            if not isl_safe:
                continue
            safe_inner[z].extend(isl_safe)

            has_surface_body = (not any_layer_exposes_base) or (
                idx < len(island_has_body[z]) and island_has_body[z][idx]
            )
            if not has_non_base or not has_surface_body:
                continue

            isl_core, r_max = compute_local_adaptive_core_for_island(
                backend, isl, isl_safe, depth_ratio, d_min, tol
            )
            d_target = max(int(round(r_max * depth_ratio)), d_min)
            if d_target > layer_max_depth[z]:
                layer_max_depth[z] = d_target
            if isl_core:
                raw_core[z].extend(isl_core)

        if len(safe_inner[z]) > 1:
            safe_inner[z] = backend.union(safe_inner[z])
        if len(raw_core[z]) > 1:
            raw_core[z] = backend.union(raw_core[z])

        if smooth_transition and safe_inner[z]:
            if not has_non_base:
                raw_body_in_safe[z] = list(safe_inner[z])
            else:
                body_z = list(color_polys[z].get(base_fid, []))
                if raw_core[z]:
                    body_z.extend(raw_core[z])
                if body_z:
                    raw_body_in_safe[z] = backend.intersect(backend.union(body_z), safe_inner[z])

    # Helper: same-color step shield.
    def same_color_step_shield(z0: int, z_next: int, single_color: int) -> list[Any]:
        if not layer_has_paint[z_next] or not safe_inner[z_next]:
            return []
        reach = layer_max_depth[z_next] + touch_eps
        c_list = [single_color] if single_color >= 1 else non_base_fids
        shield: list[Any] = []
        for c in c_list:
            seg_next = color_polys[z_next].get(c)
            if not seg_next:
                continue
            tb_z0 = tb[c][z0]
            if not tb_z0:
                continue
            tb_z0_touch = backend.offset(tb_z0, touch_eps)
            if not backend.intersect(seg_next, tb_z0_touch):
                continue
            side_c_next = backend.diff(seg_next, raw_core[z_next]) if raw_core[z_next] else seg_next
            side_c_next = backend.intersect(side_c_next, safe_inner[z_next])
            if not side_c_next:
                continue
            local_shield = backend.intersect(side_c_next, backend.offset(tb_z0, reach))
            if local_shield:
                shield.extend(local_shield)
        return backend.union(shield) if len(shield) > 1 else shield

    # Step 4 (Phase 2A & 2B): Bidirectional dual-curve Z-smoothing (32-layer cap).
    def propagate_field(field_in_safe: list[list[Any]], single_color: int = -1) -> list[list[Any]]:
        out_extra: list[list[Any]] = [[] for _ in range(num_layers)]
        for direction in (+1, -1):
            for z0 in range(num_layers):
                if cancelled_fn():
                    return out_extra
                z_next = z0 + direction
                if z_next < 0 or z_next >= num_layers:
                    continue
                if not field_in_safe[z0] or not safe_inner[z_next]:
                    continue

                dz_ref = max(0.05, float(layers[z_next].height_mm))
                z0_mm = float(layers[z0].slice_z_mm)

                clipped_sources = backend.intersect(field_in_safe[z0], safe_inner[z_next])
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
                    aspect = 0.40 if is_full_termination else 0.60
                    min_l = 3 if is_full_termination else 4
                    dome_layers = max(min_l, min(K_MAX_PAINT_SMOOTH_LAYERS, int(round(aspect * width_mm / dz_ref))))
                    dome_h = float(dome_layers) * dz_ref

                    z = z_next
                    while 0 <= z < num_layers:
                        if cancelled_fn():
                            return out_extra
                        h_mm = abs(float(layers[z].slice_z_mm) - z0_mm)
                        if h_mm >= dome_h or not safe_inner[z]:
                            break
                        t = h_mm / dome_h
                        if is_full_termination:
                            erosion = int(round(width_scaled * (1.0 - math.sqrt(max(0.0, 1.0 - t * t)))))
                        else:
                            erosion = int(round(width_scaled * 0.5 * (1.0 - math.cos(math.pi * t))))
                        eroded = backend.offset([src_island], -erosion) if erosion > 0 else [src_island]
                        if not eroded:
                            break
                        prop = backend.intersect(eroded, safe_inner[z])
                        if not prop:
                            break
                        if field_in_safe[z] and not backend.diff(prop, field_in_safe[z]):
                            break
                        out_extra[z].extend(prop)
                        z += direction
        return out_extra

    smoothed_extra: list[list[Any]] = [[] for _ in range(num_layers)]
    color_smoothed_extra: dict[int, list[list[Any]]] = {}

    if smooth_transition and num_layers > 1:
        smoothed_extra = propagate_field(raw_body_in_safe, -1)

        # Phase 2B: Per-color independent smoothing when >= 2 non-base colors exist inside safe_inner.
        color_in_safe: dict[int, list[list[Any]]] = {c: [[] for _ in range(num_layers)] for c in non_base_fids}
        active_multi_colors: list[int] = []
        for c in non_base_fids:
            any_c = False
            for z in range(num_layers):
                if not layer_has_paint[z] or not safe_inner[z]:
                    continue
                seg_c = color_polys[z].get(c)
                if not seg_c:
                    continue
                non_base = backend.diff(seg_c, raw_core[z]) if raw_core[z] else seg_c
                if not non_base:
                    continue
                in_safe = backend.intersect(non_base, safe_inner[z])
                if in_safe:
                    color_in_safe[c][z] = in_safe
                    any_c = True
            if any_c:
                active_multi_colors.append(c)

        if len(active_multi_colors) >= 2:
            for c in active_multi_colors:
                non_color_in_safe = [
                    (
                        list(safe_inner[z])
                        if not color_in_safe[c][z]
                        else backend.diff(safe_inner[z], color_in_safe[c][z])
                    )
                    if safe_inner[z]
                    else []
                    for z in range(num_layers)
                ]
                color_smoothed_extra[c] = propagate_field(non_color_in_safe, c)

    # Step 5 (Phase 3): Apply cut masks while keeping top/bottom penetration layers untouched.
    layers_modified = [False] * num_layers
    for z in range(num_layers):
        if cancelled_fn():
            return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
        if not layer_has_paint[z] or not safe_inner[z]:
            continue

        cut_mask = list(raw_core[z])
        if smoothed_extra[z]:
            cut_mask.extend(smoothed_extra[z])

        total_base = list(color_polys[z].get(base_fid, []))
        if cut_mask:
            total_base.extend(cut_mask)
        if not total_base:
            continue
        total_base = opening_polys(backend, backend.union(total_base), layer_min_core_r[z])
        if not total_base:
            continue
        global_cut_mask = backend.intersect(total_base, safe_inner[z])

        added_to_base: list[Any] = []
        for c in non_base_fids:
            seg_c = color_polys[z].get(c)
            if not seg_c:
                continue
            per_color_extra = color_smoothed_extra.get(c, None)
            if per_color_extra and per_color_extra[z]:
                cand_base = backend.union(total_base + per_color_extra[z])
                cand_base = opening_polys(backend, cand_base, layer_min_core_r[z])
                cand_base = filter_overlapping_islands(backend, cand_base, total_base)
                active_mask = backend.intersect(cand_base, safe_inner[z])
            else:
                active_mask = global_cut_mask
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
            layers_modified[z] = True

        if added_to_base:
            cur_base = color_polys[z].get(base_fid, [])
            color_polys[z][base_fid] = backend.union(cur_base + added_to_base)

    # Step 6: Smooth top/bottom penetration bevels (Source 1 inner-corner + Source 2 slab bevel).
    if smooth_transition and num_layers > 1 and (top_n > 0 or bot_n > 0):
        base_available: list[list[Any]] = [[] for _ in range(num_layers)]
        for z in range(num_layers):
            if not safe_inner[z]:
                continue
            non_base_side: list[Any] = []
            for c in non_base_fids:
                if color_polys[z].get(c):
                    non_base_side.extend(color_polys[z][c])
            base_available[z] = (
                backend.diff(safe_inner[z], backend.union(non_base_side))
                if non_base_side
                else list(safe_inner[z])
            )

        bevel_additions: list[dict[int, list[Any]]] = [{} for _ in range(num_layers)]
        for c in non_base_fids:
            tb_c = tb[c]
            if not any(tb_c):
                continue
            for direction in (-1, +1):
                for z0 in range(num_layers):
                    if cancelled_fn():
                        return PaintDepthResult(cancelled=True, total_layers=num_layers, message="cancelled")
                    if not tb_c[z0] or not islands[z0]:
                        continue
                    z_next = z0 + direction
                    if z_next < 0 or z_next >= num_layers:
                        continue
                    if not color_polys[z_next].get(c) or not base_available[z_next]:
                        continue

                    combined_z0 = list(tb_c[z0])
                    if color_polys[z0].get(c):
                        combined_z0.extend(color_polys[z0][c])
                    closed_z0 = backend.intersect(
                        closing_polys(backend, backend.union(combined_z0), inset_bridge), islands[z0]
                    )
                    if not closed_z0:
                        continue

                    # Source 1: Same-color inner-corner continuity across a painted geometry step.
                    z_prev = z0 - direction
                    if (
                        0 <= z_prev < num_layers
                        and color_polys[z_prev].get(c)
                        and color_polys[z0].get(c)
                        and base_available[z0]
                        and (not tb_c[z_prev] or bool(backend.diff(tb_c[z0], tb_c[z_prev])))
                    ):
                        touch = backend.intersect(color_polys[z_prev][c], backend.offset(tb_c[z0], touch_eps))
                        if touch:
                            adj_wall = filter_overlapping_islands(backend, color_polys[z_prev][c], touch)
                            adj_reach = 2 * max_inscribed_radius(backend, adj_wall, 0, tol) + touch_eps
                            adj_local = backend.intersect(adj_wall, backend.offset(tb_c[z0], adj_reach))
                            if adj_local:
                                corner_z0 = backend.intersect(
                                    closing_polys(backend, backend.union(closed_z0 + adj_local), seam_eps),
                                    islands[z0],
                                )
                                painted_isl_z0 = filter_overlapping_islands(backend, islands[z0], color_polys[z0][c])
                                jump_c = (
                                    opening_polys(
                                        backend,
                                        backend.intersect(
                                            corner_z0, backend.intersect(base_available[z0], painted_isl_z0)
                                        ),
                                        jump_noise_r,
                                    )
                                    if (corner_z0 and painted_isl_z0)
                                    else []
                                )
                                inner_core_c = backend.diff(islands[z0], corner_z0) if jump_c else []
                                r_jump_c = max_inscribed_radius(backend, jump_c, 0, tol) if inner_core_c else 0
                                if r_jump_c > tol:
                                    width_sc = 2 * r_jump_c
                                    width_mm_c = float(width_sc) / mm_to_scaled
                                    dz_c = max(0.05, float(layers[z0].height_mm))
                                    dome_l = max(
                                        4, min(K_MAX_PAINT_SMOOTH_LAYERS, int(round(0.60 * width_mm_c / dz_c)))
                                    )
                                    dome_h_c = float(dome_l) * dz_c
                                    z0_mm_c = float(layers[z0].slice_z_mm)
                                    z = z0
                                    while 0 <= z < num_layers:
                                        h_mm = abs(float(layers[z].slice_z_mm) - z0_mm_c)
                                        if h_mm >= dome_h_c:
                                            break
                                        if not color_polys[z].get(c) or not base_available[z]:
                                            break
                                        p_isl_z = filter_overlapping_islands(backend, islands[z], color_polys[z][c])
                                        if not p_isl_z:
                                            break
                                        t = h_mm / dome_h_c
                                        erosion = int(round(width_sc * 0.5 * (1.0 - math.cos(math.pi * t))))
                                        exp_core = (
                                            backend.offset(inner_core_c, erosion) if erosion > 0 else inner_core_c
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

                    # Source 2: Penetration-slab bottom/top bevel.
                    p_isl_next = filter_overlapping_islands(backend, islands[z_next], color_polys[z_next][c])
                    if not p_isl_next:
                        continue
                    jump = backend.intersect(closed_z0, backend.intersect(base_available[z_next], p_isl_next))
                    if tb_c[z_next] and jump:
                        jump = backend.diff(jump, tb_c[z_next])
                    if not jump:
                        continue
                    jump = opening_polys(backend, jump, jump_noise_r)
                    if not jump:
                        continue
                    inner_core_z0 = backend.diff(islands[z0], closed_z0)
                    if not inner_core_z0:
                        continue
                    r_jump = max_inscribed_radius(backend, jump, 0, tol)
                    if r_jump <= tol:
                        continue
                    width_sc = 2 * r_jump
                    width_mm = float(width_sc) / mm_to_scaled
                    dz_ref = max(0.05, float(layers[z_next].height_mm))
                    dome_l = max(4, min(K_MAX_PAINT_SMOOTH_LAYERS, int(round(0.60 * width_mm / dz_ref))))
                    dome_h = float(dome_l) * dz_ref
                    z0_mm = float(layers[z0].slice_z_mm)

                    z = z_next
                    while 0 <= z < num_layers:
                        h_mm = abs(float(layers[z].slice_z_mm) - z0_mm)
                        if h_mm >= dome_h:
                            break
                        if not color_polys[z].get(c) or not base_available[z]:
                            break
                        p_isl_z = filter_overlapping_islands(backend, islands[z], color_polys[z][c])
                        if not p_isl_z:
                            break
                        t = h_mm / dome_h
                        erosion = int(round(width_sc * 0.5 * (1.0 - math.cos(math.pi * t))))
                        exp_core = backend.offset(inner_core_z0, erosion) if erosion > 0 else inner_core_z0
                        bevel = backend.intersect(closed_z0, backend.intersect(base_available[z], p_isl_z))
                        if exp_core and bevel:
                            bevel = backend.diff(bevel, exp_core)
                        if tb_c[z] and bevel:
                            bevel = backend.diff(bevel, tb_c[z])
                        if not bevel:
                            break
                        bevel_additions[z].setdefault(c, []).extend(bevel)
                        z += direction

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
    msg = (
        f"Paint Depth applied to '{obj.name}': {touched}/{num_layers} layers "
        f"(depth={depth_percent:g}%, min_walls={min_walls}, smooth={smooth_transition}, base={base_fid})"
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
