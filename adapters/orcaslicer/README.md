# OrcaSlicer Adapter (2.5.4+)

**Status:** Live & Verified ✅ (`v1.3.0`)

Hooks `orca.slicing.Step.posSlice` via OrcaSlicer 2.5.4+'s embedded Python 3.12 SDK and native C++ `ExPolygon` Clipper ops (zero external dependencies).

## Native PR (`v1.1`) vs Plugin (`v1.3.0`)
- **Native PRs (`OrcaSlicer#18651`, `BambuStudio#13867`, `PrusaSlicer#16580`)** target upstream merge and stay focused on the 4 core `v1.1` options — bundling per-filament controls natively deepens coupling with the painting system, widens the diff, and slows upstream review.
- **This Orca plugin** iterates independently without modifying slicer binaries, so **per-filament slot depth & min wall lines** is provided in the plugin first. Contact the author if you genuinely need a full standalone slicer build with it.

## Install & Setup

1. Subscribe on [Orca Cloud Plugin Hub](https://cloud.orcaslicer.com/app/plugins/plugin-hub/45c9ecf6-f3eb-41fb-9952-67cb531247f6), download `paint_depth.py` from [Releases](https://github.com/GitRuozhi/slicer-paint-depth-plugins/releases/latest), or build locally with `python tools/build_dist.py --target orcaslicer`.
2. Enable **`Paint Depth (Multi-Color)`** in **Plugins** (offline: **Install local plugin** → `paint_depth.py`).
3. Toggle **Advanced** mode → **Others → Slicing Pipeline Plugin** → select **`Paint Depth`**.
4. Open **Plugin Configuration** (auto ZH/EN & Light/Dark):
   - **Global options**: `Paint depth` (`15% / 0% / 100%`), `Paint minimum wall lines` (even `2–100`), `Smooth paint depth transition` (32-layer cap), `Paint base filament`, and **`Per-filament depth`** toggle.
   - **Per-filament slot table** (shown when toggled ON): Row 1 = gray read-only Global row; below = one row per loaded filament slot (color swatch, `Follow global`, `Paint depth %`, `Min wall lines`).
   - **Per-object table**: `Follow global`, `Depth`, `Walls`, `Smooth`, `Base`, plus **`By slot`** toggle revealing per-filament sub-rows (`Follow table`, `Paint depth %`, `Min wall lines`).

## Known Limitation vs Native C++ PR
`posSlice` can only rewrite existing `LayerRegion`s on an object and cannot create a brand-new `LayerRegion` for a filament slot absent from that object (paint a tiny dot with that slot or use the native C++ build).
