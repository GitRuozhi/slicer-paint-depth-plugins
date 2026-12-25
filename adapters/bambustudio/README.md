# Bambu Studio Adapter

**Status:** Watching — No Slicing Plugin SDK ⏳

## Why Not Yet Possible as a Plugin
- Bambu Studio's built-in plugin mechanism is restricted to closed native dynamic libraries for printer networking (`libbambu_networking`) and camera streaming (`bambu_source`).
- There is currently no Python/Lua/WASM slicing-pipeline hook capable of reading or rewriting per-layer `LayerRegion` 2D polygons after `apply_mm_segmentation()`.
- Out-of-process `.3mf` companions can only mutate surface triangle painting (`paint_color`) before slicing — they cannot control radial interior paint depth inside solid layers without modifying the slicing kernel.

## What Needs to Land Upstream to Unlock This Adapter
If Bambu Studio adopts OrcaSlicer 2.5+'s `SlicingPipeline` Python plugin SDK (or introduces its own post-`posSlice` plugin API), `adapters/bambustudio/` can immediately wrap `core/paint_depth_core/` with minimal adapter code.

## Available Today
- Native C++ V6 implementation is open upstream: Feature Request [#13866](https://github.com/bambulab/BambuStudio/issues/13866) · Draft PR [#13867](https://github.com/bambulab/BambuStudio/pull/13867) · [Windows x64 portable build (`paint-depth-v1.0`)](https://github.com/GitRuozhi/BambuStudio/releases/tag/paint-depth-v1.0).
