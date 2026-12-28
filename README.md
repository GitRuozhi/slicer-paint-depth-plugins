<p align="center">
  <img src="docs/icon.png" alt="Paint Depth Icon" width="128" />
</p>

# Slicer Paint Depth Plugins · 多色切片「涂色深度」全平台插件仓库

Slicer-agnostic plugin bringing **Multi-Color Paint Depth (`v1.3.0`)** to FFF slicers without custom builds: shared core (`core/`) + thin host adapters (`adapters/`) + zero-dependency single-file bundler (`tools/build_dist.py`).

📖 **Full Technical Guide（完整技术原理与实测对比）**：[English](https://gitruozhi.github.io/slicer-paint-depth-plugins/FullGuide-EN.html) · [中文](https://gitruozhi.github.io/slicer-paint-depth-plugins/FullGuide-ZH.html)

面向多款切片软件的「涂色深度」插件仓库。项目分两条线推进：
- **三端原生 PR 版（`v1.1`）**：向 OrcaSlicer / Bambu Studio / PrusaSlicer 3.0 提交官方源码 PR，聚焦核心 4 参数以利早日合入。
- **OrcaSlicer 插件版（`v1.3.0`，功能领先）**：免替换官方客户端、独立迭代，在完整对齐 `v1.1` 算法的基础上，先在插件中提供**按耗材槽位区分深度与最小墙数**（含单对象子行覆写）。

---

## Direct Downloads · 一键下载

| Slicer / 软件名 | Software / 软件 | Test Models / 模型 |
| :--- | :--- | :--- |
| Bambu Studio Portable (Windows x64) | [Download Software](https://github.com/GitRuozhi/BambuStudio/releases/latest/download/BambuStudio-Windows-x64-PaintDepth.zip) | [Download Models](https://github.com/GitRuozhi/BambuStudio/releases/latest/download/PaintDepth-TestModels-BambuStudio.zip) |
| OrcaSlicer Portable (Windows x64) | [Download Software](https://github.com/GitRuozhi/OrcaSlicer/releases/latest/download/OrcaSlicer-Windows-x64-PaintDepth.zip) | [Download Models](https://github.com/GitRuozhi/OrcaSlicer/releases/latest/download/PaintDepth-TestModels-OrcaSlicer.zip) |
| PrusaSlicer 3.0 Portable (Windows x64) | [Download Software](https://github.com/GitRuozhi/PrusaSlicer/releases/latest/download/PrusaSlicer-Windows-x64-PaintDepth.zip) | [Download Models](https://github.com/GitRuozhi/PrusaSlicer/releases/latest/download/PaintDepth-TestModels-PrusaSlicer.zip) |
| OrcaSlicer Official Plugin | [Download Software](https://github.com/GitRuozhi/slicer-paint-depth-plugins/releases/latest/download/paint_depth.py) | [Download Models](https://github.com/GitRuozhi/OrcaSlicer/releases/latest/download/PaintDepth-TestModels-OrcaSlicer.zip) |

---

## Why Provided in the Plugin First? · 为何「按耗材区分」先在插件中提供？

- **中文**：涂色深度涉及底层切片算法，原生 PR 一次性改动过大不仅会增加官方审查难度、拉长审查时间，加入按耗材区分还会加深与着色系统的耦合、加大修改范围。因此三端原生 PR 先保持精简的四项基础参数，按耗材区分先在插件中提供；如果实在需要带这项高级功能的完整软件，可以联系作者。
- **English**: Paint Depth touches core slicing algorithms; bundling per-filament controls into native PRs deepens coupling with the painting system, widens the diff, and lengthens upstream review. Native PRs therefore stay focused on the four core options while per-filament depth & min-walls is provided in the plugin first. Contact the author if you genuinely need a full standalone build with it.

---

## Slicer Support Matrix · 切片软件支持矩阵

| Slicer / 切片软件 | Plugin Status | Native PR (`v1.1`) & Notes |
| :--- | :--- | :--- |
| **OrcaSlicer 2.5.4+** | **Live · `v1.3.0` ✅** | [`adapters/orcaslicer`](adapters/orcaslicer/README.md) · 单文件 `paint_depth.py` · 按耗材区分深度 · PR [#18651](https://github.com/OrcaSlicer/OrcaSlicer/pull/18651) |
| **QIDI / Elegoo / Anycubic / Creality** | **Auto-Ready 🟡** | [`adapters/orca_derivatives`](adapters/orca_derivatives/README.md) · 同步 Orca 2.5+ 插件宿主后即兼容 |
| **PrusaSlicer 3.0+** | **API Gap ⏳** | [`adapters/prusaslicer`](adapters/prusaslicer/README.md) · Lua 5.4 暂未开放 `posSlice` · PR [#16580](https://github.com/prusa3d/PrusaSlicer/pull/16580) |
| **Bambu Studio** | **No SDK ⏳** | [`adapters/bambustudio`](adapters/bambustudio/README.md) · 暂无切片管线插件接口 · PR [#13867](https://github.com/bambulab/BambuStudio/pull/13867) |
| **UltiMaker Cura 5.x+** | **Exploring 🧭** | [`adapters/cura`](adapters/cura/README.md) · CuraEngine 后端插件调研中 |

Details: [`docs/slicer-api-tracker.md`](docs/slicer-api-tracker.md) · [`docs/architecture.md`](docs/architecture.md)

---

## Core Features · 核心能力

1. **消除透明/浅色渗色**：深度设 `0%`，涂色严格贴外墙，内部全归基色。
2. **节省高价涂色料**：常规设 `≤15%`，厚处按比例减料，细颈薄壁自动保底不断裂。
3. **双曲线 32 层平滑**：全涂色圆碗收口 + 侧壁/色界/台阶余弦 S 曲线，消除硬色阶。
4. **基色覆盖**：指定已有槽位作内芯，拯救「默认深色+外涂浅色」模型。
5. **按耗材区分深度与最小墙数（先在插件中提供）**：打开**「按耗材区分深度」**开关，按槽位独立设深度与最小墙数（如深色 `0% / 2 线` 防透黑、浅色 `0% / 6~8 线` 保遮盖、指定槽位 `100%` 原样保留）；单对象表也支持打开**「按耗材」**展开子行（`跟随前表` / 独立覆写）。

---

## Quick Start (OrcaSlicer 2.5.4+) · 快速使用

- **官方插件商店一键订阅（推荐）**：👉 **[Paint Depth (Multi-Color) on Orca Cloud Plugin Hub](https://cloud.orcaslicer.com/app/plugins/plugin-hub/45c9ecf6-f3eb-41fb-9952-67cb531247f6)**
- **离线单文件直装**：从 [GitHub Releases](https://github.com/GitRuozhi/slicer-paint-depth-plugins/releases/latest) 下载 `paint_depth.py` → Orca「插件 → 安装本地插件」。
- **源码打包**：`python tools/build_dist.py` → `dist/orcaslicer/{paint_depth.py, paint_depth_any.py, orcaslicer-paint-depth-v1.3.0.zip}`。

**启用**：激活插件 → 打开工艺栏**高级**开关 → **其他 → 切片流水线插件** 选 `Paint Depth` → 点 **插件配置**（全局 4 参数 + `按耗材区分深度` 耗材表 + 单对象表与按耗材子行，自动适配中英文与浅/深色主题）。

---

## Development & Testing · 开发与测试

```bash
python -m unittest discover -s tests -p "test_core_unit.py" -v
python tools/build_dist.py
python tests/test_orcaslicer_e2e.py --check-symbols
```

---

## Links · 相关链接

- [GitHub Download Bambu Studio Test Build](https://github.com/GitRuozhi/BambuStudio/releases/latest)
- [GitHub Download OrcaSlicer Test Build](https://github.com/GitRuozhi/OrcaSlicer/releases/latest)
- [GitHub Download PrusaSlicer Test Build](https://github.com/GitRuozhi/PrusaSlicer/releases/latest)
- [Open OrcaSlicer Official Plugin Hub to Install Plugin](https://cloud.orcaslicer.com/app/plugins/plugin-hub/45c9ecf6-f3eb-41fb-9952-67cb531247f6)
- [Baidu Netdisk - Full Tech Guide + Test Builds + Plugin - nygg](https://pan.baidu.com/s/16jGcou1FPMfTgefv2o-CQw?pwd=nygg)
- [Quark Netdisk - Full Tech Guide + Test Builds + Plugin - 36M5](https://pan.quark.cn/s/f0d5da9f2ce6?pwd=36M5)
- [Google Drive - Full Tech Guide + Test Builds + Plugin](https://drive.google.com/drive/folders/1k517fMmH_MpuBgY43pe7rr5drbTtdQOO?usp=sharing)
- [GitHub Upstream Feature Request Bambu Studio Issue #13866](https://github.com/bambulab/BambuStudio/issues/13866)
- [GitHub Upstream Pull Request Bambu Studio PR #13867](https://github.com/bambulab/BambuStudio/pull/13867)
- [GitHub Upstream Feature Request OrcaSlicer Issue #18649](https://github.com/OrcaSlicer/OrcaSlicer/issues/18649)
- [GitHub Upstream Pull Request OrcaSlicer PR #18651](https://github.com/OrcaSlicer/OrcaSlicer/pull/18651)
- [GitHub Upstream Discussion PrusaSlicer Discussion #16579](https://github.com/prusa3d/PrusaSlicer/discussions/16579)
- [GitHub Upstream Pull Request PrusaSlicer PR #16580](https://github.com/prusa3d/PrusaSlicer/pull/16580)
- [GitHub Open-Source Repo Orca Plugin](https://github.com/GitRuozhi/slicer-paint-depth-plugins)
- [GitHub Full Tech Guide Chinese](https://gitruozhi.github.io/slicer-paint-depth-plugins/FullGuide-ZH.html)
- [GitHub Full Tech Guide English](https://gitruozhi.github.io/slicer-paint-depth-plugins/FullGuide-EN.html)
- [Bilibili Article cv54543508](https://www.bilibili.com/opus/1285420365286211590)
