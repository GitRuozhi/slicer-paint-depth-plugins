"""Shared bilingual (ZH/EN) HTML configuration panel generator."""

from __future__ import annotations

import json
from typing import Any

from .config import DEFAULTS

_CONFIG_UI_TEMPLATE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  :root { color-scheme: light dark; }
  body {
    margin: 0; padding: 14px 16px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: 13px;
    color: var(--orca-fg, #e6e6e6);
    background: var(--orca-bg, #222);
  }
  h3 { margin: 0 0 4px; font-size: 15px; }
  .sub { margin: 0 0 12px; font-size: 12px; color: var(--orca-muted, #9aa0a6); line-height: 1.45; }
  .presets { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
  .chip {
    padding: 4px 10px; border-radius: 12px; cursor: pointer; font-size: 12px;
    border: 1px solid var(--orca-border, #555);
    background: var(--orca-surface, #2d2d2d);
    color: var(--orca-fg, #e6e6e6);
  }
  .chip:hover { border-color: var(--orca-accent, #00ae42); }
  .row {
    display: grid; grid-template-columns: 185px 1fr 74px;
    align-items: center; gap: 10px; margin-bottom: 10px;
  }
  .row label { font-weight: 500; }
  .hint {
    grid-column: 1 / -1; margin: -6px 0 6px;
    font-size: 11px; color: var(--orca-muted, #9aa0a6); line-height: 1.35;
  }
  input[type="number"], input[type="range"], textarea {
    box-sizing: border-box;
    background: var(--orca-input-bg, #1c1c1c);
    color: var(--orca-fg, #e6e6e6);
    border: 1px solid var(--orca-border, #555);
    border-radius: 4px; padding: 4px 6px; font-size: 12.5px;
  }
  input[type="range"] { padding: 0; border: none; background: transparent; }
  textarea { width: 100%; min-height: 58px; font-family: Consolas, monospace; font-size: 11.5px; }
  .check-row { display: flex; align-items: center; gap: 8px; margin: 8px 0 10px; }
  .actions {
    display: flex; align-items: center; gap: 8px; margin-top: 14px;
    padding-top: 10px; border-top: 1px solid var(--orca-border, #444);
  }
  button.primary {
    background: var(--orca-accent, #00ae42); color: #fff; border: none;
    border-radius: 4px; padding: 6px 14px; font-weight: 600; cursor: pointer;
  }
  button.secondary {
    background: transparent; color: var(--orca-fg, #e6e6e6);
    border: 1px solid var(--orca-border, #555);
    border-radius: 4px; padding: 6px 12px; cursor: pointer;
  }
  #status { margin-left: auto; font-size: 12px; color: var(--orca-muted, #9aa0a6); }
</style>
</head>
<body>
  <h3>Paint Depth · 多色涂色深度</h3>
  <p class="sub">
    限制侧面涂色深入模型内部的径向深度，解决透明/半透明件渗色并节省涂色耗材。<br/>
    Limits side paint penetration with local adaptive thickness, dual-curve Z-smoothing (32-layer cap), and base filament override.
  </p>

  <div class="presets">
    <button type="button" class="chip" data-depth="15" data-walls="2" data-smooth="1">推荐通用 15% / Standard 15%</button>
    <button type="button" class="chip" data-depth="0" data-walls="2" data-smooth="1">透明/防渗色 0% / Translucent 0%</button>
    <button type="button" class="chip" data-depth="100" data-walls="2" data-smooth="1">关闭 100% / Disabled 100%</button>
  </div>

  <div class="row">
    <label for="n-depth">涂色深度 / Paint depth (%)</label>
    <input id="r-depth" type="range" min="0" max="100" step="1" />
    <input id="n-depth" type="number" min="0" max="100" step="1" />
    <div class="hint">100% = 原样关闭；推荐 &le;15%；半透明/透明耗材推荐直接 0%。</div>
  </div>

  <div class="row">
    <label for="n-walls">最小墙壁层数 / Min wall lines</label>
    <input id="r-walls" type="range" min="2" max="20" step="2" />
    <input id="n-walls" type="number" min="2" max="100" step="2" />
    <div class="hint">正偶数 &ge;2（2 = 1 圈闭合墙，4 = 2 圈闭合墙），自动随喷嘴/壁线宽换算。</div>
  </div>

  <div class="check-row">
    <input id="c-smooth" type="checkbox" />
    <label for="c-smooth">涂色平滑层间过渡 / Smooth paint depth transition（32 层封顶双曲线平滑）</label>
  </div>

  <div class="row">
    <label for="n-base">指定基色槽 / Base filament</label>
    <input id="r-base" type="range" min="0" max="16" step="1" />
    <input id="n-base" type="number" min="0" max="64" step="1" />
    <div class="hint">0 = 跟随对象默认耗材；k &ge; 1 = 强制使用第 k 号耗材作内芯（需该耗材已在对象上出现过，可拯救默认黑+表面涂肤色的手办模型）。</div>
  </div>

  <div style="margin-top: 8px;">
    <label for="t-overrides" style="display:block; font-weight:500; margin-bottom:4px;">单对象覆写 / Per-object overrides（可选 / optional）</label>
    <textarea id="t-overrides" placeholder="每行一条，例如 / One per line, e.g.:&#10;Head_100pct: depth=100&#10;Body_0pct: depth=0, walls=2, smooth=1, base=2"></textarea>
  </div>

  <div class="actions">
    <button type="button" id="save" class="primary">保存 / Save</button>
    <button type="button" id="restore" class="secondary">恢复默认 / Restore defaults</button>
    <span id="status"></span>
  </div>

<script>
(function () {
  var DEFAULTS = __PLUGIN_DEFAULTS__;
  var host = window.__HOST_BRIDGE__ || null;
  var context = (host && host.getContext) ? host.getContext() : {};

  function el(id) { return document.getElementById(id); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function evenWalls(v) { v = clamp(Math.round(v), 2, 100); return (v % 2) ? v + 1 : v; }

  function load(cfg) {
    var c = Object.assign({}, DEFAULTS, cfg || {});
    var d = clamp(Number(c.depth_percent), 0, 100);
    var w = evenWalls(Number(c.min_walls));
    var b = clamp(Math.round(Number(c.base_filament)), 0, 64);
    el("n-depth").value = d; el("r-depth").value = d;
    el("n-walls").value = w; el("r-walls").value = clamp(w, 2, 20);
    el("c-smooth").checked = !!c.smooth_transition;
    el("n-base").value = b; el("r-base").value = clamp(b, 0, 16);
    el("t-overrides").value = c.object_overrides || "";
    var ro = !!context.readOnly;
    ["n-depth","r-depth","n-walls","r-walls","c-smooth","n-base","r-base","t-overrides","save"].forEach(function (id) {
      el(id).disabled = ro;
    });
    var restore = el("restore");
    var isPreset = context.scope === "preset";
    restore.textContent = isPreset ? "使用全局设置 / Use global" : "恢复默认 / Restore defaults";
    restore.disabled = ro || (isPreset && !context.hasPresetOverride);
  }

  function readForm() {
    return {
      depth_percent: clamp(Number(el("n-depth").value) || 0, 0, 100),
      min_walls: evenWalls(Number(el("n-walls").value) || 2),
      smooth_transition: !!el("c-smooth").checked,
      base_filament: clamp(Math.round(Number(el("n-base").value) || 0), 0, 64),
      object_overrides: el("t-overrides").value || ""
    };
  }

  el("r-depth").addEventListener("input", function () { el("n-depth").value = this.value; });
  el("n-depth").addEventListener("input", function () { el("r-depth").value = clamp(Number(this.value) || 0, 0, 100); });
  el("r-walls").addEventListener("input", function () { el("n-walls").value = this.value; });
  el("n-walls").addEventListener("change", function () {
    var w = evenWalls(Number(this.value) || 2);
    this.value = w; el("r-walls").value = clamp(w, 2, 20);
  });
  el("r-base").addEventListener("input", function () { el("n-base").value = this.value; });
  el("n-base").addEventListener("input", function () { el("r-base").value = clamp(Number(this.value) || 0, 0, 16); });

  document.querySelectorAll(".chip").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (context.readOnly) return;
      el("n-depth").value = btn.dataset.depth;
      el("r-depth").value = btn.dataset.depth;
      el("n-walls").value = btn.dataset.walls;
      el("r-walls").value = btn.dataset.walls;
      el("c-smooth").checked = btn.dataset.smooth === "1";
    });
  });

  el("save").addEventListener("click", function () {
    if (host && host.saveConfig) host.saveConfig(readForm());
  });
  el("restore").addEventListener("click", function () {
    if (host && host.restoreDefaults) host.restoreDefaults();
  });

  load((host && host.getConfig) ? host.getConfig() : DEFAULTS);
  if (host && host.onConfig) {
    var first = true;
    host.onConfig(function (cfg) {
      if (first) { first = false; return; }
      if (host.getContext) context = host.getContext();
      load(cfg);
      el("status").textContent = "已保存 / Saved";
    });
  }
})();
</script>
</body>
</html>
"""


def render_config_ui(defaults: dict[str, Any] | None = None, host_bridge: str = "orca") -> str:
    """Render the embedded HTML config panel bound to `window.<host_bridge>`."""
    cfg = defaults if defaults is not None else DEFAULTS
    return (
        _CONFIG_UI_TEMPLATE
        .replace("__PLUGIN_DEFAULTS__", json.dumps(cfg))
        .replace("__HOST_BRIDGE__", host_bridge)
    )
