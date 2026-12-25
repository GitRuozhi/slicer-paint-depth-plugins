"""Pure-Python unit tests for `core/paint_depth_core/` and `tools/build_dist.py`.

Runs with zero external dependencies and without any slicer installed.
"""

from __future__ import annotations

import importlib.util
import json
import sys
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
    LayerInput,
    SlicerObjectInput,
    compute_layer_wall_metrics,
    normalize_min_walls,
    parse_config,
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
        self.assertEqual(cfg2["base_filament"], 64)
        self.assertEqual(normalize_min_walls(1), 2)
        self.assertEqual(normalize_min_walls(5), 6)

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

    def test_ui_html_bridge_injection(self):
        html_orca = render_config_ui(DEFAULTS, host_bridge="orca")
        self.assertIn("window.orca", html_orca)
        self.assertIn('"depth_percent": 15.0', html_orca)
        html_custom = render_config_ui(DEFAULTS, host_bridge="mySlicer")
        self.assertIn("window.mySlicer", html_custom)

    def test_bundler_produces_importable_standalone_orca_plugin(self):
        out_py = build_dist.build_orcaslicer()
        self.assertTrue(out_py.is_file())
        text = out_py.read_text(encoding="utf-8")
        self.assertIn("# [tool.orcaslicer.plugin]", text)
        self.assertNotIn("from paint_depth_core", text)

        # Dynamically import the bundled single-file plugin with a minimal mock `orca` module.
        mock_orca = types.ModuleType("orca")
        mock_orca.base = object
        mock_orca.plugin = lambda cls: cls
        mock_orca.register_capability = lambda cls: None
        mock_slicing = types.SimpleNamespace(
            SlicingPipelineCapabilityBase=object,
            Step=types.SimpleNamespace(posSlice=1),
            unscale=lambda v: v * 1e-6,
        )
        mock_orca.slicing = mock_slicing
        mock_orca.host = types.SimpleNamespace(stInternal=0)
        mock_orca.ExecutionResult = types.SimpleNamespace(success=lambda msg="": msg)

        prev = sys.modules.get("orca")
        sys.modules["orca"] = mock_orca
        try:
            spec = importlib.util.spec_from_file_location("bundled_paint_depth", str(out_py))
            mod = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            spec.loader.exec_module(mod)
            pipe = mod.PaintDepthPipeline()
            self.assertEqual(pipe.get_name(), "Paint Depth")
            self.assertEqual(pipe.get_default_config()["depth_percent"], 15.0)
            self.assertTrue(pipe.has_config_ui())
            self.assertIn("window.orca", pipe.get_config_ui())
        finally:
            if prev is None:
                sys.modules.pop("orca", None)
            else:
                sys.modules["orca"] = prev


if __name__ == "__main__":
    unittest.main()
