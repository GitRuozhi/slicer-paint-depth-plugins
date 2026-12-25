<p align="center">
  <img src="docs/icon.png" alt="Paint Depth Icon" width="128" />
</p>

# Slicer Paint Depth Plugins · 多色切片「涂色深度」全平台插件仓库

A slicer-agnostic plugin repository bringing **Multi-Color Paint Depth (V6)** — local adaptive interior thickness, dynamic even wall-line floor, dual-curve Z-axis smoothing (32-layer cap), top/bottom penetration layer protection & inner-corner beveling, and explicit base filament override — to 3D printing slicers **without compiling custom slicer binaries**.

面向**所有切片软件**设计的多色表面涂色深度（Paint Depth）插件统一仓库：采用 **共享算法核心（`core/`）+ 切片软件薄适配层（`adapters/`）+ 零依赖单文件打包（`tools/build_dist.py`）** 架构。当前原生支持 OrcaSlicer 2.5.4+，同时为 Orca 衍生版、PrusaSlicer 3.0+、Bambu Studio、Cura 等切片软件预留标准适配接口与上游 API 跟踪——**今天暂未开放切片管线钩子的软件，只要未来 API 就绪即可直接复用核心引擎接入**。

---

## Slicer Support Matrix · 切片软件支持矩阵

| Slicer / 切片软件 | Plugin Status | Required Hook / 关键能力 | Adapter & Notes |
| :--- | :--- | :--- | :--- |
| **OrcaSlicer 2.5.4+** | **Live & Verified ✅** | Python `SlicingPipelineCapabilityBase` (`Step.posSlice`) + C++ `ExPolygon` Clipper | [`adapters/orcaslicer`](adapters/orcaslicer/README.md) — single-file `paint_depth.py` · Native PR [#18651](https://github.com/OrcaSlicer/OrcaSlicer/pull/18651) |
| **QIDI Studio / Elegoo Slicer / Anycubic Slicer Next / Creality Print** | **Auto-Ready on Upstream 2.5+ Sync 🟡** | Inherits OrcaSlicer 2.5+ Python plugin host once upstream is merged | [`adapters/orca_derivatives`](adapters/orca_derivatives/README.md) |
| **PrusaSlicer 3.0+** | **Watching (API Gap) ⏳** | Lua 5.4 plugin API currently exposes only `project.plugin` + `printmodes` (no `posSlice` / `LayerRegion` hook yet) | [`adapters/prusaslicer`](adapters/prusaslicer/README.md) · Native PR [#16580](https://github.com/prusa3d/PrusaSlicer/pull/16580) |
| **Bambu Studio** | **Watching (No SDK) ⏳** | Only closed network/camera plugins; no slicing-pipeline SDK yet | [`adapters/bambustudio`](adapters/bambustudio/README.md) · Native PR [#13867](https://github.com/bambulab/BambuStudio/pull/13867) |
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

### Option A: Subscribe from Official Orca Cloud Plugin Hub (Easiest / 官方商店一键订阅)

👉 **[Paint Depth (Multi-Color) on Orca Cloud Plugin Hub](https://cloud.orcaslicer.com/app/plugins/plugin-hub/45c9ecf6-f3eb-41fb-9952-67cb531247f6)**

Open the link (or search `Paint Depth` inside OrcaSlicer's Plugin Hub) and click **Subscribe** — OrcaSlicer syncs and updates it automatically.

### Option B: Download Prebuilt Single-File Plugin / 离线单文件直装

Download `paint_depth.py` directly from [GitHub Releases](https://github.com/GitRuozhi/slicer-paint-depth-plugins/releases) (zero external dependencies) and install via **Plugins → Install local plugin**.

### Option C: Build From Source / 从源码打包

```bash
python tools/build_dist.py
# Generated artifacts:
#   dist/orcaslicer/paint_depth.py
#   dist/orcaslicer/paint_depth_any.py
#   dist/orcaslicer/orcaslicer-paint-depth-v1.0.0.zip
```

### Enable & Use in OrcaSlicer 2.5.4+ / 启用步骤

1. Enable **`Paint Depth (Multi-Color)`** in **Plugins（插件）**.
2. Turn on **Advanced** mode（开启左侧 `工艺` 旁边的**高级**开关）, go to **Others（其他）→ Slicing Pipeline Plugin（切片流水线插件）**, and select **`Paint Depth`**.
3. Click **Plugin Configuration（插件配置）** to configure:
   - Minimalist 4-option global panel (`Paint depth`, `Paint minimum wall lines`, `Smooth paint depth transition`, `Paint base filament` with live color swatches; dependent options auto-hide at `100%`).
   - Direct per-object list below showing every object on the plate — edit any value on an object row to override it directly, or click `↺` to follow global again.
   - Auto-matches OrcaSlicer UI language (ZH / EN) and Light / Dark themes.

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
