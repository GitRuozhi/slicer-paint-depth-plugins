# UltiMaker Cura Adapter

**Status:** Exploring / Planned 🧭

## API Assessment
UltiMaker Cura runs on the Python-based **Uranium** plugin framework (supports `Extension`, `Tool`, `MeshWriter`, and post-processing G-code scripts), with `CuraEngine` running as a separate C++ process connected via Protobuf (`libArcus`).

## Current Architectural Gap
- Cura does not currently provide a facet-level multi-color paint-on brush + `apply_mm_segmentation()` stage inside Python; multi-extruder prints are modeled as separate meshes per extruder.
- However, CuraEngine's plugin/gRPC-style backend hooks (introduced in Cura 5.x for engine plugins) open a future path to intercept 2D layer polygons (`SliceLayerPart`) via an engine plugin adapter connecting to `core/paint_depth_core/`.

## Roadmap
- Track CuraEngine backend plugin polygon-modification hooks for multi-extruder overlapping/painted shells.
- If a clean `SliceLayerPart` hook stabilizes, implement `adapters/cura/` backed by `pyclipper` + `core/paint_depth_core/`.
