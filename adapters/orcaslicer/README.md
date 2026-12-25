# OrcaSlicer Adapter (2.5.4+)

**Status:** Live & Verified ✅

Official OrcaSlicer 2.5.4+ ships an embedded Python 3.12 runtime and the `orca.slicing.SlicingPipelineCapabilityBase` SDK, allowing in-process hooks right at `orca.slicing.Step.posSlice` (immediately after `apply_mm_segmentation()` and before perimeter/infill/wipe-tower generation).

## Install (Zero Dependencies)

1. Build the standalone drop-in file (or download from Releases):
   ```bash
   python tools/build_dist.py --target orcaslicer
   ```
   Output: `dist/orcaslicer/paint_depth.py` (single file, no external packages required).
2. Open **OrcaSlicer 2.5.4+** → **Plugins** → **Install local plugin** → select `dist/orcaslicer/paint_depth.py` and enable it.
3. Turn on **Advanced mode** (the toggle next to `Process | Global | Objects`), go to **Others → Slicing Pipeline Plugin**, and select **`Paint Depth`**.
4. Click **Plugin Configuration** to configure:
   - **Global 4 options** (minimalist native layout, auto ZH/EN, Light/Dark themes, dependent options auto-hidden at `100%`):
     - **Paint depth (%)**: quick buttons `15%` / `0%` / `100%` + slider & input (`15%` recommended general-purpose, `0%` for translucent/transparent filament, `100%` disabled).
     - **Paint minimum wall lines**: positive even integer `>= 2` (`2` = 1 closed loop).
     - **Smooth paint depth transition**: dual-curve Z-smoothing capped at `32` layers.
     - **Paint base filament**: live filament dropdown with color swatches (`0` follows object default; `k >= 1` forces slot `k` as interior core when slot `k` already exists on the object).
   - **Direct per-object list**: automatically lists every object on the current plate — edit any value on a row directly to override that object (no checkboxes or text syntax required), and click `↺` to revert back to global.

## Known Limitation vs Native C++ PR
- OrcaSlicer's `posSlice` API can rewrite `LayerRegion` slices on regions that already exist for the object, but cannot create a brand-new `LayerRegion` for a filament slot that never appeared anywhere on that object. For unpainted slots, either paint a tiny dot with that slot or use the native C++ feature PR.
