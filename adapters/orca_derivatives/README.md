# OrcaSlicer Derivatives Adapter (QIDI Studio / Elegoo Slicer / Anycubic Slicer Next / Creality Print)

**Status:** Auto-Compatible Once Upstream OrcaSlicer 2.5+ Plugin SDK Is Merged 🟡

Several vendor slicers are downstream forks of OrcaSlicer:

| Slicer | Upstream Base | Expected Compatibility Path |
| :--- | :--- | :--- |
| **QIDI Studio** | OrcaSlicer | Drops in `dist/orcaslicer/paint_depth.py` directly once the fork rebases onto OrcaSlicer 2.5+ with `SlicingPipelineCapabilityBase`. |
| **Elegoo Slicer** | OrcaSlicer | Same as above. |
| **Anycubic Slicer Next** | OrcaSlicer | Same as above (check if the Python module namespace stays `orca` or is renamed). |
| **Creality Print** | OrcaSlicer / Bambu Studio | Monitor whether the `orca.slicing` Python host is exposed in future releases. |

## Adding a Derivative Shim
If a derivative renames only the host module (e.g., `import qidi as orca`) or HTML bridge (`window.qidi`), add a thin adapter directory under `adapters/<slicer>/` that reuses `core/paint_depth_core/` and overrides only the host import + `render_config_ui(..., host_bridge="...")`, then register a target in `tools/build_dist.py`.
