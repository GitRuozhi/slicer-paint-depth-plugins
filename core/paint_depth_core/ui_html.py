"""Minimalist native-style HTML configuration panel generator.

Matches the clean 4-option design of the native C++ Paint Depth panel:
  1. Paint depth (%)
  2. Paint minimum wall lines (even >= 2)
  3. Smooth paint depth transition
  4. Paint base filament (color-swatch dropdown)

Per-object overrides are accessed through a single compact Scope selector at the
top (Global vs any object on the current plate), keeping the form clean and
uncluttered with zero tables. Auto-matches host language (ZH / EN) and OrcaSlicer
light/dark themes (`--orca-*` + `:root[data-orca-theme]`).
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
    --muted: var(--orca-muted, #656d76);
    --accent: var(--orca-accent, #009688);
    --accent-fg: var(--orca-accent-fg, #ffffff);
    --font: var(--orca-font, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);

    --card: #f8f9fb;
    --input-bg: #ffffff;
    --hover: #eef2f5;
    --border-ui: #d4dce3;
    --divider: #e6ebf0;
    --pill-bg: rgba(0, 150, 136, 0.10);
    --pill-fg: #00796b;
  }

  :root[data-orca-theme="dark"] {
    --bg: var(--orca-bg, #22252a);
    --fg: var(--orca-fg, #e6edf3);
    --muted: var(--orca-muted, #9aa4b0);
    --accent: var(--orca-accent, #00a896);
    --accent-fg: var(--orca-accent-fg, #ffffff);

    --card: #282d34;
    --input-bg: #1d2128;
    --hover: #323842;
    --border-ui: #444c56;
    --divider: #333a44;
    --pill-bg: rgba(0, 168, 150, 0.18);
    --pill-fg: #5eead4;
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    padding: 16px 20px 18px;
    font-family: var(--font);
    font-size: 13px;
    color: var(--fg);
    background: var(--bg);
    line-height: 1.45;
  }

  .wrap { max-width: 560px; }

  /* Top Scope Bar */
  .scope-bar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 12px;
    margin-bottom: 16px;
    border-radius: 8px;
    background: var(--card);
    border: 1px solid var(--divider);
  }
  .scope-bar label {
    font-size: 12.5px;
    font-weight: 600;
    color: var(--muted);
    white-space: nowrap;
  }
  .scope-bar select { flex: 1; min-width: 0; }
  .scope-count {
    font-size: 11.5px;
    padding: 2px 8px;
    border-radius: 10px;
    background: var(--pill-bg);
    color: var(--pill-fg);
    white-space: nowrap;
    display: none;
  }

  /* Per-object enable bar (shown only when a specific object is selected) */
  .obj-toggle {
    display: none;
    align-items: center;
    justify-content: space-between;
    padding: 8px 12px;
    margin: -6px 0 14px;
    border-radius: 6px;
    border: 1px dashed var(--border-ui);
    background: var(--card);
    font-size: 12.5px;
  }
  .obj-toggle label {
    display: flex;
    align-items: center;
    gap: 8px;
    cursor: pointer;
    font-weight: 500;
  }
  .obj-meta {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11.5px;
    color: var(--muted);
  }

  /* Minimalist 4-option form */
  .form-card {
    display: flex;
    flex-direction: column;
    gap: 14px;
    transition: opacity 0.15s;
  }
  .form-card.dimmed { opacity: 0.45; pointer-events: none; }

  .field {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .field-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }
  .field-label {
    font-weight: 500;
    color: var(--fg);
  }
  .quick-links {
    display: flex;
    align-items: center;
    gap: 4px;
  }
  .qlink {
    border: none;
    background: transparent;
    color: var(--muted);
    font-size: 11.5px;
    padding: 2px 7px;
    border-radius: 10px;
    cursor: pointer;
    font-family: inherit;
    transition: background 0.12s, color 0.12s;
  }
  .qlink:hover { background: var(--hover); color: var(--fg); }
  .qlink.active { background: var(--pill-bg); color: var(--pill-fg); font-weight: 600; }

  .slider-row {
    display: grid;
    grid-template-columns: 1fr 78px;
    align-items: center;
    gap: 12px;
  }

  .inline-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    min-height: 30px;
  }
  .inline-row .ctrl {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .hint {
    font-size: 11.5px;
    color: var(--muted);
    margin-top: -2px;
  }

  /* Dependent options container (collapses cleanly at 100%) */
  .deps {
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding-top: 12px;
    border-top: 1px solid var(--divider);
  }
  .deps.hidden { display: none; }

  /* Controls */
  input[type="number"], select {
    height: 30px;
    padding: 0 8px;
    border-radius: 6px;
    border: 1px solid var(--border-ui);
    background: var(--input-bg);
    color: var(--fg);
    font-size: 12.5px;
    font-family: inherit;
    transition: border-color 0.12s;
  }
  input[type="number"]:focus, select:focus {
    outline: none;
    border-color: var(--accent);
  }
  .num-unit {
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .num-unit input[type="number"] { width: 66px; text-align: right; }
  .unit { font-size: 12px; color: var(--muted); }

  input[type="range"] {
    width: 100%;
    margin: 0;
    accent-color: var(--accent);
    cursor: pointer;
  }

  /* Native-style toggle switch */
  .switch {
    position: relative;
    display: inline-flex;
    align-items: center;
    cursor: pointer;
  }
  .switch input {
    position: absolute;
    opacity: 0;
    width: 0;
    height: 0;
  }
  .switch-track {
    width: 34px;
    height: 19px;
    border-radius: 10px;
    background: var(--border-ui);
    position: relative;
    transition: background 0.15s;
  }
  .switch-track::after {
    content: "";
    position: absolute;
    top: 2px;
    left: 2px;
    width: 15px;
    height: 15px;
    border-radius: 50%;
    background: #ffffff;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.25);
    transition: transform 0.15s;
  }
  .switch input:checked + .switch-track { background: var(--accent); }
  .switch input:checked + .switch-track::after { transform: translateX(15px); }

  .swatch {
    display: inline-block;
    width: 12px;
    height: 12px;
    border-radius: 50%;
    border: 1px solid var(--border-ui);
    flex-shrink: 0;
  }
  .swatch.follow {
    background: linear-gradient(135deg, #c8d1da 50%, transparent 50%);
  }

  #s-base { min-width: 190px; max-width: 240px; }

  /* Footer */
  .footer {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 18px;
    padding-top: 12px;
    border-top: 1px solid var(--divider);
  }
  button.primary {
    height: 31px;
    padding: 0 16px;
    border-radius: 6px;
    border: none;
    background: var(--accent);
    color: var(--accent-fg);
    font-size: 12.5px;
    font-weight: 600;
    font-family: inherit;
    cursor: pointer;
  }
  button.primary:hover { filter: brightness(1.06); }
  button.secondary {
    height: 31px;
    padding: 0 12px;
    border-radius: 6px;
    border: 1px solid var(--border-ui);
    background: transparent;
    color: var(--fg);
    font-size: 12.5px;
    font-family: inherit;
    cursor: pointer;
  }
  button.secondary:hover { background: var(--hover); }
  button:disabled, input:disabled, select:disabled { opacity: 0.5; cursor: not-allowed; }
  #status {
    margin-left: auto;
    font-size: 12px;
    color: var(--pill-fg);
    font-weight: 500;
  }
</style>
</head>
<body>
<div class="wrap">
  <div class="scope-bar">
    <label for="s-scope" id="lbl-scope"></label>
    <select id="s-scope"></select>
    <span class="scope-count" id="scope-count"></span>
  </div>

  <div class="obj-toggle" id="obj-toggle">
    <label>
      <input type="checkbox" id="c-obj-override" />
      <span id="lbl-obj-override"></span>
    </label>
    <span class="obj-meta" id="obj-meta"></span>
  </div>

  <div class="form-card" id="form-card">
    <div class="field">
      <div class="field-head">
        <span class="field-label" id="lbl-depth"></span>
        <div class="quick-links">
          <button type="button" class="qlink" data-depth="15" id="q-15"></button>
          <button type="button" class="qlink" data-depth="0" id="q-0"></button>
          <button type="button" class="qlink" data-depth="100" id="q-100"></button>
        </div>
      </div>
      <div class="slider-row">
        <input id="r-depth" type="range" min="0" max="100" step="1" />
        <div class="num-unit">
          <input id="n-depth" type="number" min="0" max="100" step="1" />
          <span class="unit">%</span>
        </div>
      </div>
      <div class="hint" id="hint-depth"></div>
    </div>

    <div class="deps" id="deps">
      <div class="inline-row">
        <div>
          <div class="field-label" id="lbl-walls"></div>
          <div class="hint" id="hint-walls" style="margin-top:2px;"></div>
        </div>
        <div class="num-unit">
          <input id="n-walls" type="number" min="2" max="100" step="2" />
          <span class="unit" id="unit-walls"></span>
        </div>
      </div>

      <div class="inline-row">
        <div>
          <div class="field-label" id="lbl-smooth"></div>
          <div class="hint" id="hint-smooth" style="margin-top:2px;"></div>
        </div>
        <label class="switch">
          <input id="c-smooth" type="checkbox" />
          <span class="switch-track"></span>
        </label>
      </div>

      <div class="inline-row">
        <div>
          <div class="field-label" id="lbl-base"></div>
          <div class="hint" id="hint-base" style="margin-top:2px;"></div>
        </div>
        <div class="ctrl">
          <span id="base-swatch" class="swatch follow"></span>
          <select id="s-base"></select>
        </div>
      </div>
    </div>
  </div>

  <div class="footer">
    <button type="button" id="save" class="primary"></button>
    <button type="button" id="restore" class="secondary"></button>
    <span id="status"></span>
  </div>
</div>

<script>
(function () {
  var DEFAULTS = __PLUGIN_DEFAULTS__;
  var SCENE = __SCENE_DATA__;
  var host = window.__HOST_BRIDGE__ || null;
  var context = (host && host.getContext) ? host.getContext() : {};

  var langRaw = String(SCENE.language || navigator.language || "en").toLowerCase();
  var isZh = langRaw.indexOf("zh") === 0;

  var T = isZh ? {
    scope: "作用对象",
    globalScope: "全局（所有对象）",
    overrideBadge: function (n) { return "已单独设置 " + n + " 个"; },
    objOverride: "为此对象单独设置参数",
    paintedTag: "已涂色",
    defaultSlot: function (s) { return "默认 #" + s; },
    depth: "涂色深度",
    q15: "15% 推荐",
    q0: "0% 透明",
    q100: "100% 关闭",
    hintDepth: "100% 保持原样；常规推荐 ≤15%，透明/半透明件直接设 0%。",
    walls: "涂色最小墙壁层数",
    hintWalls: "正偶数 ≥2（2 = 1 圈闭合墙），自动随壁线宽换算。",
    unitWalls: "线",
    smooth: "涂色平滑层间过渡",
    hintSmooth: "沿 Z 轴双曲线平滑收口（32 层封顶），消除硬色阶。",
    base: "涂色基色",
    hintBase: "拯救默认深色+表面涂浅色模型（需该耗材已在对象上出现）。",
    followObj: "跟随对象",
    slotLabel: function (s, lbl) { return "#" + s + " " + (lbl || ("耗材 " + s)); },
    save: "保存",
    restore: "恢复默认",
    useGlobal: "使用全局设置",
    saved: "已保存 ✓"
  } : {
    scope: "Target",
    globalScope: "Global (all objects)",
    overrideBadge: function (n) { return n + " custom"; },
    objOverride: "Custom settings for this object",
    paintedTag: "Painted",
    defaultSlot: function (s) { return "Default #" + s; },
    depth: "Paint depth",
    q15: "15% Rec.",
    q0: "0% Clear",
    q100: "100% Off",
    hintDepth: "100% disables cutting; ≤15% recommended, 0% for translucent prints.",
    walls: "Paint minimum wall lines",
    hintWalls: "Even integer ≥2 (2 = 1 closed loop), scales with wall line width.",
    unitWalls: "lines",
    smooth: "Smooth paint depth transition",
    hintSmooth: "Dual-curve Z-axis smoothing (32-layer cap) without harsh steps.",
    base: "Paint base filament",
    hintBase: "Override interior core slot (must already exist on the object).",
    followObj: "Follow object",
    slotLabel: function (s, lbl) { return "#" + s + " " + (lbl || ("Slot " + s)); },
    save: "Save",
    restore: "Restore defaults",
    useGlobal: "Use global",
    saved: "Saved ✓"
  };

  function el(id) { return document.getElementById(id); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function evenWalls(v) { v = clamp(Math.round(v), 2, 100); return (v % 2) ? v + 1 : v; }

  // Apply static i18n labels
  el("lbl-scope").textContent = T.scope;
  el("lbl-obj-override").textContent = T.objOverride;
  el("lbl-depth").textContent = T.depth;
  el("q-15").textContent = T.q15;
  el("q-0").textContent = T.q0;
  el("q-100").textContent = T.q100;
  el("hint-depth").textContent = T.hintDepth;
  el("lbl-walls").textContent = T.walls;
  el("hint-walls").textContent = T.hintWalls;
  el("unit-walls").textContent = T.unitWalls;
  el("lbl-smooth").textContent = T.smooth;
  el("hint-smooth").textContent = T.hintSmooth;
  el("lbl-base").textContent = T.base;
  el("hint-base").textContent = T.hintBase;
  el("save").textContent = T.save;

  var plateObjects = Array.isArray(SCENE.objects) ? SCENE.objects : [];
  var filaments = Array.isArray(SCENE.filaments) ? SCENE.filaments : [];
  var slotCount = Math.max(filaments.length, 4);
  var filamentBySlot = {};
  filaments.forEach(function (f) { filamentBySlot[Number(f.slot)] = f; });

  // Live in-memory draft state (global + per-object map + extra wildcard lines)
  var state = {
    global: { depth_percent: 15, min_walls: 2, smooth_transition: true, base_filament: 0 },
    overrides: {},      // key (lowercase obj name) -> { name, depth_percent, min_walls, smooth_transition, base_filament }
    extraLines: [],     // preserved comments / wildcards / objects from other plates
    scope: "__global__" // "__global__" or lowercase object key
  };

  function populateBaseSelect(selectedVal) {
    var sel = el("s-base");
    sel.innerHTML = "";
    var o0 = document.createElement("option");
    o0.value = "0";
    o0.textContent = T.followObj;
    sel.appendChild(o0);
    var n = Math.max(slotCount, Number(selectedVal) || 0);
    for (var s = 1; s <= n; s++) {
      var info = filamentBySlot[s];
      var opt = document.createElement("option");
      opt.value = String(s);
      opt.textContent = T.slotLabel(s, info && info.label);
      sel.appendChild(opt);
    }
    sel.value = String(clamp(Math.round(Number(selectedVal) || 0), 0, 64));
    updateSwatch(el("base-swatch"), sel.value);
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

  function parseOverridesText(raw) {
    var overrides = {};
    var extraLines = [];
    var plateByKey = {};
    plateObjects.forEach(function (o) { plateByKey[o.name.trim().toLowerCase()] = o; });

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
      if (!plateByKey[key]) {
        extraLines.push(origLine);
        return;
      }
      var entry = {
        name: plateByKey[key].name,
        depth_percent: state.global.depth_percent,
        min_walls: state.global.min_walls,
        smooth_transition: state.global.smooth_transition,
        base_filament: state.global.base_filament
      };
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
      overrides[key] = entry;
    });
    return { overrides: overrides, extraLines: extraLines };
  }

  function serializeOverrides() {
    var lines = state.extraLines.slice();
    plateObjects.forEach(function (o) {
      var key = o.name.trim().toLowerCase();
      var ov = state.overrides[key];
      if (!ov) return;
      lines.push(
        o.name + ": depth=" + clamp(Number(ov.depth_percent) || 0, 0, 100) +
        ", walls=" + evenWalls(Number(ov.min_walls) || 2) +
        ", smooth=" + (ov.smooth_transition ? 1 : 0) +
        ", base=" + clamp(Math.round(Number(ov.base_filament) || 0), 0, 64)
      );
    });
    return lines.join("\n");
  }

  function renderScopeOptions() {
    var sel = el("s-scope");
    var prev = state.scope;
    sel.innerHTML = "";

    var optG = document.createElement("option");
    optG.value = "__global__";
    optG.textContent = T.globalScope;
    sel.appendChild(optG);

    var customCount = 0;
    plateObjects.forEach(function (o) {
      var key = o.name.trim().toLowerCase();
      var hasOv = !!state.overrides[key];
      if (hasOv) customCount++;
      var opt = document.createElement("option");
      opt.value = key;
      var prefix = hasOv ? "● " : "";
      var suffix = o.painted ? (" [" + T.paintedTag + "]") : "";
      opt.textContent = prefix + o.name + suffix;
      sel.appendChild(opt);
    });

    if (prev !== "__global__" && !plateObjects.some(function (o) { return o.name.trim().toLowerCase() === prev; })) {
      state.scope = "__global__";
    }
    sel.value = state.scope;

    var badge = el("scope-count");
    if (customCount > 0) {
      badge.textContent = T.overrideBadge(customCount);
      badge.style.display = "inline-block";
    } else {
      badge.style.display = "none";
    }
  }

  function activeTargetObj() {
    if (state.scope === "__global__") return null;
    for (var i = 0; i < plateObjects.length; i++) {
      if (plateObjects[i].name.trim().toLowerCase() === state.scope) return plateObjects[i];
    }
    return null;
  }

  function renderFormForScope() {
    var ro = !!context.readOnly;
    var obj = activeTargetObj();
    var ovToggle = el("obj-toggle");
    var card = el("form-card");
    var cur;

    if (!obj) {
      ovToggle.style.display = "none";
      card.classList.remove("dimmed");
      cur = state.global;
    } else {
      ovToggle.style.display = "flex";
      var hasOv = !!state.overrides[state.scope];
      el("c-obj-override").checked = hasOv;
      el("c-obj-override").disabled = ro;
      var meta = el("obj-meta");
      meta.innerHTML = "";
      var sw = document.createElement("span");
      updateSwatch(sw, obj.extruder || 1);
      meta.appendChild(sw);
      var txt = document.createElement("span");
      txt.textContent = T.defaultSlot(obj.extruder || 1) + (obj.painted ? (" · " + T.paintedTag) : "");
      meta.appendChild(txt);

      card.classList.toggle("dimmed", !hasOv);
      cur = hasOv ? state.overrides[state.scope] : state.global;
    }

    var d = clamp(Number(cur.depth_percent), 0, 100);
    var w = evenWalls(Number(cur.min_walls));
    var b = clamp(Math.round(Number(cur.base_filament)), 0, 64);

    el("r-depth").value = d;
    el("n-depth").value = d;
    el("n-walls").value = w;
    el("c-smooth").checked = !!cur.smooth_transition;
    populateBaseSelect(b);

    // Hide 3 dependent options cleanly at 100%, matching native slicer UX
    el("deps").classList.toggle("hidden", d >= 100);
    document.querySelectorAll(".qlink").forEach(function (btn) {
      btn.classList.toggle("active", Number(btn.dataset.depth) === d);
    });

    ["r-depth", "n-depth", "n-walls", "c-smooth", "s-base", "save"].forEach(function (id) {
      el(id).disabled = ro;
    });
  }

  function commitControlChange() {
    var d = clamp(Number(el("n-depth").value) || 0, 0, 100);
    var w = evenWalls(Number(el("n-walls").value) || 2);
    var sm = !!el("c-smooth").checked;
    var b = clamp(Math.round(Number(el("s-base").value) || 0), 0, 64);

    var target = (state.scope === "__global__") ? state.global : state.overrides[state.scope];
    if (target) {
      target.depth_percent = d;
      target.min_walls = w;
      target.smooth_transition = sm;
      target.base_filament = b;
    }
    el("deps").classList.toggle("hidden", d >= 100);
    document.querySelectorAll(".qlink").forEach(function (btn) {
      btn.classList.toggle("active", Number(btn.dataset.depth) === d);
    });
    el("status").textContent = "";
  }

  function load(cfg) {
    var c = Object.assign({}, DEFAULTS, cfg || {});
    state.global = {
      depth_percent: clamp(Number(c.depth_percent), 0, 100),
      min_walls: evenWalls(Number(c.min_walls)),
      smooth_transition: !!c.smooth_transition,
      base_filament: clamp(Math.round(Number(c.base_filament)), 0, 64)
    };
    var parsed = parseOverridesText(c.object_overrides || "");
    state.overrides = parsed.overrides;
    state.extraLines = parsed.extraLines;

    renderScopeOptions();
    renderFormForScope();

    var ro = !!context.readOnly;
    var restore = el("restore");
    var isPreset = context.scope === "preset";
    restore.textContent = isPreset ? T.useGlobal : T.restore;
    restore.disabled = ro || (isPreset && !context.hasPresetOverride);
  }

  function buildPayload() {
    return {
      depth_percent: state.global.depth_percent,
      min_walls: state.global.min_walls,
      smooth_transition: !!state.global.smooth_transition,
      base_filament: state.global.base_filament,
      object_overrides: serializeOverrides()
    };
  }

  el("s-scope").addEventListener("change", function () {
    state.scope = this.value;
    renderFormForScope();
  });

  el("c-obj-override").addEventListener("change", function () {
    var obj = activeTargetObj();
    if (!obj) return;
    if (this.checked) {
      state.overrides[state.scope] = {
        name: obj.name,
        depth_percent: state.global.depth_percent,
        min_walls: state.global.min_walls,
        smooth_transition: state.global.smooth_transition,
        base_filament: state.global.base_filament
      };
    } else {
      delete state.overrides[state.scope];
    }
    renderScopeOptions();
    renderFormForScope();
    el("status").textContent = "";
  });

  el("r-depth").addEventListener("input", function () {
    el("n-depth").value = this.value;
    commitControlChange();
  });
  el("n-depth").addEventListener("input", function () {
    var v = clamp(Number(this.value) || 0, 0, 100);
    el("r-depth").value = v;
    commitControlChange();
  });
  el("n-walls").addEventListener("change", function () {
    this.value = String(evenWalls(Number(this.value) || 2));
    commitControlChange();
  });
  el("c-smooth").addEventListener("change", commitControlChange);
  el("s-base").addEventListener("change", function () {
    updateSwatch(el("base-swatch"), this.value);
    commitControlChange();
  });

  document.querySelectorAll(".qlink").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (context.readOnly) return;
      el("n-depth").value = btn.dataset.depth;
      el("r-depth").value = btn.dataset.depth;
      commitControlChange();
    });
  });

  el("save").addEventListener("click", function () {
    if (host && host.saveConfig) host.saveConfig(buildPayload());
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
      el("status").textContent = T.saved;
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
    scene = scene_data if scene_data is not None else {"objects": [], "filaments": [], "language": ""}
    return (
        _CONFIG_UI_TEMPLATE
        .replace("__PLUGIN_DEFAULTS__", json.dumps(cfg))
        .replace("__SCENE_DATA__", json.dumps(scene).replace("<", "\\u003c"))
        .replace("__HOST_BRIDGE__", host_bridge)
    )
