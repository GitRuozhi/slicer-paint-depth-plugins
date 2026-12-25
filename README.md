# Slicer Paint Depth Plugins · 多色切片「涂色深度」全平台插件仓库

A slicer-agnostic plugin repository bringing **Multi-Color Paint Depth (V6)** — local adaptive interior thickness, dynamic even wall-line floor, dual-curve Z-axis smoothing (32-layer cap), top/bottom penetration layer protection & inner-corner beveling, and explicit base filament override — to 3D printing slicers **without compiling custom slicer binaries**.

面向**所有切片软件**设计的多色表面涂色深度（Paint Depth）插件统一仓库：采用 **共享算法核心（`core/`）+ 切片软件薄适配层（`adapters/`）+ 零依赖单文件打包（`tools/build_dist.py`）** 架构。当前原生支持 OrcaSlicer 2.5.4+，同时为 Orca 衍生版、PrusaSlicer 3.0+、Bambu Studio、Cura 等切片软件预留标准适配接口与上游 API 跟踪——**今天暂未开放切片管线钩子的软件，只要未来 API 就绪即可直接复用核心引擎接入**。

---

## Slicer Support Matrix · 切片软件支持矩阵

| Slicer / 切片软件 | Plugin Status | Required Hook / 关键能力 | Adapter & Notes |
| :--- | :--- | :--- | :--- |
| **OrcaSlicer 2.5.4+** | **Live & Verified ✅** | Python `SlicingPipelineCapabilityBase` (`Step.posSlice`) + C++ `ExPolygon` Clipper | [`adapters/orcaslicer`](adapters/orcaslicer/README.md) — builds into single-file `dist/orcaslicer/paint_depth.py` |
| **QIDI Studio / Elegoo Slicer / Anycubic Slicer Next / Creality Print** | **Auto-Ready on Upstream 2.5+ Sync 🟡** | Inherits OrcaSlicer 2.5+ Python plugin host once upstream is merged | [`adapters/orca_derivatives`](adapters/orca_derivatives/README.md) |
| **PrusaSlicer 3.0+** | **Watching (API Gap) ⏳** | Lua 5.4 plugin API currently exposes only `project.plugin` + `printmodes` (no `posSlice` / `LayerRegion` hook yet) | [`adapters/prusaslicer`](adapters/prusaslicer/README.md) (+ native C++ PR available) |
| **Bambu Studio** | **Watching (No SDK) ⏳** | Only closed network/camera plugins; no slicing-pipeline SDK yet | [`adapters/bambustudio`](adapters/bambustudio/README.md) (+ native C++ PR available) |
| **UltiMaker Cura 5.x+** | **Exploring 🧭** | Uranium Python + CuraEngine backend plugin hooks (different multi-extruder model vs facet painting) | [`adapters/cura`](adapters/cura/README.md) |

See [`docs/slicer-api-tracker.md`](docs/slicer-api-tracker.md) for detailed technical capability tracking across all slicers.

---

## What Paint Depth Solves · 核心价值

1. **Eliminates dark bleed-through in translucent/transparent prints（解决透明/半透明件渗色发黑）**: Set Paint depth to `0%` so side paint stays strictly at the minimum outer wall lines while the entire interior remains clean base filament.
2. **Saves colored accent filament（大幅节省特种/昂贵涂色料）**: Set Paint depth to `<= 15%` — thick cross-sections cut proportionally while thin necks, wrists, and ring walls stay protected via multiscale local adaptive thickness.
3. **Smooth internal Z transitions（双曲线 32 层封顶平滑）**: Quarter-ellipse bowl for full-paint termination + $C^1$ cosine S-curve for side-wall seams, multi-color seams, and penetration bevels — zero harsh horizontal shelves or hollow air pockets.
4. **Rescues dark-default painted `.3mf` models（拯救默认深色+表面涂浅色模型）**: Override **Base filament** to any existing slot on the object (e.g. skin tone) instead of letting dark default filament bleed through light painted shells.

---

## Quick Start (OrcaSlicer 2.5.4+) · 快速使用

```bash
# 1. Build zero-dependency single-file plugin + zip bundle
python tools/build_dist.py

# 2. Generated artifacts:
#    dist/orcaslicer/paint_depth.py
#    dist/orcaslicer/orcaslicer-paint-depth-v1.0.0.zip
```

Then in **OrcaSlicer 2.5.4+**:
1. **Plugins → Install local plugin** → select `dist/orcaslicer/paint_depth.py` and enable it.
2. Turn on **Advanced** mode (`工艺 → 高级` toggle), go to **Others → Slicing Pipeline Plugin**, and select **`Paint Depth`**.
3. Click **Plugin Configuration** (or the **Config** tab in the Plugins dialog) to tune global settings (`15%` general / `0%` translucent), base filament dropdown with live color swatches, and the **per-object table** (check `单独` on any plate object to give it its own depth, wall lines, smoothing, and base filament).

---

## Repository Structure · 仓库架构

```text
slicer-paint-depth-plugins/
├── core/paint_depth_core/     # Slicer-agnostic V6 algorithm, config, GeometryBackend protocol, HTML UI
├── adapters/
│   ├── orcaslicer/            # ✅ OrcaSlicer 2.5.4+ live adapter
│   ├── orca_derivatives/      # 🟡 QIDI / Elegoo / Anycubic / Creality tracking & shim guide
│   ├── prusaslicer/           # ⏳ PrusaSlicer 3.0 Lua capability probe & adapter spec
│   ├── bambustudio/           # ⏳ Bambu Studio status & native PR reference
│   └── cura/                  # 🧭 CuraEngine backend plugin exploration
├── tools/build_dist.py        # Bundles core + adapter into zero-dependency single-file dist/
├── tests/                     # Pure-Python core unit tests + OrcaSlicer symbol/e2e verification
└── docs/                      # Architecture contract & living Slicer API tracker
```

See [`docs/architecture.md`](docs/architecture.md) for how to implement a new slicer adapter in ~100 lines of code.

---

## Development & Testing · 开发与测试

```bash
# Run pure-Python core + bundler tests (no slicer installation required)
python -m unittest discover -s tests -p "test_core_unit.py" -v

# Build distribution bundles
python tools/build_dist.py

# Verify OrcaSlicer 2.5.4+ DLL symbol compatibility (and optional live MCP A/B slice)
python tests/test_orcaslicer_e2e.py --check-symbols
```
