# Architecture: Shared Core + Slicer Adapter Pattern

## Design Goal
Keep 100% of the Paint Depth V6 algorithm, configuration schema, per-object override parser, and bilingual Config UI in **one slicer-agnostic package** (`core/paint_depth_core/`), while keeping each slicer integration as a **thin, replaceable adapter** under `adapters/<slicer>/`.

When a slicer that currently lacks a slicing-pipeline hook (e.g., PrusaSlicer 3.0 Lua, Bambu Studio, CuraEngine) adds one in the future, supporting it requires only implementing two small contracts — **zero algorithm duplication**.

---

## Two-Contract Adapter Interface

Every slicer adapter bridges its host runtime to `core/paint_depth_core/` via:

### 1. `GeometryBackend` (`core/paint_depth_core/backend.py`)
Five 2D scaled-integer polygon operations over the host's native polygon representation (no format conversion overhead when the host exposes Clipper directly):
- `bbox(poly) -> (min_x, min_y, max_x, max_y) | None`
- `union(polys) -> list[Poly]`
- `offset(polys, delta: int) -> list[Poly]`
- `diff(subject, clip) -> list[Poly]`
- `intersect(a, b) -> list[Poly]`

Morphological opening/closing, island overlap filtering, binary-search inscribed radius, and the multiscale local adaptive core ladder are all implemented once in `core/paint_depth_core/backend.py` on top of these 5 primitives.

### 2. `SlicerObjectInput` → `run_paint_depth(...)` → Write-Back
1. **Extract** per-layer `slice_z_mm`, `height_mm`, merged `islands`, per-filament `color_polys`, `wall_specs`, and top/bottom penetration layer counts into `SlicerObjectInput`.
2. **Execute** `result = run_paint_depth(obj_input, backend, cfg, is_cancelled=...)`.
3. **Write back** `result.color_polys[z][fid]` for every layer where `result.layers_modified[z]` is `True`, then trigger the host's layer-slice refresh (e.g., `layer.make_slices()` in OrcaSlicer).

---

## Zero-Dependency Distribution Bundling (`tools/build_dist.py`)
Many slicer plugin managers (such as OrcaSlicer 2.5+) expect a **single drop-in `.py` file** with a PEP 723 metadata header and no external packages on `sys.path`.

`tools/build_dist.py` automatically assembles:
```text
PEP 723 header (adapters/<slicer>/plugin_meta.toml)
  + core/paint_depth_core/config.py
  + core/paint_depth_core/backend.py
  + core/paint_depth_core/algorithm.py
  + core/paint_depth_core/ui_html.py
  + adapters/<slicer>/adapter.py
  ─────────────────────────────────────────────
  => dist/<slicer>/paint_depth.py  (+ release .zip)
```
Developers edit clean modular files and test them with standard `unittest`; end users install a single zero-dependency file.
