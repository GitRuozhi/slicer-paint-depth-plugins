# PrusaSlicer Adapter (3.0+)

**Status:** Watching — Blocked by Upstream Plugin API ⏳

## Why Not Yet Possible as a Plugin
Auditing PrusaSlicer 3.0 (`master`, `3.0.0-beta1` — `doc/Plugin_API.md`, `ProjectApi.hpp`, `PrintModePlugins.hpp`) shows that the current sandboxed Lua 5.4 plugin system only exposes:
- `project.plugin` (adding/transforming 3D scene objects)
- `printmodes` (preset / print-mode definitions)

It does **not** yet expose:
- A slicing pipeline hook after `apply_mm_segmentation()` (`posSlice`)
- Read/write access to per-layer `LayerRegion` 2D slices (`ExPolygons`)

## What Needs to Land Upstream to Unlock This Adapter
Once PrusaSlicer exposes a `posSlice` / post-segmentation hook (either in Lua or Python) providing:
1. Per-layer `slice_z`, `height`, `lslices` (`ExPolygons`), and per-extruder `LayerRegion` slices
2. 2D Clipper boolean/offset bindings (or exportable contour/hole rings)
3. Write-back + `layer.make_slices()` refresh

we will implement `adapters/prusaslicer/` directly against `core/paint_depth_core/` (or a Lua port mirroring `core/paint_depth_core/`).

## Available Today
- Native C++20 V6 implementation is open upstream: Feature Request [#16579](https://github.com/prusa3d/PrusaSlicer/discussions/16579) · Draft PR [#16580](https://github.com/prusa3d/PrusaSlicer/pull/16580) · [Windows x64 portable build (`paint-depth-v1.0`)](https://github.com/GitRuozhi/PrusaSlicer/releases/tag/paint-depth-v1.0).
- See [`capability_probe.lua`](capability_probe.lua) for a quick runtime check against future PrusaSlicer releases.
