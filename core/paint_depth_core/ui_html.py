"""Shared bilingual (ZH/EN) HTML configuration panel generator.

Follows OrcaSlicer's WebViewHostDialog theme contract:
  - Injected variables: --orca-bg, --orca-fg, --orca-muted, --orca-border,
    --orca-accent, --orca-accent-fg, --orca-font
  - Authoritative theme attribute: :root[data-orca-theme="light" | "dark"]

Supports both global settings and an interactive per-object override table
populated dynamically from the active slicer scene (`plate_objects` + `filaments`).
"""

from __future__ import annotations

import json
from typing import Any

from .config import DEFAULTS

_CONFIG_UI_TEMPLATE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  :root {
    --bg: var(--orca-bg, #ffffff);
    --fg: var(--orca-fg, #1f2328);
    --muted: var(--orca-muted, #57606a);
    --accent: var(--orca-accent, #009688);
    --accent-fg: var(--orca-accent-fg, #ffffff);
    --font: var(--orca-font, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);

    /* Light-mode surface tokens (overridden in [data-orca-theme="dark"]) */
    --surface: #f4f6f8;
    --surface-hover: #e8edf2;
    --card-bg: #fafbfc;
    --input-bg: #ffffff;
    --border-ui: #d0d7de;
    --border-soft: #e2e8ef;
    --badge-bg: rgba(0, 150, 136, 0.12);
    --badge-fg: #00796b;
    --row-active-bg: rgba(0, 150, 136, 0.06);
  }

  :root[data-orca-theme="dark"] {
    --bg: var(--orca-bg, #22252a);
    --fg: var(--orca-fg, #e6edf3);
    --muted: var(--orca-muted, #9aa4b0);
    --accent: var(--orca-accent, #00a896);
    --accent-fg: var(--orca-accent-fg, #ffffff);

    --surface: #2d333b;
    --surface-hover: #373e47;
    --card-bg: #262b32;
    --input-bg: #1c2128;
    --border-ui: #444c56;
    --border-soft: #363d47;
    --badge-bg: rgba(0, 168, 150, 0.18);
    --badge-fg: #5eead4;
    --row-active-bg: rgba(0, 168, 150, 0.10);
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    padding: 14px 16px 18px;
    font-family: var(--font);
    font-size: 13px;
    color: var(--fg);
    background: var(--bg);
    line-height: 1.45;
  }

  h3 { margin: 0 0 4px; font-size: 15px; font-weight: 600; color: var(--fg); }
  .sub { margin: 0 0 12px; font-size: 12px; color: var(--muted); }

  .section-title {
    margin: 14px 0 6px;
    font-size: 12.5px;
    font-weight: 600;
    color: var(--fg);
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .presets { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
  .chip {
    padding: 5px 11px;
    border-radius: 14px;
    cursor: pointer;
    font-size: 12px;
    font-weight: 500;
    border: 1px solid var(--border-ui);
    background: var(--surface);
    color: var(--fg);
    transition: background 0.12s, border-color 0.12s;
  }
  .chip:hover { background: var(--surface-hover); border-color: var(--accent); }
  .chip.active { background: var(--accent); color: var(--accent-fg); border-color: var(--accent); }

  .row {
    display: grid;
    grid-template-columns: 185px 1fr 78px;
    align-items: center;
    gap: 10px;
    margin-bottom: 10px;
  }
  .row label { font-weight: 500; color: var(--fg); }
  .row-base {
    display: grid;
    grid-template-columns: 185px 1fr;
    align-items: center;
    gap: 10px;
    margin-bottom: 10px;
  }
  .row-base label { font-weight: 500; color: var(--fg); }
  .hint {
    grid-column: 1 / -1;
    margin: -6px 0 4px;
    font-size: 11.5px;
    color: var(--muted);
    line-height: 1.38;
  }

  input[type="number"], select, textarea {
    background: var(--input-bg);
    color: var(--fg);
    border: 1px solid var(--border-ui);
    border-radius: 5px;
    padding: 4px 7px;
    font-size: 12.5px;
    font-family: inherit;
  }
  input[type="number"]:focus, select:focus, textarea:focus {
    outline: none;
    border-color: var(--accent);
  }
  input[type="range"] {
    padding: 0;
    margin: 0;
    border: none;
    background: transparent;
    accent-color: var(--accent);
  }
  input[type="checkbox"] {
    accent-color: var(--accent);
    width: 15px;
    height: 15px;
    margin: 0;
    cursor: pointer;
  }
  textarea {
    width: 100%;
    min-height: 62px;
    font-family: Consolas, "Courier New", monospace;
    font-size: 11.5px;
    resize: vertical;
  }

  .check-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 8px 0 12px;
  }
  .check-row label { cursor: pointer; font-weight: 500; color: var(--fg); }

  .base-picker {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .base-picker select { flex: 1; max-width: 260px; }
  .swatch {
    display: inline-block;
    width: 13px;
    height: 13px;
    border-radius: 50%;
    border: 1px solid var(--border-ui);
    flex-shrink: 0;
    background: transparent;
  }
  .swatch.follow {
    background: linear-gradient(135deg, #d0d7de 50%, transparent 50%);
  }

  /* Per-object table */
  .obj-card {
    border: 1px solid var(--border-ui);
    border-radius: 6px;
    background: var(--card-bg);
    overflow: hidden;
    margin-bottom: 10px;
  }
  .obj-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
  }
  .obj-table th {
    text-align: left;
    padding: 6px 8px;
    font-weight: 600;
    font-size: 11.5px;
    color: var(--muted);
    background: var(--surface);
    border-bottom: 1px solid var(--border-soft);
    white-space: nowrap;
  }
  .obj-table td {
    padding: 6px 8px;
    border-bottom: 1px solid var(--border-soft);
    vertical-align: middle;
  }
  .obj-table tr:last-child td { border-bottom: none; }
  .obj-table tr.override-on { background: var(--row-active-bg); }
  .obj-table tr.override-off td.ctrl { opacity: 0.45; }

  .obj-name-cell {
    display: flex;
    align-items: center;
    gap: 6px;
    max-width: 210px;
  }
  .obj-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 500;
    color: var(--fg);
  }
  .badge {
    font-size: 10.5px;
    padding: 1px 5px;
    border-radius: 9px;
    background: var(--badge-bg);
    color: var(--badge-fg);
    white-space: nowrap;
    flex-shrink: 0;
  }
  .obj-table input[type="number"] { width: 58px; padding: 3px 5px; font-size: 12px; }
  .obj-table select { padding: 3px 5px; font-size: 12px; max-width: 125px; }
  .empty-objs {
    padding: 10px 12px;
    font-size: 12px;
    color: var(--muted);
  }

  details.adv {
    margin-top: 8px;
    border: 1px solid var(--border-soft);
    border-radius: 5px;
    padding: 6px 10px;
    background: var(--card-bg);
  }
  details.adv summary {
    cursor: pointer;
    font-size: 12px;
    font-weight: 500;
    color: var(--muted);
    user-select: none;
  }
  details.adv[open] summary { margin-bottom: 6px; color: var(--fg); }

  .actions {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 14px;
    padding-top: 10px;
    border-top: 1px solid var(--border-soft);
  }
  button.primary {
    background: var(--accent);
    color: var(--accent-fg);
    border: none;
    border-radius: 5px;
    padding: 6px 16px;
    font-weight: 600;
    font-size: 12.5px;
    cursor: pointer;
  }
  button.primary:hover { filter: brightness(1.06); }
  button.secondary {
    background: var(--surface);
    color: var(--fg);
    border: 1px solid var(--border-ui);
    border-radius: 5px;
    padding: 6px 12px;
    font-size: 12.5px;
    cursor: pointer;
  }
  button.secondary:hover { background: var(--surface-hover); }
  button:disabled, input:disabled, select:disabled, textarea:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  #status { margin-left: auto; font-size: 12px; color: var(--badge-fg); font-weight: 500; }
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
    <button type="button" class="chip" data-depth="0" data-walls="2" data-smooth="1">透明防渗色 0% / Translucent 0%</button>
    <button type="button" class="chip" data-depth="100" data-walls="2" data-smooth="1">关闭 100% / Disabled 100%</button>
  </div>

  <div class="row">
    <label for="n-depth">全局涂色深度 / Depth (%)</label>
    <input id="r-depth" type="range" min="0" max="100" step="1" />
    <input id="n-depth" type="number" min="0" max="100" step="1" />
    <div class="hint">100% = 原样关闭；常规推荐 &le;15%；半透明/透明耗材推荐直接设 0%。</div>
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

  <div class="row-base">
    <label for="s-base">全局指定基色 / Base filament</label>
    <div class="base-picker">
      <span id="base-swatch" class="swatch follow"></span>
      <select id="s-base"></select>
    </div>
    <div class="hint">0 = 跟随对象默认耗材；指定第 k 号耗材作内芯（需该耗材已在对象上出现过，可拯救默认黑+表面涂肤色模型）。</div>
  </div>

  <div class="section-title">
    <span>按对象分别指定 / Per-Object Settings</span>
    <span style="font-weight:400; font-size:11.5px; color:var(--muted);">勾选「单独」后可为每个对象单独设深度与基色</span>
  </div>
  <div id="obj-container" class="obj-card"></div>

  <details class="adv" id="adv-details">
    <summary>高级规则文本 / Advanced override rules（支持通配符如 Head_*: depth=0）</summary>
    <textarea id="t-overrides" placeholder="每行一条，例如 / One per line, e.g.:&#10;Head_100pct: depth=100&#10;Body_0pct: depth=0, walls=2, smooth=1, base=2"></textarea>
  </details>

  <div class="actions">
    <button type="button" id="save" class="primary">保存 / Save</button>
    <button type="button" id="restore" class="secondary">恢复默认 / Restore defaults</button>
    <span id="status"></span>
  </div>

<script>
(function () {
  var DEFAULTS = __PLUGIN_DEFAULTS__;
  var SCENE = __SCENE_DATA__;
  var host = window.__HOST_BRIDGE__ || null;
  var context = (host && host.getContext) ? host.getContext() : {};

  var plateObjects = Array.isArray(SCENE.objects) ? SCENE.objects : [];
  var filaments = Array.isArray(SCENE.filaments) ? SCENE.filaments : [];
  var slotCount = Math.max(filaments.length, 8);
  var filamentBySlot = {};
  filaments.forEach(function (f) { filamentBySlot[Number(f.slot)] = f; });

  function el(id) { return document.getElementById(id); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function evenWalls(v) { v = clamp(Math.round(v), 2, 100); return (v % 2) ? v + 1 : v; }

  function populateBaseSelect(sel, selectedVal, maxSlots) {
    sel.innerHTML = "";
    var o0 = document.createElement("option");
    o0.value = "0";
    o0.textContent = "跟随对象 / Follow object";
    sel.appendChild(o0);
    var n = Math.max(maxSlots || slotCount, Number(selectedVal) || 0);
    for (var s = 1; s <= n; s++) {
      var info = filamentBySlot[s];
      var opt = document.createElement("option");
      opt.value = String(s);
      opt.textContent = info && info.label ? ("#" + s + " " + info.label) : ("耗材 #" + s + " / Slot " + s);
      sel.appendChild(opt);
    }
    sel.value = String(clamp(Math.round(Number(selectedVal) || 0), 0, 64));
  }

  function updateSwatch(swEl, slot) {
    var s = Number(slot) || 0;
    if (s <= 0) {
      swEl.className = "swatch follow";
      swEl.style.background = "";
      return;
    }
    var info = filamentBySlot[s];
    swEl.className = "swatch";
    swEl.style.background = (info && info.color) ? info.color : "var(--accent)";
  }

  function parseOverrideLines(raw) {
    var map = {};
    var extraLines = [];
    var plateSet = {};
    plateObjects.forEach(function (o) { plateSet[o.name.trim().toLowerCase()] = o.name; });

    (raw || "").split(/\r?\n/).forEach(function (origLine) {
      var line = origLine.trim();
      if (!line) return;
      if (line.charAt(0) === "#" || line.indexOf(":") === -1) {
        extraLines.push(origLine);
        return;
      }
      var idx = line.indexOf(":");
      var pat = line.slice(0, idx).trim();
      var spec = line.slice(idx + 1).trim();
      var key = pat.toLowerCase();
      if (!plateSet[key]) {
        extraLines.push(origLine);
        return;
      }
      var entry = {};
      spec.split(/[,;\s]+/).forEach(function (tok) {
        var eq = tok.indexOf("=");
        if (eq === -1) return;
        var k = tok.slice(0, eq).trim().toLowerCase();
        var v = tok.slice(eq + 1).trim().replace(/%$/, "");
        if (k === "depth" || k === "depth_percent") {
          var d = parseFloat(v);
          if (!isNaN(d)) entry.depth_percent = clamp(d, 0, 100);
        } else if (k === "walls" || k === "min_walls") {
          var w = parseInt(v, 10);
          if (!isNaN(w)) entry.min_walls = evenWalls(w);
        } else if (k === "smooth" || k === "smooth_transition") {
          entry.smooth_transition = (v === "1" || v.toLowerCase() === "true" || v.toLowerCase() === "yes");
        } else if (k === "base" || k === "base_filament") {
          var b = parseInt(v, 10);
          if (!isNaN(b)) entry.base_filament = clamp(b, 0, 64);
        }
      });
      map[key] = entry;
    });
    return { map: map, extraLines: extraLines };
  }

  var rowRefs = [];
  var preservedExtraLines = [];

  function syncTextFromRows() {
    var lines = preservedExtraLines.slice();
    rowRefs.forEach(function (r) {
      if (!r.chk.checked) return;
      var d = clamp(Number(r.depth.value) || 0, 0, 100);
      var w = evenWalls(Number(r.walls.value) || 2);
      var sm = r.smooth.checked ? 1 : 0;
      var b = clamp(Math.round(Number(r.base.value) || 0), 0, 64);
      lines.push(r.name + ": depth=" + d + ", walls=" + w + ", smooth=" + sm + ", base=" + b);
    });
    el("t-overrides").value = lines.join("\n");
  }

  function renderObjectTable(globalCfg, overrideText, readOnly) {
    var container = el("obj-container");
    container.innerHTML = "";
    rowRefs = [];

    if (!plateObjects.length) {
      var empty = document.createElement("div");
      empty.className = "empty-objs";
      empty.textContent = "当前未检测到模型对象（加载 .3mf / .stl 后重新打开插件配置，即可按对象逐个可视化设置）。 / No objects on current plate yet.";
      container.appendChild(empty);
      preservedExtraLines = (overrideText || "").split(/\r?\n/).filter(function (l) { return l.trim().length > 0; });
      return;
    }

    var parsed = parseOverrideLines(overrideText);
    preservedExtraLines = parsed.extraLines;

    var tbl = document.createElement("table");
    tbl.className = "obj-table";
    tbl.innerHTML =
      "<thead><tr>" +
      "<th style='width:42px;'>单独</th>" +
      "<th>对象名称 / Object</th>" +
      "<th style='width:68px;'>深度 %</th>" +
      "<th style='width:64px;'>墙线</th>" +
      "<th style='width:46px; text-align:center;'>平滑</th>" +
      "<th style='width:146px;'>指定基色</th>" +
      "</tr></thead>";
    var tbody = document.createElement("tbody");

    plateObjects.forEach(function (obj) {
      var key = obj.name.trim().toLowerCase();
      var ov = parsed.map[key] || null;
      var enabled = !!ov;

      var tr = document.createElement("tr");
      tr.className = enabled ? "override-on" : "override-off";

      // Checkbox cell
      var tdChk = document.createElement("td");
      var chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = enabled;
      chk.disabled = readOnly;
      tdChk.appendChild(chk);
      tr.appendChild(tdChk);

      // Name + default extruder swatch + painted badge
      var tdName = document.createElement("td");
      var wrap = document.createElement("div");
      wrap.className = "obj-name-cell";
      var objSw = document.createElement("span");
      updateSwatch(objSw, obj.extruder || 1);
      objSw.title = "默认耗材槽 #" + (obj.extruder || 1);
      wrap.appendChild(objSw);

      var nameSpan = document.createElement("span");
      nameSpan.className = "obj-name";
      nameSpan.textContent = obj.name;
      nameSpan.title = obj.name;
      wrap.appendChild(nameSpan);

      if (obj.painted) {
        var badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = "涂色";
        wrap.appendChild(badge);
      }
      tdName.appendChild(wrap);
      tr.appendChild(tdName);

      // Depth input
      var tdDepth = document.createElement("td");
      tdDepth.className = "ctrl";
      var inpDepth = document.createElement("input");
      inpDepth.type = "number";
      inpDepth.min = "0";
      inpDepth.max = "100";
      inpDepth.step = "1";
      inpDepth.value = String(ov && ov.depth_percent !== undefined ? ov.depth_percent : globalCfg.depth_percent);
      tdDepth.appendChild(inpDepth);
      tr.appendChild(tdDepth);

      // Min walls input
      var tdWalls = document.createElement("td");
      tdWalls.className = "ctrl";
      var inpWalls = document.createElement("input");
      inpWalls.type = "number";
      inpWalls.min = "2";
      inpWalls.max = "100";
      inpWalls.step = "2";
      inpWalls.value = String(ov && ov.min_walls !== undefined ? ov.min_walls : globalCfg.min_walls);
      tdWalls.appendChild(inpWalls);
      tr.appendChild(tdWalls);

      // Smooth checkbox
      var tdSm = document.createElement("td");
      tdSm.className = "ctrl";
      tdSm.style.textAlign = "center";
      var inpSm = document.createElement("input");
      inpSm.type = "checkbox";
      inpSm.checked = (ov && ov.smooth_transition !== undefined) ? !!ov.smooth_transition : !!globalCfg.smooth_transition;
      tdSm.appendChild(inpSm);
      tr.appendChild(tdSm);

      // Base filament select + swatch
      var tdBase = document.createElement("td");
      tdBase.className = "ctrl";
      var baseWrap = document.createElement("div");
      baseWrap.style.display = "flex";
      baseWrap.style.alignItems = "center";
      baseWrap.style.gap = "5px";
      var rowSw = document.createElement("span");
      var selBase = document.createElement("select");
      var bVal = (ov && ov.base_filament !== undefined) ? ov.base_filament : globalCfg.base_filament;
      populateBaseSelect(selBase, bVal, slotCount);
      updateSwatch(rowSw, bVal);
      baseWrap.appendChild(rowSw);
      baseWrap.appendChild(selBase);
      tdBase.appendChild(baseWrap);
      tr.appendChild(tdBase);

      function applyRowState() {
        var on = chk.checked && !readOnly;
        tr.className = chk.checked ? "override-on" : "override-off";
        inpDepth.disabled = !on;
        inpWalls.disabled = !on;
        inpSm.disabled = !on;
        selBase.disabled = !on;
      }
      applyRowState();

      chk.addEventListener("change", function () { applyRowState(); syncTextFromRows(); });
      inpDepth.addEventListener("input", syncTextFromRows);
      inpWalls.addEventListener("change", function () {
        this.value = String(evenWalls(Number(this.value) || 2));
        syncTextFromRows();
      });
      inpSm.addEventListener("change", syncTextFromRows);
      selBase.addEventListener("change", function () {
        updateSwatch(rowSw, this.value);
        syncTextFromRows();
      });

      tbody.appendChild(tr);
      rowRefs.push({ name: obj.name, chk: chk, depth: inpDepth, walls: inpWalls, smooth: inpSm, base: selBase });
    });

    tbl.appendChild(tbody);
    container.appendChild(tbl);
  }

  function updateChipActive(d) {
    document.querySelectorAll(".chip").forEach(function (btn) {
      btn.classList.toggle("active", Number(btn.dataset.depth) === Number(d));
    });
  }

  function load(cfg) {
    var c = Object.assign({}, DEFAULTS, cfg || {});
    var d = clamp(Number(c.depth_percent), 0, 100);
    var w = evenWalls(Number(c.min_walls));
    var b = clamp(Math.round(Number(c.base_filament)), 0, 64);

    el("n-depth").value = d;
    el("r-depth").value = d;
    el("n-walls").value = w;
    el("r-walls").value = clamp(w, 2, 20);
    el("c-smooth").checked = !!c.smooth_transition;
    populateBaseSelect(el("s-base"), b, slotCount);
    updateSwatch(el("base-swatch"), b);
    el("t-overrides").value = c.object_overrides || "";
    updateChipActive(d);

    var ro = !!context.readOnly;
    ["n-depth", "r-depth", "n-walls", "r-walls", "c-smooth", "s-base", "t-overrides", "save"].forEach(function (id) {
      el(id).disabled = ro;
    });
    renderObjectTable(
      { depth_percent: d, min_walls: w, smooth_transition: !!c.smooth_transition, base_filament: b },
      c.object_overrides || "",
      ro
    );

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
      base_filament: clamp(Math.round(Number(el("s-base").value) || 0), 0, 64),
      object_overrides: el("t-overrides").value || ""
    };
  }

  el("r-depth").addEventListener("input", function () { el("n-depth").value = this.value; updateChipActive(this.value); });
  el("n-depth").addEventListener("input", function () {
    var v = clamp(Number(this.value) || 0, 0, 100);
    el("r-depth").value = v;
    updateChipActive(v);
  });
  el("r-walls").addEventListener("input", function () { el("n-walls").value = this.value; });
  el("n-walls").addEventListener("change", function () {
    var w = evenWalls(Number(this.value) || 2);
    this.value = w;
    el("r-walls").value = clamp(w, 2, 20);
  });
  el("s-base").addEventListener("change", function () { updateSwatch(el("base-swatch"), this.value); });
  el("t-overrides").addEventListener("change", function () {
    renderObjectTable(readForm(), this.value, !!context.readOnly);
  });

  document.querySelectorAll(".chip").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (context.readOnly) return;
      el("n-depth").value = btn.dataset.depth;
      el("r-depth").value = btn.dataset.depth;
      el("n-walls").value = btn.dataset.walls;
      el("r-walls").value = btn.dataset.walls;
      el("c-smooth").checked = btn.dataset.smooth === "1";
      updateChipActive(btn.dataset.depth);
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


def render_config_ui(
    defaults: dict[str, Any] | None = None,
    host_bridge: str = "orca",
    scene_data: dict[str, Any] | None = None,
) -> str:
    """Render the embedded HTML config panel bound to `window.<host_bridge>`."""
    cfg = defaults if defaults is not None else DEFAULTS
    scene = scene_data if scene_data is not None else {"objects": [], "filaments": []}
    return (
        _CONFIG_UI_TEMPLATE
        .replace("__PLUGIN_DEFAULTS__", json.dumps(cfg))
        .replace("__SCENE_DATA__", json.dumps(scene).replace("<", "\\u003c"))
        .replace("__HOST_BRIDGE__", host_bridge)
    )
