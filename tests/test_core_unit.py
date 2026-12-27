"""Pure-Python unit tests for `core/paint_depth_core/` and `tools/build_dist.py`.

Runs with zero external dependencies and without any slicer installed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "core"))
sys.path.insert(0, str(ROOT / "tools"))

import build_dist  # noqa: E402
from paint_depth_core import (  # noqa: E402
    DEFAULTS,
    K_MAX_PAINT_SMOOTH_LAYERS,
    K_PAINT_FULL_TERM_ASPECT,
    K_PAINT_FULL_TERM_MIN_LAYERS,
    K_PAINT_INSET_BRIDGE_MM,
    K_PAINT_JUMP_NOISE_MM,
    K_PAINT_MAX_WALL_LINES,
    K_PAINT_MIN_WALL_LINES,
    K_PAINT_RIM_EPS_MM,
    K_PAINT_SEAM_EPS_MM,
    K_PAINT_SEARCH_TOL_MM,
    K_PAINT_SIDE_SMOOTH_ASPECT,
    K_PAINT_SIDE_SMOOTH_MIN_LAYERS,
    K_PAINT_TOUCH_EPS_MM,
    K_PAINT_WALL_MARGIN_MM,
    LayerInput,
    SlicerObjectInput,
    compute_layer_wall_metrics,
    get_effective_filament_depth,
    get_effective_filament_min_walls,
    get_effective_filament_params,
    has_any_active_paint_depth,
    normalize_min_walls,
    parse_bool,
    parse_config,
    parse_first_float,
    render_config_ui,
    resolve_line_width_mm,
    resolve_object_config,
    run_paint_depth,
)
from paint_depth_core.backend import WallLineSpec  # noqa: E402


class RectGeometryBackend:
    """Exact pure-Python GeometryBackend over unions of axis-aligned rectangles.

    Each polygon is represented as a tuple `(x0, y0, x1, y1)` in scaled integer units
    with `x0 < x1` and `y0 < y1`. Sufficient to exercise the full V6 pipeline on
    rectangular cross-sections without requiring Clipper or any C++ host.
    """

    def bbox(self, poly):
        if poly is None or poly[0] >= poly[2] or poly[1] >= poly[3]:
            return None
        return poly

    def _rect_intersect(self, a, b):
        x0 = max(a[0], b[0])
        y0 = max(a[1], b[1])
        x1 = min(a[2], b[2])
        y1 = min(a[3], b[3])
        return (x0, y0, x1, y1) if (x0 < x1 and y0 < y1) else None

    def _rect_diff(self, a, b):
        inter = self._rect_intersect(a, b)
        if inter is None:
            return [a]
        ix0, iy0, ix1, iy1 = inter
        ax0, ay0, ax1, ay1 = a
        pieces = []
        if ay0 < iy0:
            pieces.append((ax0, ay0, ax1, iy0))
        if iy1 < ay1:
            pieces.append((ax0, iy1, ax1, ay1))
        if ax0 < ix0:
            pieces.append((ax0, iy0, ix0, iy1))
        if ix1 < ax1:
            pieces.append((ix1, iy0, ax1, iy1))
        return pieces

    def _merge_rects(self, rects):
        """Canonicalize disjoint rectangles and merge adjacent identical-span strips."""
        # First make pairwise disjoint via sequential diff.
        disjoint = []
        for r in rects:
            if r is None or r[0] >= r[2] or r[1] >= r[3]:
                continue
            rem = [r]
            for d in disjoint:
                nxt = []
                for p in rem:
                    nxt.extend(self._rect_diff(p, d))
                rem = nxt
                if not rem:
                    break
            disjoint.extend(rem)

        # Iteratively coalesce touching rectangles sharing an exact edge.
        changed = True
        while changed and len(disjoint) > 1:
            changed = False
            i = 0
            while i < len(disjoint) and not changed:
                j = i + 1
                while j < len(disjoint):
                    a, b = disjoint[i], disjoint[j]
                    merged = None
                    if a[0] == b[0] and a[2] == b[2] and (a[3] == b[1] or b[3] == a[1]):
                        merged = (a[0], min(a[1], b[1]), a[2], max(a[3], b[3]))
                    elif a[1] == b[1] and a[3] == b[3] and (a[2] == b[0] or b[2] == a[0]):
                        merged = (min(a[0], b[0]), a[1], max(a[2], b[2]), a[3])
                    if merged is not None:
                        disjoint[i] = merged
                        disjoint.pop(j)
                        changed = True
                        break
                    j += 1
                i += 1
        return disjoint

    def union(self, polys):
        return self._merge_rects(polys)

    def offset(self, polys, delta: int):
        if not polys:
            return []
        if delta == 0:
            return list(polys)
        out = []
        for x0, y0, x1, y1 in polys:
            nx0, ny0, nx1, ny1 = x0 - delta, y0 - delta, x1 + delta, y1 + delta
            if nx0 < nx1 and ny0 < ny1:
                out.append((nx0, ny0, nx1, ny1))
        return self._merge_rects(out) if (delta > 0 and len(out) > 1) else out

    def diff(self, subject, clip):
        if not subject or not clip:
            return list(subject)
        cur = list(subject)
        for c in clip:
            nxt = []
            for s in cur:
                nxt.extend(self._rect_diff(s, c))
            cur = nxt
            if not cur:
                break
        return self._merge_rects(cur)

    def intersect(self, a, b):
        if not a or not b:
            return []
        out = []
        for pa in a:
            for pb in b:
                inter = self._rect_intersect(pa, pb)
                if inter is not None:
                    out.append(inter)
        return self._merge_rects(out)


def _rect_area_mm2(rects, scale: float) -> float:
    return sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects) / (scale * scale)


class TestPaintDepthCore(unittest.TestCase):
    def test_defaults_and_config_normalization(self):
        cfg = parse_config("")
        self.assertEqual(cfg["depth_percent"], 15.0)
        self.assertEqual(cfg["min_walls"], 2)
        self.assertTrue(cfg["smooth_transition"])
        self.assertEqual(cfg["base_filament"], 0)
        self.assertEqual(K_MAX_PAINT_SMOOTH_LAYERS, 32)

        cfg2 = parse_config(
            json.dumps(
                {
                    "depth_percent": -5,
                    "min_walls": 3,
                    "smooth_transition": "false",
                    "base_filament": 99,
                }
            )
        )
        self.assertEqual(cfg2["depth_percent"], 0.0)
        self.assertEqual(cfg2["min_walls"], 4)
        self.assertFalse(cfg2["smooth_transition"])
        self.assertEqual(cfg2["base_filament"], 99)
        self.assertEqual(normalize_min_walls(1), 2)
        self.assertEqual(normalize_min_walls(5), 6)
        self.assertEqual(normalize_min_walls(99), 100)
        self.assertEqual(normalize_min_walls(100), 100)
        self.assertEqual(normalize_min_walls(150), 100)

        # Verify unified V6 constants are exported cleanly.
        self.assertEqual(K_PAINT_MIN_WALL_LINES, 2)
        self.assertEqual(K_PAINT_MAX_WALL_LINES, 100)
        self.assertAlmostEqual(K_PAINT_WALL_MARGIN_MM, 0.02)
        self.assertAlmostEqual(K_PAINT_SEARCH_TOL_MM, 0.02)
        self.assertAlmostEqual(K_PAINT_RIM_EPS_MM, 0.20)
        self.assertAlmostEqual(K_PAINT_JUMP_NOISE_MM, 0.22)
        self.assertAlmostEqual(K_PAINT_TOUCH_EPS_MM, 0.25)
        self.assertAlmostEqual(K_PAINT_SEAM_EPS_MM, 0.15)
        self.assertAlmostEqual(K_PAINT_INSET_BRIDGE_MM, 1.80)
        self.assertAlmostEqual(K_PAINT_FULL_TERM_ASPECT, 0.40)
        self.assertEqual(K_PAINT_FULL_TERM_MIN_LAYERS, 3)
        self.assertAlmostEqual(K_PAINT_SIDE_SMOOTH_ASPECT, 0.60)
        self.assertEqual(K_PAINT_SIDE_SMOOTH_MIN_LAYERS, 4)

        # Default penetration layers match OrcaSlicer defaults (top=4, bottom=3).
        obj_def = SlicerObjectInput("d", 1e6, [], {1}, {1}, 1)
        self.assertEqual(obj_def.top_penetration_layers, 4)
        self.assertEqual(obj_def.bottom_penetration_layers, 3)

    def test_nan_inf_config_sanitization_and_base_filament_uncapped(self):
        for bad in ("nan", "NaN", "inf", "-inf", "Infinity", float("nan"), float("inf"), float("-inf")):
            cfg = parse_config(
                {
                    "depth_percent": bad,
                    "min_walls": bad,
                    "base_filament": bad,
                    "smooth_transition": bad if isinstance(bad, float) else "invalid",
                }
            )
            self.assertEqual(cfg["depth_percent"], DEFAULTS["depth_percent"])
            self.assertEqual(cfg["min_walls"], DEFAULTS["min_walls"])
            self.assertEqual(cfg["base_filament"], DEFAULTS["base_filament"])
            self.assertTrue(cfg["smooth_transition"])

        cfg_big_base = parse_config({"base_filament": 128, "min_walls": 101})
        self.assertEqual(cfg_big_base["base_filament"], 128)
        self.assertEqual(cfg_big_base["min_walls"], 100)

        self.assertTrue(parse_bool("on"))
        self.assertTrue(parse_bool(2))
        self.assertFalse(parse_bool(0))
        self.assertFalse(parse_bool(float("nan"), False))
        self.assertEqual(parse_first_float("nan", 0.4), 0.4)
        self.assertEqual(parse_first_float("inf", 0.4), 0.4)
        self.assertEqual(resolve_line_width_mm("nan", 0.4, 0.42), 0.42)
        self.assertEqual(resolve_line_width_mm("inf%", 0.4, 0.42), 0.42)

        # Legacy text overrides must also ignore NaN / Inf and allow base_filament > 64.
        base = parse_config(
            {
                "depth_percent": 15,
                "min_walls": 2,
                "object_overrides": "Obj: depth=nan, walls=inf, base=120",
            }
        )
        res = resolve_object_config(base, "Obj")
        self.assertEqual(res["depth_percent"], 15.0)
        self.assertEqual(res["min_walls"], 2)
        self.assertEqual(res["base_filament"], 120)

    def test_per_object_overrides_map_special_chars_and_case_sensitivity(self):
        base = parse_config(
            {
                "depth_percent": 15,
                "min_walls": 2,
                "smooth_transition": True,
                "base_filament": 0,
                "object_overrides": "Part_*: depth=50\n",
                "object_overrides_map": {
                    "Part: A": {"depth_percent": 0, "min_walls": 3, "smooth_transition": False, "base_filament": 70},
                    "#1_Cube": {"depth_percent": 5, "min_walls": 105},
                    "Sample*": {"depth_percent": 20},
                    "Cube": {"depth_percent": 10},
                    "cube": {"depth_percent": 30},
                    "Line1\nLine2": {"depth_percent": 40},
                    "Part_Override": {"depth_percent": 12},
                },
            }
        )
        r_colon = resolve_object_config(base, "Part: A")
        self.assertEqual(r_colon["depth_percent"], 0.0)
        self.assertEqual(r_colon["min_walls"], 4)
        self.assertFalse(r_colon["smooth_transition"])
        self.assertEqual(r_colon["base_filament"], 70)

        r_hash = resolve_object_config(base, "#1_Cube")
        self.assertEqual(r_hash["depth_percent"], 5.0)
        self.assertEqual(r_hash["min_walls"], 100)

        r_star = resolve_object_config(base, "Sample*")
        self.assertEqual(r_star["depth_percent"], 20.0)
        self.assertEqual(resolve_object_config(base, "Sample_Other")["depth_percent"], 15.0)

        # Case-sensitive keys do NOT collide.
        self.assertEqual(resolve_object_config(base, "Cube")["depth_percent"], 10.0)
        self.assertEqual(resolve_object_config(base, "cube")["depth_percent"], 30.0)
        self.assertEqual(resolve_object_config(base, "Line1\nLine2")["depth_percent"], 40.0)

        # Exact map entry takes precedence over legacy wildcard.
        self.assertEqual(resolve_object_config(base, "Part_Override")["depth_percent"], 12.0)
        self.assertEqual(resolve_object_config(base, "Part_Wild")["depth_percent"], 50.0)

    def test_per_object_overrides(self):
        base = parse_config(
            json.dumps(
                {
                    "depth_percent": 15,
                    "min_walls": 2,
                    "smooth_transition": True,
                    "base_filament": 0,
                    "object_overrides": (
                        "# comment\n"
                        "Head_100pct: depth=100\n"
                        "Body_*: depth=0%, walls=3, smooth=0, base=2\n"
                    ),
                }
            )
        )
        h = resolve_object_config(base, "Head_100pct")
        self.assertEqual(h["depth_percent"], 100.0)

        b = resolve_object_config(base, "Body_Lower")
        self.assertEqual(b["depth_percent"], 0.0)
        self.assertEqual(b["min_walls"], 4)
        self.assertFalse(b["smooth_transition"])
        self.assertEqual(b["base_filament"], 2)

        other = resolve_object_config(base, "Unmatched")
        self.assertEqual(other["depth_percent"], 15.0)

    def test_line_width_and_wall_metrics(self):
        self.assertAlmostEqual(resolve_line_width_mm("0.42", 0.4, 0.4), 0.42)
        self.assertAlmostEqual(resolve_line_width_mm("110%", 0.4, 0.4), 0.44)
        self.assertAlmostEqual(resolve_line_width_mm("0", 0.4, 0.42), 0.42)

        layer = LayerInput(
            slice_z_mm=1.0,
            height_mm=0.2,
            islands=[],
            color_polys={},
            wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
        )
        d2, r_core = compute_layer_wall_metrics(layer, 2, 1_000_000.0)
        d6, _ = compute_layer_wall_metrics(layer, 6, 1_000_000.0)
        # 0.42 + (0.42 - 0.2*(1 - pi/4)) + 0.02 = 0.817 mm
        self.assertAlmostEqual(d2 / 1_000_000.0, 0.817, places=2)
        self.assertGreater(d6, d2 * 2.5)
        self.assertGreater(r_core, 0)

    def test_core_algorithm_depth_limiting_and_base_override(self):
        """Exercise full `run_paint_depth` on a 20x20 mm box with RectGeometryBackend."""
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731
        full_sq = (0, 0, s(20), s(20))
        # Paint right half [10..20] with filament 2, left half [0..10] with filament 1.
        left_half = (0, 0, s(10), s(20))
        right_half = (s(10), 0, s(20), s(20))

        def make_obj():
            layers = [
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=[full_sq],
                    color_polys={1: [left_half], 2: [right_half]},
                    wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
                )
                for z in range(15)
            ]
            return SlicerObjectInput(
                name="TestBox",
                mm_to_scaled=float(scale),
                layers=layers,
                all_fids={1, 2},
                active_fids={1, 2},
                default_fid=1,
                top_penetration_layers=0,
                bottom_penetration_layers=0,
            )

        backend = RectGeometryBackend()

        # 100% = disabled
        res_100 = run_paint_depth(
            make_obj(), backend, parse_config({"depth_percent": 100, "smooth_transition": False})
        )
        self.assertFalse(res_100.applied)

        # 15% on 20x20 box (R=10 mm -> d=1.5 mm) vs 0% (d_min ~0.82 mm)
        res_15 = run_paint_depth(
            make_obj(), backend, parse_config({"depth_percent": 15, "min_walls": 2, "smooth_transition": False})
        )
        res_0_w2 = run_paint_depth(
            make_obj(), backend, parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": False})
        )
        res_0_w6 = run_paint_depth(
            make_obj(), backend, parse_config({"depth_percent": 0, "min_walls": 6, "smooth_transition": False})
        )

        self.assertTrue(res_15.applied)
        self.assertTrue(res_0_w2.applied)
        self.assertTrue(res_0_w6.applied)

        mid = 7
        a_15 = _rect_area_mm2(res_15.color_polys[mid][2], scale)
        a_0_w2 = _rect_area_mm2(res_0_w2.color_polys[mid][2], scale)
        a_0_w6 = _rect_area_mm2(res_0_w6.color_polys[mid][2], scale)

        # Right half was 200 mm^2; 15% cuts to ~1.5 mm border (~55.5 mm^2), 0% w2 to ~0.82 mm (~31.4 mm^2).
        self.assertLess(a_15, 100.0)
        self.assertLess(a_0_w2, a_15)
        self.assertGreater(a_0_w6, a_0_w2 * 2.0)

        # Base filament override: default_fid=1 (dark), force base_filament=2 -> filament 2 takes core!
        res_base2 = run_paint_depth(
            make_obj(),
            backend,
            parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": False, "base_filament": 2}),
        )
        self.assertTrue(res_base2.applied)
        self.assertEqual(res_base2.base_fid, 2)
        self.assertGreater(_rect_area_mm2(res_base2.color_polys[mid][2], scale), 300.0)

    def test_smooth_transition_dual_curve_and_32_layer_cap(self):
        """Dual-curve smoothing propagates into painted layers and caps at 32 layers (incl. variable height)."""
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731
        full_sq = (0, 0, s(20), s(20))

        # Layers 0..9: unpainted base (fid=1). Layers 10..59: 100%-painted fid=2 with variable heights.
        layers = []
        z_mm = 0.0
        for z in range(60):
            h = 0.1 if (z % 2 == 0) else 0.15
            z_mm += h
            if z < 10:
                cdict = {1: [full_sq]}
            else:
                cdict = {2: [full_sq]}
            layers.append(
                LayerInput(
                    slice_z_mm=z_mm,
                    height_mm=h,
                    islands=[full_sq],
                    color_polys=cdict,
                    wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
                )
            )
        obj = SlicerObjectInput(
            name="SmoothCap",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 2},
            active_fids={1, 2},
            default_fid=1,
            top_penetration_layers=0,
            bottom_penetration_layers=0,
        )
        backend = RectGeometryBackend()
        res = run_paint_depth(obj, backend, parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": True}))
        self.assertTrue(res.applied)
        # Transition starts from z=9 -> must affect z=10 and must NOT exceed z=9 + 32 = 41.
        self.assertGreater(_rect_area_mm2(res.color_polys[10].get(1, []), scale), 10.0)
        for z in range(10 + K_MAX_PAINT_SMOOTH_LAYERS, 60):
            self.assertEqual(_rect_area_mm2(res.color_polys[z].get(1, []), scale), 0.0)

    def test_phase_2b_multicolor_smoothing_with_tb_separated(self):
        """With >= 2 non-base colors and top penetration active, tb stays intact while side paint smooths."""
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731
        full_sq = (0, 0, s(20), s(20))
        left_half = (0, 0, s(10), s(20))
        right_half = (s(10), 0, s(20), s(20))

        # z=0..9: fid 1 (left) + fid 2 (right); z=10..19: fid 2 (left) + fid 3 (right);
        # z=19 is top cap so tb[2][16..19] and tb[3][16..19] are protected.
        layers = []
        for z in range(20):
            cdict = {1: [left_half], 2: [right_half]} if z < 10 else {2: [left_half], 3: [right_half]}
            layers.append(
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=[full_sq],
                    color_polys=cdict,
                    wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
                )
            )
        obj = SlicerObjectInput(
            name="MultiTB",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 2, 3},
            active_fids={1, 2, 3},
            default_fid=1,
            top_penetration_layers=4,
            bottom_penetration_layers=0,
        )
        backend = RectGeometryBackend()
        res = run_paint_depth(obj, backend, parse_config({"depth_percent": 15, "min_walls": 2, "smooth_transition": True}))
        self.assertTrue(res.applied)
        # Top penetration layers (16..19) must remain 100% intact for both non-base colors.
        for z in range(16, 20):
            self.assertAlmostEqual(_rect_area_mm2(res.color_polys[z][2], scale), 200.0, places=1)
            self.assertAlmostEqual(_rect_area_mm2(res.color_polys[z][3], scale), 200.0, places=1)
        # Mid side-paint layers must have been carved well past the original 200 mm^2 base half.
        self.assertGreater(_rect_area_mm2(res.color_polys[5].get(1, []), scale), 220.0)
        # Phase 2B smoothed base core into z=10 inside the painted upper half (was 0 before smoothing).
        self.assertGreater(_rect_area_mm2(res.color_polys[10].get(1, []), scale), 20.0)

    def test_same_color_step_shield_on_fully_painted_upper_stage(self):
        """Upper fully-painted stage (layer_max_depth == 0) still shields side wall adjacent to tb ledge."""
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731
        wide = (0, 0, s(20), s(20))
        narrow = (s(4), s(4), s(16), s(16))

        # z=0..9: wide 20x20, base fid 1 left [0..12], painted fid 2 right [12..20]
        # z=10..17: narrow 12x12 completely painted with fid 2 -> exposes ledge on z=9 with fid 2!
        layers = []
        for z in range(18):
            if z < 10:
                cdict = {1: [(0, 0, s(12), s(20))], 2: [(s(12), 0, s(20), s(20))]}
                isl = [wide]
            else:
                cdict = {2: [narrow]}
                isl = [narrow]
            layers.append(
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=isl,
                    color_polys=cdict,
                    wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
                )
            )
        obj = SlicerObjectInput(
            name="StepShield",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 2},
            active_fids={1, 2},
            default_fid=1,
            top_penetration_layers=4,
            bottom_penetration_layers=0,
        )
        backend = RectGeometryBackend()
        res = run_paint_depth(obj, backend, parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": True}))
        self.assertTrue(res.applied)
        # On z=10 (just above the painted ledge on z=9), fid 2 must remain protected by shield (not hollowed out).
        upper_area_10 = _rect_area_mm2(res.color_polys[10].get(2, []), scale)
        self.assertAlmostEqual(upper_area_10, 144.0, places=1)

    def test_step6_per_island_no_cross_island_flooding(self):
        """Two disconnected islands: a flat top cap on island A must NOT flood bevels into island B."""
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731
        isl_a = (0, 0, s(16), s(16))
        isl_b = (s(40), 0, s(56), s(16))

        # Island A has fid 2 covering the top cap at z=11 and side strip on z=0..11.
        # Island B has ONLY base fid 1 on z=0..10 (and painted rim on x=[54..56]) — no top cap at z=11!
        layers = []
        for z in range(15):
            if z < 12:
                c1 = [(0, 0, s(14), s(16)), (s(40), 0, s(54), s(16))]
                c2 = [(s(14), 0, s(16), s(16)), (s(54), 0, s(56), s(16))]
                if z == 11:
                    # Top cap of island A is completely fid 2.
                    c1 = [(s(40), 0, s(54), s(16))]
                    c2 = [isl_a, (s(54), 0, s(56), s(16))]
                isl = [isl_a, isl_b]
            else:
                # Only island B continues higher with fid 1 body + thin fid 2 strip.
                c1 = [(s(40), 0, s(54), s(16))]
                c2 = [(s(54), 0, s(56), s(16))]
                isl = [isl_b]
            layers.append(
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=isl,
                    color_polys={1: c1, 2: c2},
                    wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
                )
            )
        obj = SlicerObjectInput(
            name="TwoIslands",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 2},
            active_fids={1, 2},
            default_fid=1,
            top_penetration_layers=4,
            bottom_penetration_layers=0,
        )
        backend = RectGeometryBackend()
        res = run_paint_depth(obj, backend, parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": True}))
        self.assertTrue(res.applied)
        # Check island B on z=8..10: fid 2 must stay only on its thin outer strip (no flooded interior bevel from A!).
        for z in (8, 9, 10):
            isl_b_f2 = backend.intersect(res.color_polys[z].get(2, []), [isl_b])
            self.assertLess(_rect_area_mm2(isl_b_f2, scale), 35.0)
        # Meanwhile island A top cap (z=11) stays fully fid 2.
        isl_a_f2_top = backend.intersect(res.color_polys[11].get(2, []), [isl_a])
        self.assertAlmostEqual(_rect_area_mm2(isl_a_f2_top, scale), 256.0, places=1)

    def test_default_fid_zero_picks_highest_area_filament(self):
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731
        full_sq = (0, 0, s(20), s(20))
        # fid 1 covers only 20% (4 mm strip), fid 2 covers 80% (16 mm strip).
        layers = [
            LayerInput(
                slice_z_mm=0.2 * (z + 1),
                height_mm=0.2,
                islands=[full_sq],
                color_polys={1: [(0, 0, s(4), s(20))], 2: [(s(4), 0, s(20), s(20))]},
                wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
            )
            for z in range(10)
        ]
        obj = SlicerObjectInput(
            name="MultiPartAmbiguous",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 2},
            active_fids={1, 2},
            default_fid=0,
            top_penetration_layers=0,
            bottom_penetration_layers=0,
        )
        res = run_paint_depth(
            obj, RectGeometryBackend(), parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": False})
        )
        self.assertTrue(res.applied)
        self.assertEqual(res.base_fid, 2)

    def test_cancellation_stops_pipeline(self):
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731
        full_sq = (0, 0, s(20), s(20))
        layers = [
            LayerInput(
                slice_z_mm=0.2 * (z + 1),
                height_mm=0.2,
                islands=[full_sq],
                color_polys={1: [(0, 0, s(10), s(20))], 2: [(s(10), 0, s(20), s(20))]},
                wall_specs=[WallLineSpec(outer_wall_mm=0.42, inner_wall_mm=0.45)],
            )
            for z in range(20)
        ]
        obj = SlicerObjectInput("CancelTest", float(scale), layers, {1, 2}, {1, 2}, 1)
        calls = {"n": 0}

        def cancel_after_3():
            calls["n"] += 1
            return calls["n"] >= 3

        res = run_paint_depth(
            obj,
            RectGeometryBackend(),
            parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": True}),
            is_cancelled=cancel_after_3,
        )
        self.assertTrue(res.cancelled)
        self.assertFalse(res.applied)

    def test_ui_html_bridge_injection_and_escaping(self):
        html_orca = render_config_ui(DEFAULTS, host_bridge="orca")
        self.assertIn("window.orca", html_orca)
        self.assertIn('"depth_percent": 15.0', html_orca)
        html_custom = render_config_ui(DEFAULTS, host_bridge="mySlicer")
        self.assertIn("window.mySlicer", html_custom)

        # Escaping </script>, \u2028, \u2029 and placeholder collision resistance in BOTH blobs.
        nasty_defaults = dict(
            DEFAULTS,
            object_overrides="</script><script>alert(1)</script>\u2028\u2029__SCENE_DATA____HOST_BRIDGE__",
        )
        nasty_scene = {
            "objects": [{"name": "</script>\u2028__HOST_BRIDGE__", "painted": True, "extruder": 1}],
            "filaments": [],
            "language": "en",
        }
        rendered = render_config_ui(nasty_defaults, host_bridge="orca", scene_data=nasty_scene)
        self.assertNotIn("</script><script>", rendered)
        self.assertIn("\\u003c/script>", rendered)
        self.assertNotIn("\u2028", rendered)
        self.assertNotIn("\u2029", rendered)
        self.assertIn("\\u2028", rendered)
        self.assertIn("\\u2029", rendered)
        # Ensure placeholder literals inside JSON were NOT recursively replaced.
        self.assertIn("__SCENE_DATA____HOST_BRIDGE__", rendered)
        self.assertIn("prefers-color-scheme: dark", rendered)
        self.assertNotIn("Math.max(filaments.length, 4)", rendered)

        with self.assertRaises(ValueError):
            render_config_ui(DEFAULTS, host_bridge="orca;evil()")

    def _load_bundled_module(self, out_py: Path, mock_orca: types.ModuleType):
        prev = sys.modules.get("orca")
        sys.modules["orca"] = mock_orca
        try:
            spec = importlib.util.spec_from_file_location("bundled_paint_depth", str(out_py))
            mod = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(mod)
            return mod
        finally:
            if prev is None:
                sys.modules.pop("orca", None)
            else:
                sys.modules["orca"] = prev

    def test_bundler_produces_importable_standalone_orca_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_py = build_dist.build_orcaslicer(out_dir=Path(tmp))
            self.assertTrue(out_py.is_file())
            text = out_py.read_text(encoding="utf-8")
            self.assertIn("# [tool.orcaslicer.plugin]", text)
            self.assertNotIn("from paint_depth_core", text)
            # Ensure AST-based stripping did NOT touch multiline string literal references.
            self.assertIn("var DEFAULTS = __PLUGIN_DEFAULTS__;", text)

            # Verify _strip_module_source preserves import-like lines inside strings and functions.
            sample = (
                '"""doc"""\n'
                "import json\n"
                "from paint_depth_core.config import DEFAULTS\n"
                'S = """\nimport math\nfrom .foo import bar\n"""\n'
                "def f():\n"
                "    import sys\n"
                "    return sys.version\n"
            )
            hoisted, body = build_dist._strip_module_source(sample, "sample.py")
            self.assertEqual(hoisted, [("import", "json", None)])
            self.assertIn("import math", body)
            self.assertIn("from .foo import bar", body)
            self.assertIn("    import sys", body)

            # Dynamically import the bundled single-file plugin with a minimal mock `orca` module.
            mock_orca = types.ModuleType("orca")
            mock_orca.base = object
            mock_orca.plugin = lambda cls: cls
            mock_orca.register_capability = lambda cls: None
            mock_orca.slicing = types.SimpleNamespace(
                SlicingPipelineCapabilityBase=object,
                Step=types.SimpleNamespace(posSlice=1),
                unscale=lambda v: v * 1e-6,
            )
            mock_orca.host = types.SimpleNamespace(stInternal=0)
            mock_orca.ExecutionResult = types.SimpleNamespace(success=lambda msg="": msg)

            mod = self._load_bundled_module(out_py, mock_orca)
            pipe = mod.PaintDepthPipeline()
            self.assertEqual(pipe.get_name(), "Paint Depth")
            self.assertEqual(pipe.get_default_config()["depth_percent"], 15.0)
            self.assertTrue(pipe.has_config_ui())
            self.assertIn("window.orca", pipe.get_config_ui())

    def test_adapter_multi_region_writeback_and_host_fixes(self):
        """Mock Orca host covering Fixes #15, #16, #17, #18, and #20."""
        rect_backend = RectGeometryBackend()
        scale = 1_000_000
        s = lambda mm: int(round(mm * scale))  # noqa: E731

        class FakePt:
            def __init__(self, x, y):
                self.x = x
                self.y = y

        class FakeContour:
            def __init__(self, rect):
                x0, y0, x1, y1 = rect
                self.points = [FakePt(x0, y0), FakePt(x1, y0), FakePt(x1, y1), FakePt(x0, y1)]

        class FakeExPoly:
            def __init__(self, rect):
                self.rect = rect
                self.contour = FakeContour(rect)

            def union_ex(self, other):
                return [FakeExPoly(r) for r in rect_backend.union([self.rect, other.rect])]

            def diff_ex(self, other):
                return [FakeExPoly(r) for r in rect_backend.diff([self.rect], [other.rect])]

            def intersection_ex(self, other):
                return [FakeExPoly(r) for r in rect_backend.intersect([self.rect], [other.rect])]

            def offset(self, delta):
                return [FakeExPoly(r) for r in rect_backend.offset([self.rect], delta)]

        class FakeSurf:
            def __init__(self, expoly, st):
                self.expolygon = expoly
                self.surface_type = st

        class FakeSlices:
            def __init__(self, polys, st):
                self.surfaces = [FakeSurf(p, st) for p in polys]

            def set(self, polys, st):
                self.surfaces = [FakeSurf(p, st) for p in polys]

            def clear(self):
                self.surfaces = []

        class FakeRegion:
            def __init__(self, cfg_map, polys, st):
                self._cfg = cfg_map
                self.slices = FakeSlices(polys, st)

            def config_value(self, k):
                return self._cfg.get(k)

        class FakeLayer:
            def __init__(self, z_mm, h_mm, lslices, regions):
                self.slice_z = z_mm
                self.height = h_mm
                self._lslices = lslices
                self._regions = regions
                self.rebuilt = False

            def lslices(self):
                return self._lslices

            def regions(self):
                return self._regions

            def make_slices(self):
                self.rebuilt = True

        # Build 6 layers where:
        # - Region 0: fid 1 (main body [0..10]), outer_wall_filament_id="0" must fall back to wall_filament="1"
        # - Region 1: fid 1 (modifier [0..4]), surface_type=77 (MUST NOT be wiped!)
        # - Region 2: fid 2 (main painted [10..20]), top_color_penetration_layers="0" falls back to top_shell_layers="2"
        # - Region 3: fid 2 (modifier [10..20] top strip [16..20]), surface_type=88 (MUST NOT be wiped!)
        full_sq = FakeExPoly((0, 0, s(20), s(20)))
        layers = []
        for z in range(6):
            r0 = FakeRegion(
                {
                    "outer_wall_filament_id": "0",
                    "wall_filament": "1",
                    "top_shell_layers": "2",
                    "bottom_shell_layers": "1",
                    "top_color_penetration_layers": "0",
                    "bottom_color_penetration_layers": "0",
                },
                [FakeExPoly((0, 0, s(10), s(20)))],
                10,
            )
            r1 = FakeRegion(
                {"outer_wall_filament_id": "1", "top_shell_layers": "1", "bottom_shell_layers": "1"},
                [FakeExPoly((0, 0, s(4), s(20)))],
                77,
            )
            r2 = FakeRegion(
                {
                    "outer_wall_filament_id": "2",
                    "top_shell_layers": "2",
                    "bottom_shell_layers": "1",
                    "top_color_penetration_layers": "0",
                    "bottom_color_penetration_layers": "0",
                },
                [FakeExPoly((s(10), 0, s(20), s(16)))],
                20,
            )
            r3 = FakeRegion(
                {"outer_wall_filament_id": "2", "top_shell_layers": "2", "bottom_shell_layers": "1"},
                [FakeExPoly((s(10), s(16), s(20), s(20)))],
                88,
            )
            layers.append(FakeLayer(0.2 * (z + 1), 0.2, [full_sq], [r0, r1, r2, r3]))

        class FakeVol:
            def __init__(self, eid, painted):
                self._eid = eid
                self._painted = painted

            def is_model_part(self):
                return True

            def extruder_id(self):
                return self._eid

            def is_mm_painted(self):
                return self._painted

        class FakeModelObj:
            name = "MockObj"

            def volumes(self):
                return [FakeVol(1, True), FakeVol(2, False)]

        class FakeObj:
            def layers(self):
                return layers

            def model_object(self):
                return FakeModelObj()

            def config_value(self, k):
                return {
                    "line_width": "0.42",
                    "initial_layer_line_width": "0.50",
                    # Wrong scope traps — adapter must NOT use obj for penetration layers.
                    "top_color_penetration_layers": "99",
                    "bottom_color_penetration_layers": "99",
                }.get(k)

        class FakeCtx:
            object = FakeObj()

            def cancelled(self):
                return False

            def config_value(self, k):
                return {"nozzle_diameter": "0.4, 0.6", "line_width": "0.80"}.get(k)

        class FakeBundle:
            def full_config_value(self, k):
                if k == "filament_colour":
                    return "#111111;;#333333"
                if k == "filament_type":
                    return "PLA;PETG;ABS"
                return ""

            def current_filament_preset_names(self):
                return ["Black", "Clear", "Gray"]

        mock_orca = types.ModuleType("orca")
        mock_orca.base = object
        mock_orca.plugin = lambda cls: cls
        mock_orca.register_capability = lambda cls: None
        mock_orca.slicing = types.SimpleNamespace(
            SlicingPipelineCapabilityBase=object,
            Step=types.SimpleNamespace(posSlice=1),
            unscale=lambda v: v * 1e-6,
        )
        mock_orca.host = types.SimpleNamespace(
            stInternal=0,
            model=lambda: None,
            preset_bundle=lambda: FakeBundle(),
            app_info=lambda: {"language": "en"},
        )
        mock_orca.ExecutionResult = types.SimpleNamespace(success=lambda msg="": msg)

        with tempfile.TemporaryDirectory() as tmp:
            out_py = build_dist.build_orcaslicer(out_dir=Path(tmp))
            mod = self._load_bundled_module(out_py, mock_orca)

            # Verify Fix #20: empty filament slot preserved in _collect_orca_scene_data.
            scene = mod._collect_orca_scene_data()
            self.assertEqual(len(scene["filaments"]), 3)
            self.assertEqual(scene["filaments"][1]["color"], "")
            self.assertEqual(scene["filaments"][2]["color"], "#333333")

            # Verify Fix #20: OrcaGeometryBackend.union handles disjoint AABB-overlapping polygons & empty res.
            be = mod.OrcaGeometryBackend()
            class DisjointOverlap:
                def __init__(self, bb, mode="disjoint"):
                    self.bb = bb
                    self.mode = mode
                    x0, y0, x1, y1 = bb
                    self.contour = FakeContour((x0, y0, x1, y1))

                def union_ex(self, other):
                    if self.mode == "empty":
                        return []
                    return [self, other]

            d1 = DisjointOverlap((0, 0, 10, 10))
            d2 = DisjointOverlap((2, 2, 8, 8))
            self.assertEqual(len(be.union([d1, d2])), 2)
            e1 = DisjointOverlap((0, 0, 10, 10), mode="empty")
            e2 = DisjointOverlap((2, 2, 8, 8), mode="empty")
            self.assertEqual(len(be.union([e1, e2])), 0)

            # Verify Fix #15, #16, #17, #18 in apply_orca_paint_depth.
            msg = mod.apply_orca_paint_depth(
                FakeCtx(), parse_config({"depth_percent": 0, "min_walls": 2, "smooth_transition": False})
            )
            self.assertIn("Paint Depth applied", msg)
            # Verify Fix #16: exact bottom=1 (layer 0) and top=2 (layers 4,5) protection from region config.
            self.assertFalse(layers[0].rebuilt)
            self.assertFalse(layers[4].rebuilt)
            self.assertFalse(layers[5].rebuilt)
            # On middle layer (z=2, outside top=2 and bottom=1), modifier regions r1 (fid 1) & r3 (fid 2) MUST survive!
            mid_layer = layers[2]
            self.assertTrue(mid_layer.rebuilt)
            r0_m, r1_m, r2_m, r3_m = mid_layer.regions()
            self.assertTrue(r0_m.slices.surfaces)
            self.assertTrue(r1_m.slices.surfaces)
            self.assertEqual(r1_m.slices.surfaces[0].surface_type, 77)
            self.assertTrue(r2_m.slices.surfaces)
            self.assertTrue(r3_m.slices.surfaces)
            self.assertEqual(r3_m.slices.surfaces[0].surface_type, 88)
            # Verify layer 2 actually carved core into fid 1 (unlike obj trap top=99 which would block all layers).
            r0_area = _rect_area_mm2([sf.expolygon.rect for sf in r0_m.slices.surfaces], scale)
            self.assertGreater(r0_area, 250.0)
            # Verify nozzle indexing helper & line width scope.
            self.assertEqual(mod._nozzle_for_fid([0.4, 0.6], 1), 0.4)
            self.assertEqual(mod._nozzle_for_fid([0.4, 0.6], 2), 0.6)
            self.assertEqual(mod._nozzle_for_fid([0.4, 0.6], 5), 0.4)

    def test_per_filament_config_sanitization_and_object_override(self):
        cfg = parse_config(
            {
                "depth_percent": 100,
                "min_walls": 2,
                "per_filament_enabled": True,
                "filament_overrides": {
                    "2": {"follow_global": False, "depth_percent": -10, "min_walls": 3},
                    3: {"follow_global": False, "depth_percent": 145, "min_walls": 6},
                    "0": {"follow_global": False, "depth_percent": 10},
                    "-1": {"follow_global": False, "depth_percent": 10},
                    "abc": {"follow_global": False, "depth_percent": 15},
                    "4": {"follow_global": True, "depth_percent": 0, "min_walls": 8},
                    "5": {"follow_global": False, "depth_percent": float("nan"), "min_walls": 6},
                    "6": {"follow_global": False, "depth_percent": 40.5, "min_walls": 8},
                },
                "object_overrides_map": {
                    "Untouched_100": {"follow_global": False, "depth_percent": 100, "per_filament_enabled": False},
                    "Shallow_Obj": {
                        "follow_global": False,
                        "depth_percent": 5,
                        "min_walls": 4,
                        "per_filament_enabled": True,
                        "filament_overrides": {
                            "3": {"follow_prev": False, "depth_percent": 20, "min_walls": 8},
                            "6": {"follow_prev": True, "depth_percent": 0, "min_walls": 2},
                        },
                    },
                },
            }
        )
        self.assertTrue(cfg["per_filament_enabled"])
        self.assertEqual(
            cfg["filament_overrides"],
            {
                "2": {"follow_global": False, "depth_percent": 0.0, "min_walls": 4},
                "3": {"follow_global": False, "depth_percent": 100.0, "min_walls": 6},
                "5": {"follow_global": False, "min_walls": 6},
                "6": {"follow_global": False, "depth_percent": 40.5, "min_walls": 8},
            },
        )
        self.assertTrue(has_any_active_paint_depth(cfg))
        self.assertEqual(get_effective_filament_params(cfg, 2), (0.0, 4))
        self.assertEqual(get_effective_filament_params(cfg, 3), (100.0, 6))
        self.assertEqual(get_effective_filament_params(cfg, 4), (100.0, 2))
        self.assertEqual(get_effective_filament_params(cfg, 6), (40.5, 8))

        # Explicitly overriding an object to 100% (without object per-filament enabled) disables Paint Depth.
        obj_off = resolve_object_config(cfg, "Untouched_100")
        self.assertFalse(obj_off["per_filament_enabled"])
        self.assertEqual(obj_off["filament_overrides"], {})
        self.assertFalse(has_any_active_paint_depth(obj_off))

        # Object with per_filament_enabled inherits front-table overrides for follow_prev slots
        # (#2 -> 0%/4w, #6 -> 40.5%/8w), overrides #3 -> 20%/8w, and uses object base 5%/4w for #4.
        obj_on = resolve_object_config(cfg, "Shallow_Obj")
        self.assertEqual(obj_on["depth_percent"], 5.0)
        self.assertEqual(obj_on["min_walls"], 4)
        self.assertEqual(get_effective_filament_params(obj_on, 2), (0.0, 4))
        self.assertEqual(get_effective_filament_params(obj_on, 3), (20.0, 8))
        self.assertEqual(get_effective_filament_params(obj_on, 4), (5.0, 4))
        self.assertEqual(get_effective_filament_params(obj_on, 6), (40.5, 8))

    def test_per_filament_xy_different_depths_min_walls_and_100pct_untouched(self):
        scale = 1_000_000
        backend = RectGeometryBackend()

        def r(x0, y0, x1, y1):
            return (int(x0 * scale), int(y0 * scale), int(x1 * scale), int(y1 * scale))

        # 40x40 mm island: base (fid=1) on bottom strip y=[0, 8],
        # fid=2 on left side x=[0, 20], y=[8, 40], fid=3 on right side x=[20, 40], y=[8, 40].
        island = r(0, 0, 40, 40)
        base_orig = [r(0, 0, 40, 8)]
        f2_orig = [r(0, 8, 20, 40)]
        f3_orig = [r(20, 8, 40, 40)]
        orig_f2_area = _rect_area_mm2(f2_orig, scale)
        orig_f3_area = _rect_area_mm2(f3_orig, scale)

        layers = [
            LayerInput(
                slice_z_mm=0.2 * (z + 1),
                height_mm=0.2,
                islands=[island],
                color_polys={1: list(base_orig), 2: list(f2_orig), 3: list(f3_orig)},
                wall_specs=[WallLineSpec(0.42, 0.45)],
            )
            for z in range(8)
        ]
        obj = SlicerObjectInput(
            name="PerFilamentXY",
            mm_to_scaled=scale,
            layers=layers,
            all_fids={1, 2, 3},
            active_fids={1, 2, 3},
            default_fid=1,
            top_penetration_layers=0,
            bottom_penetration_layers=0,
        )

        # Case A: Both at 0% depth, but fid=2 uses 2 walls while fid=3 uses 8 walls -> fid=3 MUST keep thicker shell!
        cfg_w = parse_config(
            {
                "depth_percent": 0.0,
                "min_walls": 2,
                "smooth_transition": False,
                "per_filament_enabled": True,
                "filament_overrides": {
                    "2": {"follow_global": False, "depth_percent": 0.0, "min_walls": 2},
                    "3": {"follow_global": False, "depth_percent": 0.0, "min_walls": 8},
                },
            }
        )
        res_w = run_paint_depth(obj, backend, cfg_w)
        self.assertTrue(res_w.applied)
        f2_area_w = _rect_area_mm2(res_w.color_polys[4][2], scale)
        f3_area_w = _rect_area_mm2(res_w.color_polys[4][3], scale)
        self.assertGreater(f3_area_w, f2_area_w * 2.5)
        self.assertIn("#2=0%/2w", res_w.message)
        self.assertIn("#3=0%/8w", res_w.message)

        # Case B: Global 100% (off), ONLY fid=2 overridden to 0%/2w -> fid=3 MUST remain 100% untouched.
        cfg_b = parse_config(
            {
                "depth_percent": 100.0,
                "min_walls": 2,
                "smooth_transition": False,
                "per_filament_enabled": True,
                "filament_overrides": {
                    "2": {"follow_global": False, "depth_percent": 0.0, "min_walls": 2},
                },
            }
        )
        res_b = run_paint_depth(obj, backend, cfg_b)
        self.assertTrue(res_b.applied)
        f2_area_b = _rect_area_mm2(res_b.color_polys[4][2], scale)
        f3_area_b = _rect_area_mm2(res_b.color_polys[4][3], scale)
        self.assertLess(f2_area_b, orig_f2_area * 0.25)
        self.assertAlmostEqual(f3_area_b, orig_f3_area, places=3)

    def test_per_filament_z_smoothing_respects_per_slot_min_walls_and_no_phantom_base(self):
        scale = 1_000_000
        backend = RectGeometryBackend()

        def r(x0, y0, x1, y1):
            return (int(x0 * scale), int(y0 * scale), int(x1 * scale), int(y1 * scale))

        # 40x40 mm tower: layers 0..9 painted fid=2 (0% / 2 walls), layers 10..29 painted fid=3 (0% / 8 walls),
        # with base (fid=1) exposed along y=[0, 6] on every layer.
        # Smoothing from 2-wall fid=2 below MUST NOT violate fid=3's 8-wall minimum thickness!
        island = r(0, 0, 40, 40)
        layers = []
        for z in range(30):
            paint_fid = 2 if z < 10 else 3
            layers.append(
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=[island],
                    color_polys={1: [r(0, 0, 40, 6)], paint_fid: [r(0, 6, 40, 40)]},
                    wall_specs=[WallLineSpec(0.42, 0.45)],
                )
            )
        obj = SlicerObjectInput(
            name="PerFilamentZWalls",
            mm_to_scaled=scale,
            layers=layers,
            all_fids={1, 2, 3},
            active_fids={1, 2, 3},
            default_fid=1,
            top_penetration_layers=0,
            bottom_penetration_layers=0,
        )
        cfg = parse_config(
            {
                "depth_percent": 15.0,
                "min_walls": 2,
                "smooth_transition": True,
                "per_filament_enabled": True,
                "filament_overrides": {
                    "2": {"follow_global": False, "depth_percent": 0.0, "min_walls": 2},
                    "3": {"follow_global": False, "depth_percent": 0.0, "min_walls": 8},
                },
            }
        )
        res = run_paint_depth(obj, backend, cfg)
        self.assertTrue(res.applied)
        # Check fid=3 at the seam (z=10) preserves its full 8-wall outer perimeter (matching z=28)
        f3_seam = _rect_area_mm2(res.color_polys[10][3], scale)
        f3_steady = _rect_area_mm2(res.color_polys[28][3], scale)
        self.assertAlmostEqual(f3_seam, f3_steady, places=2)
        # And fid=2 (2 walls) is much thinner than fid=3 (8 walls)
        f2_steady = _rect_area_mm2(res.color_polys[4][2], scale)
        self.assertLess(f2_steady, f3_steady * 0.45)

        # Purely multi-color island (zero base exposure anywhere on island, fid=1 only on a separate island)
        # must NOT inject phantom base core when switching between fid=2 and fid=3.
        isl_a = r(0, 0, 30, 30)
        isl_b = r(60, 0, 90, 30)
        layers_pure = []
        for z in range(16):
            paint_fid = 2 if z < 8 else 3
            layers_pure.append(
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=[isl_a, isl_b],
                    color_polys={1: [isl_b], paint_fid: [isl_a]},
                    wall_specs=[WallLineSpec(0.42, 0.45)],
                )
            )
        obj_pure = SlicerObjectInput(
            name="PureMultiNoPhantom",
            mm_to_scaled=scale,
            layers=layers_pure,
            all_fids={1, 2, 3},
            active_fids={1, 2, 3},
            default_fid=1,
            top_penetration_layers=0,
            bottom_penetration_layers=0,
        )
        res_pure = run_paint_depth(obj_pure, backend, cfg)
        self.assertFalse(res_pure.applied)

    def test_per_filament_ui_matches_spec(self):
        html_zh = render_config_ui(
            DEFAULTS,
            host_bridge="orca",
            scene_data={
                "objects": [{"name": "Cube", "painted": True, "extruder": 1}],
                "filaments": [
                    {"slot": 1, "color": "#FFFFFF", "label": "White"},
                    {"slot": 2, "color": "#111111", "label": "Black"},
                ],
                "language": "zh_CN",
            },
        )
        self.assertIn("按耗材区分深度", html_zh)
        self.assertIn("全局参数", html_zh)
        self.assertIn("跟随全局", html_zh)
        self.assertIn("跟随前表", html_zh)
        self.assertNotIn("测试版", html_zh)
        self.assertNotIn("按颜色区分深度", html_zh)

    def test_bottom_penetration_full_paint_monotonic_bowl(self):
        """Regression test: 100%-painted bottom penetration layers must NOT trigger fake upward base propagation."""
        backend = RectGeometryBackend()
        scale = 1_000_000
        r = lambda x0, y0, x1, y1: (int(x0 * scale), int(y0 * scale), int(x1 * scale), int(y1 * scale))
        full = r(0, 0, 40, 40)
        left_base = r(0, 0, 20, 40)
        right_paint = r(20, 0, 40, 40)
        layers = []
        for z in range(60):
            if z < 40:
                cdict = {4: [full]}
            else:
                cdict = {1: [left_base], 2: [right_paint]}
            layers.append(
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=[full],
                    color_polys=cdict,
                    wall_specs=[WallLineSpec(0.42, 0.45)],
                )
            )
        obj = SlicerObjectInput(
            name="BottomFullPaintBowl",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 2, 4},
            active_fids={1, 2, 4},
            default_fid=1,
            top_penetration_layers=5,
            bottom_penetration_layers=5,
        )
        cfg = parse_config({"depth_percent": 15.0, "min_walls": 2, "smooth_transition": True})
        res = run_paint_depth(obj, backend, cfg)
        self.assertTrue(res.applied)
        # Base area inside the 100%-painted bottom band (z=0..39) must be non-decreasing with z (smooth bowl downward from z=40,
        # NEVER a pinched hourglass from a fake upward base at z=4!).
        base_areas = [_rect_area_mm2(res.color_polys[z].get(1, []), scale) for z in range(40)]
        for z in range(1, 40):
            self.assertGreaterEqual(
                base_areas[z] + 1e-3,
                base_areas[z - 1],
                f"Non-monotonic base area inside bottom band at z={z}: {base_areas[z - 1]:.2f} -> {base_areas[z]:.2f}",
            )
        # Bottom penetration layers (z=0..4) stay 100% solid painted with 0 base.
        for z in range(5):
            self.assertEqual(base_areas[z], 0.0)

    def test_step6_source1_same_color_inner_corner_continuity(self):
        """Regression test: upper same-color side wall landing on a painted step must bridge seamlessly across the inner corner."""
        backend = RectGeometryBackend()
        scale = 1_000_000
        r = lambda x0, y0, x1, y1: (int(x0 * scale), int(y0 * scale), int(x1 * scale), int(y1 * scale))
        # Lower wide stage [0..40] x [0..40], upper narrow stage [6..34] x [0..40] (step ledge on right [34..40])
        wide_isl = r(0, 0, 40, 40)
        narrow_isl = r(6, 0, 34, 40)
        layers = []
        for z in range(40):
            if z < 20:
                # Wide stage: left base [0..20], right yellow [20..40]
                cdict = {1: [r(0, 0, 20, 40)], 2: [r(20, 0, 40, 40)]}
                isl = wide_isl
            else:
                # Narrow stage: left base [6..20], right yellow [20..34]
                cdict = {1: [r(6, 0, 20, 40)], 2: [r(20, 0, 34, 40)]}
                isl = narrow_isl
            layers.append(
                LayerInput(
                    slice_z_mm=0.2 * (z + 1),
                    height_mm=0.2,
                    islands=[isl],
                    color_polys=cdict,
                    wall_specs=[WallLineSpec(0.42, 0.45)],
                )
            )
        obj = SlicerObjectInput(
            name="SteppedInnerCorner",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 2},
            active_fids={1, 2},
            default_fid=1,
            top_penetration_layers=5,
            bottom_penetration_layers=0,
        )
        cfg = parse_config({"depth_percent": 15.0, "min_walls": 2, "smooth_transition": True})
        res = run_paint_depth(obj, backend, cfg)
        self.assertTrue(res.applied)
        # At z=19 (top layer of lower wide stage, right underneath z=20 narrow wall):
        # Source 1 must extend yellow INWARD past X=34 to match the upper wall's inner edge (~X=31.9),
        # instead of leaving a horizontal disconnection at X=34!
        upper_min_x = min(p[0] for p in res.color_polys[20][2]) / scale
        upper_steady_min_x = min(p[0] for p in res.color_polys[35][2]) / scale
        step_top_min_x = min(p[0] for p in res.color_polys[19][2]) / scale
        # Upper wall right above the step (z=20) must NOT be pinched thin vs steady upper wall (z=35)!
        self.assertAlmostEqual(upper_min_x, upper_steady_min_x, delta=0.25)
        self.assertLess(
            step_top_min_x,
            33.5,
            f"Inner corner disconnected! z=19 yellow starts at X={step_top_min_x:.2f} (upper wall at X={upper_min_x:.2f})",
        )
        self.assertAlmostEqual(step_top_min_x, upper_min_x, delta=0.5)

    def test_voronoi_micro_gap_between_adjacent_painted_wedges_is_welded(self):
        """Regression test: a 0.004 mm Voronoi quantization micro-gap between two adjacent painted
        regions must be welded when both interiors are reclaimed into base_fid, instead of leaving
        an internal hairline slit that generates spurious double walls inside the core.
        """
        backend = RectGeometryBackend()
        scale = 1_000_000
        r = lambda x0, y0, x1, y1: (int(round(x0 * scale)), int(round(y0 * scale)), int(round(x1 * scale)), int(round(y1 * scale)))
        full_isl = r(0, 0, 40, 40)
        # Left half [0..20] is base (#1); top-right [20..40, 20.002..40] is Magenta (#3);
        # bottom-right [20..40, 0..19.998] is Cyan (#4) — leaving a 0.004 mm horizontal micro-gap at y=20!
        # Use uniform 15% depth so RectGeometryBackend (axis-aligned rects) can coalesce the merged
        # right-half core into one rectangle when closing bridges the 0.004 mm gap.
        layers = [
            LayerInput(
                slice_z_mm=0.2 * (z + 1),
                height_mm=0.2,
                islands=[full_isl],
                color_polys={
                    1: [r(0, 0, 20, 40)],
                    3: [r(20, 20.002, 40, 40)],
                    4: [r(20, 0, 40, 19.998)],
                },
                wall_specs=[WallLineSpec(0.42, 0.45)],
            )
            for z in range(12)
        ]
        obj = SlicerObjectInput(
            name="VoronoiMicroGap",
            mm_to_scaled=float(scale),
            layers=layers,
            all_fids={1, 3, 4},
            active_fids={1, 3, 4},
            default_fid=1,
            top_penetration_layers=0,
            bottom_penetration_layers=0,
        )
        cfg = parse_config({"depth_percent": 15.0, "min_walls": 2, "smooth_transition": False})
        res = run_paint_depth(obj, backend, cfg)
        self.assertTrue(res.applied)
        # At the interior seam (x=24..29, y=19.995..20.005) — strictly deeper than the 15% shell (3 mm from x=40 -> x=37) —
        # base_fid (#1) must completely cover the 0.004 mm micro-gap (zero slit!) while never overlapping #3 or #4.
        seam_probe = [r(24, 19.995, 29, 20.005)]
        base_z = res.color_polys[6][1]
        uncovered = backend.diff(seam_probe, base_z)
        self.assertEqual(uncovered, [], f"Micro-gap at y=20 was NOT welded in base_fid! Uncovered: {uncovered}")
        # Verify zero overlap with kept painted regions #3 and #4.
        self.assertEqual(backend.intersect(base_z, res.color_polys[6].get(3, [])), [])
        self.assertEqual(backend.intersect(base_z, res.color_polys[6].get(4, [])), [])


if __name__ == "__main__":
    unittest.main()
