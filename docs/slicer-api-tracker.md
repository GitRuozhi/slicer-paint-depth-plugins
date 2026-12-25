# Slicer Plugin API Capability Tracker

This document tracks the exact technical requirements needed to run **Paint Depth** as a plugin (without maintaining a custom slicer fork) across major FFF slicers.

## Minimum Required Host Capabilities
To implement Paint Depth cleanly as an in-process plugin, a slicer must expose:
1. **Post-segmentation pipeline hook**: fires after multi-material painting segmentation (`apply_mm_segmentation()` / `posSlice`) and **before** perimeter/infill/wipe-tower generation.
2. **LayerRegion 2D polygon read/write**: read per-layer merged islands (`lslices`) and per-extruder `LayerRegion` slices, and write modified polygons back into each `LayerRegion`.
3. **2D boolean & offset geometry**: native Clipper bindings (preferred for speed) or polygon ring import/export (compatible with `pyclipper`).
4. **Configuration & persistence**: per-plugin or per-process settings UI + JSON/preset storage.

---

## Per-Slicer Technical Audit (Updated 2026-12)

### 1. OrcaSlicer (`2.5.4+`) — **SUPPORTED ✅**
- **Runtime**: Embedded Python 3.12 (`pybind11`).
- **Hook**: `orca.slicing.SlicingPipelineCapabilityBase` at `orca.slicing.Step.posSlice`.
- **Geometry**: Native C++ `orca.host.ExPolygon` (`offset`, `union_ex`, `diff_ex`, `intersection_ex`).
- **UI**: Embedded HTML WebView (`has_config_ui` / `get_config_ui` with `window.orca` JS bridge + `--orca-*` theme variables).
- **Verified**: All 20 used symbols verified present in official OrcaSlicer 2.5.4 `OrcaSlicer.dll`; end-to-end A/B slice matches native C++ V6 swap count (`544`) and base-filament mass gain (`+126.0%`).
- **Remaining gap**: Cannot dynamically create a new `LayerRegion` for a filament slot that does not already exist on the object.

### 2. OrcaSlicer Derivatives — **WATCHING FOR 2.5+ REBASE 🟡**
- **QIDI Studio**, **Elegoo Slicer**, **Anycubic Slicer Next**, **Creality Print**.
- All share the OrcaSlicer/BambuStudio lineage. As each vendor rebases onto OrcaSlicer 2.5+ and ships the Python plugin manager, `dist/orcaslicer/paint_depth.py` will work directly (or via a thin namespace shim if the host module is renamed).

### 3. PrusaSlicer (`3.0.0-beta1` / `master`) — **API GAP ⏳**
- **Runtime**: Sandboxed Lua 5.4 (`sol2`, `src/slic3r-biz-lua`).
- **Currently exposed (`doc/Plugin_API.md`, `ProjectApi.hpp`, `PrintModePlugins.hpp`)**:
  - `project.plugin`: scene object creation/modification.
  - `printmodes`: declarative preset/print-mode definitions.
- **Missing**: No slicing pipeline step callback, no `PrintObject`/`Layer`/`LayerRegion` access, no Clipper 2D bindings in Lua.
- **Action**: Track upstream Lua API expansion with [`adapters/prusaslicer/capability_probe.lua`](../adapters/prusaslicer/capability_probe.lua); native C++20 V6 PR is already prepared and unit-tested.

### 4. Bambu Studio — **NO SLICING SDK ⏳**
- **Runtime**: Only closed native C/C++ network & camera plugins (`libbambu_networking`, `bambu_source`).
- **Missing**: No Python/Lua/WASM slicing-pipeline hook. Out-of-process tools (e.g., `.3mf` surface paint editors) can only modify surface facet painting before slicing, not interior layer core depth.
- **Action**: Watch for adoption of OrcaSlicer 2.5+ plugin architecture; native C++ V6 Draft PR is live upstream.

### 5. UltiMaker Cura (`5.x+`) — **EXPLORING 🧭**
- **Runtime**: Python Uranium UI plugins + CuraEngine C++ backend plugins (Protobuf / gRPC).
- **Gap**: Cura lacks a facet-level paint-on brush segmentation stage; multi-extruder models are composed of distinct meshes. Future CuraEngine polygon-stage plugins could still leverage `core/paint_depth_core/` for shell-depth limiting on multi-extruder assemblies.

### 6. SuperSlicer — **NO SLICING SDK ⏳**
- No embedded scripting pipeline hook; only post-processing G-code scripts (too late to rewrite `LayerRegion`s before perimeter/wipe-tower generation).
