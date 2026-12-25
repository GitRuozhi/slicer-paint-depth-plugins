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
3. In **Process settings → Others → Slicing pipeline plugins**, enable **`Paint Depth`**.
4. Click the plugin gear icon to configure:
   - **Paint depth (%)**: `15%` recommended general-purpose, `0%` for translucent/transparent filament, `100%` disabled.
   - **Min wall lines**: positive even integer `>= 2` (`2` = 1 closed loop).
   - **Smooth paint depth transition**: dual-curve Z-smoothing capped at `32` layers.
   - **Base filament**: `0` follows object default; `k >= 1` forces slot `k` as interior core (slot must already exist on the object).
   - **Per-object overrides**: optional `ObjectName: depth=0, walls=2, smooth=1, base=2` lines.

## Known Limitation vs Native C++ PR
- OrcaSlicer's `posSlice` API can rewrite `LayerRegion` slices on regions that already exist for the object, but cannot create a brand-new `LayerRegion` for a filament slot that never appeared anywhere on that object. For unpainted slots, either paint a tiny dot with that slot or use the native C++ feature PR.
