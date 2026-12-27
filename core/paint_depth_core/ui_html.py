"""Minimalist native-style HTML configuration panel generator.

Design principles:
  - Zero inline text clutter: all parameter descriptions live in clean hover tooltips.
  - Top: the exact 4 minimalist native options (Paint depth, Min wall lines,
    Smooth transition, Base filament with color swatch), collapsing the 3 dependent
    options cleanly at 100%.
  - Bottom: clean, direct per-object list showing every object on the current plate
    at a glance — editing any control on a row automatically enables that object's
    override (no dropdown switching, no mandatory checkbox step), with a one-click
    revert (`↺`) button back to global.
  - Auto-matches host UI language (ZH / EN) and OrcaSlicer Light / Dark themes.
"""

from __future__ import annotations

import json
import re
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
    --muted: var(--orca-muted, #6e7781);
    --accent: var(--orca-accent, #009688);
    --accent-fg: var(--orca-accent-fg, #ffffff);
    --font: var(--orca-font, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);

    --surface: #f6f8fa;
    --input-bg: #ffffff;
    --hover: #eef2f5;
    --border-ui: #d0d7de;
    --divider: #eaeef2;
    --active-row: rgba(0, 150, 136, 0.07);
    --pill-bg: rgba(0, 150, 136, 0.11);
    --pill-fg: #00796b;
  }

  :root[data-orca-theme="dark"] {
    --bg: var(--orca-bg, #22252a);
    --fg: var(--orca-fg, #e6edf3);
    --muted: var(--orca-muted, #8b949e);
    --accent: var(--orca-accent, #00a896);
    --accent-fg: var(--orca-accent-fg, #ffffff);

    --surface: #292e36;
    --input-bg: #1c2128;
    --hover: #323842;
    --border-ui: #444c56;
    --divider: #333a44;
    --active-row: rgba(0, 168, 150, 0.12);
    --pill-bg: rgba(0, 168, 150, 0.18);
    --pill-fg: #5eead4;
  }

  @media (prefers-color-scheme: dark) {
    :root:not([data-orca-theme="light"]) {
      --bg: var(--orca-bg, #22252a);
      --fg: var(--orca-fg, #e6edf3);
      --muted: var(--orca-muted, #8b949e);
      --accent: var(--orca-accent, #00a896);
      --accent-fg: var(--orca-accent-fg, #ffffff);

      --surface: #292e36;
      --input-bg: #1c2128;
      --hover: #323842;
      --border-ui: #444c56;
      --divider: #333a44;
      --active-row: rgba(0, 168, 150, 0.12);
      --pill-bg: rgba(0, 168, 150, 0.18);
      --pill-fg: #5eead4;
    }
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    padding: 16px 20px 18px;
    font-family: var(--font);
    font-size: 13px;
    color: var(--fg);
    background: var(--bg);
    line-height: 1.4;
  }

  .wrap { max-width: 720px; }

  /* Minimalist 4-option global block */
  .global-grid {
    display: flex;
    flex-direction: column;
    gap: 11px;
  }

  .opt-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    min-height: 30px;
  }
  .opt-label {
    font-weight: 500;
    color: var(--fg);
    white-space: nowrap;
    cursor: help;
    border-bottom: 1px dotted transparent;
    transition: border-color 0.12s;
  }
  .opt-label:hover { border-bottom-color: var(--muted); }

  .depth-ctrl {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: 1;
    max-width: 440px;
  }
  .depth-ctrl input[type="range"] { flex: 1; min-width: 110px; }

  .qlinks { display: inline-flex; gap: 3px; }
  .qlink {
    border: none;
    background: transparent;
    color: var(--muted);
    font-size: 11.5px;
    padding: 2px 6px;
    border-radius: 9px;
    cursor: pointer;
    font-family: inherit;
  }
  .qlink:hover { background: var(--hover); color: var(--fg); }
  .qlink.active { background: var(--pill-bg); color: var(--pill-fg); font-weight: 600; }

  .deps {
    display: flex;
    flex-direction: column;
    gap: 11px;
  }
  .deps.hidden { display: none; }

  /* Controls */
  input[type="number"], select {
    height: 28px;
    padding: 0 7px;
    border-radius: 5px;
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
  input[type="range"] {
    margin: 0;
    accent-color: var(--accent);
    cursor: pointer;
  }
  .num-unit { display: inline-flex; align-items: center; gap: 4px; }
  .num-unit input[type="number"] { width: 58px; text-align: right; }
  .unit { font-size: 12px; color: var(--muted); }

  /* Native-style switch */
  .switch { position: relative; display: inline-flex; align-items: center; cursor: pointer; }
  .switch input { position: absolute; opacity: 0; width: 0; height: 0; }
  .switch-track {
    width: 32px; height: 18px; border-radius: 9px;
    background: var(--border-ui); position: relative; transition: background 0.15s;
  }
  .switch-track::after {
    content: ""; position: absolute; top: 2px; left: 2px;
    width: 14px; height: 14px; border-radius: 50%;
    background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,0.22);
    transition: transform 0.15s;
  }
  .switch input:checked + .switch-track { background: var(--accent); }
  .switch input:checked + .switch-track::after { transform: translateX(14px); }

  .base-wrap { display: inline-flex; align-items: center; gap: 7px; }
  #s-base { min-width: 170px; max-width: 220px; }

  .swatch {
    display: inline-block; width: 11px; height: 11px;
    border-radius: 50%; border: 1px solid var(--border-ui); flex-shrink: 0;
  }
  .swatch.follow { background: linear-gradient(135deg, #c8d1da 50%, transparent 50%); }

  /* Collapsible per-filament depth overrides (experimental MVP) */
  .fil-section {
    margin-top: 15px;
    padding-top: 12px;
    border-top: 1px solid var(--divider);
  }
  .fil-toggle {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 0;
    border: none;
    background: transparent;
    color: var(--muted);
    font-size: 12.5px;
    font-weight: 600;
    font-family: inherit;
    cursor: pointer;
    text-align: left;
  }
  .fil-toggle:hover { color: var(--fg); }
  .fil-toggle-left { display: inline-flex; align-items: center; gap: 6px; }
  .fil-chevron {
    display: inline-block;
    font-size: 10px;
    transition: transform 0.14s;
  }
  .fil-section.is-open .fil-chevron { transform: rotate(90deg); }
  .fil-badge {
    font-size: 10.5px;
    font-weight: 600;
    padding: 1px 6px;
    border-radius: 9px;
    background: var(--surface);
    border: 1px solid var(--border-ui);
    color: var(--muted);
  }
  .fil-list {
    margin-top: 8px;
    border: 1px solid var(--divider);
    border-radius: 7px;
    overflow: hidden;
    display: none;
  }
  .fil-section.is-open .fil-list { display: block; }
  .fil-row {
    display: grid;
    grid-template-columns: minmax(150px, 1fr) auto 76px 26px;
    align-items: center;
    gap: 8px;
    padding: 6px 10px;
    border-bottom: 1px solid var(--divider);
    transition: background 0.12s;
  }
  .fil-row:last-child { border-bottom: none; }
  .fil-row:hover { background: var(--surface); }
  .fil-row.is-custom { background: var(--active-row); }
  .fil-row:not(.is-custom) .cell-ctrl { opacity: 0.55; }
  .fil-row:not(.is-custom):hover .cell-ctrl { opacity: 0.92; }
  .fil-row.is-custom .obj-dot { background: var(--accent); }
  .fil-row.is-custom .btn-reset-row { visibility: visible; }
  .fil-row input[type="number"] { width: 54px; height: 25px; padding: 0 5px; font-size: 12px; text-align: right; }

  /* Direct per-object list */
  .obj-section {
    margin-top: 16px;
    padding-top: 13px;
    border-top: 1px solid var(--divider);
  }
  .obj-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 8px;
  }
  .obj-title { font-size: 12.5px; font-weight: 600; color: var(--muted); }
  .obj-count {
    font-size: 11.5px; padding: 1px 7px; border-radius: 9px;
    background: var(--pill-bg); color: var(--pill-fg); display: none;
  }

  .obj-list {
    border: 1px solid var(--divider);
    border-radius: 7px;
    overflow: hidden;
  }
  .obj-colhead, .obj-row {
    display: grid;
    grid-template-columns: minmax(140px, 1fr) 74px 62px 46px 148px 26px;
    align-items: center;
    gap: 8px;
    padding: 6px 10px;
  }
  .obj-colhead {
    background: var(--surface);
    border-bottom: 1px solid var(--divider);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--muted);
  }
  .obj-row {
    border-bottom: 1px solid var(--divider);
    transition: background 0.12s;
  }
  .obj-row:last-child { border-bottom: none; }
  .obj-row:hover { background: var(--surface); }
  .obj-row.is-custom { background: var(--active-row); }
  .obj-row:not(.is-custom) .cell-ctrl { opacity: 0.55; }
  .obj-row:not(.is-custom):hover .cell-ctrl { opacity: 0.9; }

  .obj-name-wrap {
    display: flex; align-items: center; gap: 6px; min-width: 0;
  }
  .obj-dot {
    width: 6px; height: 6px; border-radius: 50%;
    background: transparent; flex-shrink: 0;
  }
  .obj-row.is-custom .obj-dot { background: var(--accent); }
  .obj-name {
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-size: 12.5px; font-weight: 500;
  }
  .obj-row input[type="number"] { width: 54px; height: 25px; padding: 0 5px; font-size: 12px; text-align: right; }
  .obj-row select { height: 25px; padding: 0 5px; font-size: 12px; width: 122px; }
  .obj-row .switch-track { width: 28px; height: 16px; border-radius: 8px; }
  .obj-row .switch-track::after { width: 12px; height: 12px; }
  .obj-row .switch input:checked + .switch-track::after { transform: translateX(12px); }

  .btn-reset-row {
    width: 24px; height: 24px; padding: 0;
    border: none; border-radius: 4px;
    background: transparent; color: var(--muted);
    font-size: 13px; cursor: pointer;
    visibility: hidden;
    display: inline-flex; align-items: center; justify-content: center;
  }
  .obj-row.is-custom .btn-reset-row { visibility: visible; }
  .btn-reset-row:hover { background: var(--hover); color: var(--fg); }

  /* Footer */
  .footer {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 16px;
    padding-top: 12px;
    border-top: 1px solid var(--divider);
  }
  button.primary {
    height: 30px; padding: 0 16px; border-radius: 6px; border: none;
    background: var(--accent); color: var(--accent-fg);
    font-size: 12.5px; font-weight: 600; font-family: inherit; cursor: pointer;
  }
  button.primary:hover { filter: brightness(1.06); }
  button.secondary {
    height: 30px; padding: 0 12px; border-radius: 6px;
    border: 1px solid var(--border-ui); background: transparent; color: var(--fg);
    font-size: 12.5px; font-family: inherit; cursor: pointer;
  }
  button.secondary:hover { background: var(--hover); }
  button:disabled, input:disabled, select:disabled { opacity: 0.45; cursor: not-allowed; }
  #status { margin-left: auto; font-size: 12px; color: var(--pill-fg); font-weight: 500; }
</style>
</head>
<body>
<div class="wrap">
  <div class="global-grid">
    <div class="opt-row">
      <span class="opt-label" id="lbl-depth"></span>
      <div class="depth-ctrl">
        <div class="qlinks">
          <button type="button" class="qlink" data-depth="15" id="q-15"></button>
          <button type="button" class="qlink" data-depth="0" id="q-0"></button>
          <button type="button" class="qlink" data-depth="100" id="q-100"></button>
        </div>
        <input id="r-depth" type="range" min="0" max="100" step="1" />
        <div class="num-unit">
          <input id="n-depth" type="number" min="0" max="100" step="1" />
          <span class="unit">%</span>
        </div>
      </div>
    </div>

    <div class="deps" id="deps">
      <div class="opt-row">
        <span class="opt-label" id="lbl-walls"></span>
        <div class="num-unit">
          <input id="n-walls" type="number" min="2" max="100" step="2" />
          <span class="unit" id="unit-walls"></span>
        </div>
      </div>

      <div class="opt-row">
        <span class="opt-label" id="lbl-smooth"></span>
        <label class="switch">
          <input id="c-smooth" type="checkbox" />
          <span class="switch-track"></span>
        </label>
      </div>

      <div class="opt-row">
        <span class="opt-label" id="lbl-base"></span>
        <div class="base-wrap">
          <span id="base-swatch" class="swatch follow"></span>
          <select id="s-base"></select>
        </div>
      </div>
    </div>
  </div>

  <div class="fil-section" id="fil-section" style="display:none;">
    <button type="button" class="fil-toggle" id="fil-toggle" aria-expanded="false">
      <span class="fil-toggle-left">
        <span class="fil-chevron">▶</span>
        <span id="lbl-filaments"></span>
        <span class="fil-badge" id="lbl-fil-beta"></span>
      </span>
      <span class="obj-count" id="fil-count"></span>
    </button>
    <div class="fil-list" id="fil-list"></div>
  </div>

  <div class="obj-section" id="obj-section" style="display:none;">
    <div class="obj-head">
      <span class="obj-title" id="lbl-objects"></span>
      <span class="obj-count" id="obj-count"></span>
    </div>
    <div class="obj-list" id="obj-list"></div>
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
    depth: "涂色深度",
    tipDepth: "按截面局部粗细限制侧面涂色深度。100% 为原样关闭；常规推荐 ≤15%；透明/半透明件推荐直接设 0%。",
    q15: "15%", q0: "0%", q100: "100%",
    walls: "涂色最小墙壁层数",
    tipWalls: "正偶数 2-100（2 = 1 圈闭合墙，4 = 2 圈闭合墙），自动随当前喷嘴与壁线宽换算。",
    unitWalls: "线",
    smooth: "涂色平滑层间过渡",
    tipSmooth: "沿 Z 轴双曲线平滑过渡涂色深度（32 层封顶），消除硬色阶且不突破最小墙厚。",
    base: "涂色基色",
    tipBase: "0 = 跟随对象默认耗材；指定第 k 号耗材作内芯（须已存在于该对象上）。",
    followObj: "跟随对象",
    slotLabel: function (s, lbl) { return "#" + s + " " + (lbl || ("耗材 " + s)); },
    filaments: "按颜色区分深度",
    filBeta: "测试版",
    tipFilaments: "可选：为单个耗材槽位单独设置涂色深度（如深色设 0% 防透影，浅色设 30%~100% 保遮盖）；未设置则跟随全局深度。",
    objects: "单对象设置",
    customCount: function (n) { return n + " 个已自定义"; },
    colObj: "对象", colDepth: "深度", colWalls: "墙线", colSmooth: "平滑", colBase: "基色",
    resetRow: "恢复跟随全局",
    save: "保存", restore: "恢复默认", useGlobal: "使用全局设置", saved: "已保存 ✓"
  } : {
    depth: "Paint depth",
    tipDepth: "Limit side paint depth as % of local thickness. 100% = disabled; ≤15% recommended; 0% for translucent prints.",
    q15: "15%", q0: "0%", q100: "100%",
    walls: "Paint minimum wall lines",
    tipWalls: "Even integer in [2, 100] (2 = 1 closed loop), scaling automatically with wall line width.",
    unitWalls: "lines",
    smooth: "Smooth paint depth transition",
    tipSmooth: "Dual-curve Z-axis smoothing (32-layer cap) without violating minimum wall thickness.",
    base: "Paint base filament",
    tipBase: "0 = follow object default; pick slot k to override interior core (must already exist on the object).",
    followObj: "Follow object",
    slotLabel: function (s, lbl) { return "#" + s + " " + (lbl || ("Slot " + s)); },
    filaments: "Per-filament depth",
    filBeta: "Beta",
    tipFilaments: "Optional: set individual paint depth per filament slot (e.g. 0% for dark colors to prevent bleed, higher/100% for weak-opacity colors); unset slots follow global depth.",
    objects: "Per-object overrides",
    customCount: function (n) { return n + " custom"; },
    colObj: "Object", colDepth: "Depth", colWalls: "Walls", colSmooth: "Smooth", colBase: "Base",
    resetRow: "Follow global",
    save: "Save", restore: "Restore defaults", useGlobal: "Use global", saved: "Saved ✓"
  };

  function el(id) { return document.getElementById(id); }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function numOr(v, fallback) {
    if (v === null || v === undefined || typeof v === "boolean") return fallback;
    var s = (typeof v === "string") ? v.trim() : v;
    if (s === "") return fallback;
    var n = Number(s);
    return Number.isFinite(n) ? n : fallback;
  }
  function parseBool(v, fallback) {
    if (typeof v === "boolean") return v;
    if (typeof v === "number") return Number.isFinite(v) ? (v !== 0) : !!fallback;
    if (typeof v === "string") {
      var s = v.trim().toLowerCase();
      if (s === "1" || s === "true" || s === "yes" || s === "on") return true;
      if (s === "0" || s === "false" || s === "no" || s === "off" || s === "") return false;
      var n = Number(s);
      if (Number.isFinite(n)) return n !== 0;
    }
    return !!fallback;
  }
  function evenWalls(v) {
    v = Math.round(numOr(v, 2));
    if (v < 2) return 2;
    if (v >= 100) return 100;
    return (v % 2) ? v + 1 : v;
  }
  function normBase(v, fallback) {
    var n = Math.round(numOr(v, fallback));
    return n < 0 ? 0 : n;
  }

  el("lbl-depth").textContent = T.depth;   el("lbl-depth").title = T.tipDepth;
  el("q-15").textContent = T.q15;          el("q-0").textContent = T.q0; el("q-100").textContent = T.q100;
  el("lbl-walls").textContent = T.walls;   el("lbl-walls").title = T.tipWalls;
  el("unit-walls").textContent = T.unitWalls;
  el("lbl-smooth").textContent = T.smooth; el("lbl-smooth").title = T.tipSmooth;
  el("lbl-base").textContent = T.base;     el("lbl-base").title = T.tipBase;
  el("lbl-filaments").textContent = T.filaments;
  el("lbl-fil-beta").textContent = T.filBeta;
  el("fil-toggle").title = T.tipFilaments;
  el("lbl-objects").textContent = T.objects;
  el("save").textContent = T.save;

  var plateObjects = Array.isArray(SCENE.objects) ? SCENE.objects : [];
  var filaments = Array.isArray(SCENE.filaments) ? SCENE.filaments : [];
  var slotCount = filaments.length;
  var filamentBySlot = {};
  filaments.forEach(function (f) { filamentBySlot[Number(f.slot)] = f; });

  var state = {
    global: { depth_percent: 15, min_walls: 2, smooth_transition: true, base_filament: 0 },
    filamentDepths: {},       // slot string ("1", "2", ...) currently on plate -> depth_percent
    extraFilamentDepths: {},  // slot strings beyond current plate filament count (preserved losslessly)
    overrides: {},  // exact object name -> { depth_percent, min_walls, smooth_transition, base_filament }
    extraMap: {},   // exact object names not currently on plate (preserved losslessly)
    extraLines: []  // legacy wildcard/comment lines
  };
  var pendingSave = false;
  var filPanelTouched = false;

  function fillBaseSelect(sel, selectedVal) {
    sel.innerHTML = "";
    var o0 = document.createElement("option");
    o0.value = "0";
    o0.textContent = T.followObj;
    sel.appendChild(o0);
    var selSlot = normBase(selectedVal, 0);
    var n = Math.max(slotCount, selSlot);
    for (var s = 1; s <= n; s++) {
      var info = filamentBySlot[s];
      var opt = document.createElement("option");
      opt.value = String(s);
      opt.textContent = T.slotLabel(s, info && info.label);
      sel.appendChild(opt);
    }
    sel.value = String(selSlot);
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

  function normalizeEntry(raw, base) {
    return {
      depth_percent: clamp(numOr(raw.depth_percent, base.depth_percent), 0, 100),
      min_walls: evenWalls(numOr(raw.min_walls, base.min_walls)),
      smooth_transition: parseBool(raw.smooth_transition, base.smooth_transition),
      base_filament: normBase(raw.base_filament, base.base_filament)
    };
  }

  function parseLegacyOverridesText(raw) {
    var overrides = {};
    var extraLines = [];
    var plateByLower = {};
    plateObjects.forEach(function (o) {
      var lk = o.name.trim().toLowerCase();
      if (!plateByLower[lk]) plateByLower[lk] = [];
      plateByLower[lk].push(o.name);
    });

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
      var matches = plateByLower[key];
      if (!matches || matches.length !== 1) {
        extraLines.push(origLine);
        return;
      }
      var entry = {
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
          var d = numOr(v, NaN); if (Number.isFinite(d)) entry.depth_percent = clamp(d, 0, 100);
        } else if (k === "walls" || k === "min_walls") {
          var w = numOr(v, NaN); if (Number.isFinite(w)) entry.min_walls = evenWalls(w);
        } else if (k === "smooth" || k === "smooth_transition") {
          entry.smooth_transition = parseBool(v, entry.smooth_transition);
        } else if (k === "base" || k === "base_filament") {
          var b = numOr(v, NaN); if (Number.isFinite(b)) entry.base_filament = normBase(b, entry.base_filament);
        }
      });
      overrides[matches[0]] = entry;
    });
    return { overrides: overrides, extraLines: extraLines };
  }

  function serializeOverridesMap() {
    var out = {};
    Object.keys(state.extraMap).forEach(function (k) {
      out[k] = state.extraMap[k];
    });
    plateObjects.forEach(function (o) {
      var ov = state.overrides[o.name];
      if (!ov) return;
      out[o.name] = {
        depth_percent: clamp(numOr(ov.depth_percent, state.global.depth_percent), 0, 100),
        min_walls: evenWalls(numOr(ov.min_walls, state.global.min_walls)),
        smooth_transition: !!ov.smooth_transition,
        base_filament: normBase(ov.base_filament, state.global.base_filament)
      };
    });
    return out;
  }

  var filControls = {}; // slot string -> { row, inp, qbtns }
  var rowControls = {}; // exact object name -> { row, depth, walls, smooth, base, sw }

  function hasActiveFilamentOverride() {
    var keys = Object.keys(state.filamentDepths);
    for (var i = 0; i < keys.length; i++) {
      if (Number(state.filamentDepths[keys[i]]) < 100) return true;
    }
    var extraKeys = Object.keys(state.extraFilamentDepths);
    for (var j = 0; j < extraKeys.length; j++) {
      if (Number(state.extraFilamentDepths[extraKeys[j]]) < 100) return true;
    }
    return false;
  }

  function serializeFilamentDepths() {
    var out = {};
    Object.keys(state.extraFilamentDepths).forEach(function (k) {
      out[k] = clamp(numOr(state.extraFilamentDepths[k], state.global.depth_percent), 0, 100);
    });
    Object.keys(state.filamentDepths).forEach(function (k) {
      out[k] = clamp(numOr(state.filamentDepths[k], state.global.depth_percent), 0, 100);
    });
    return out;
  }

  function updateFilamentCount() {
    var n = Object.keys(state.filamentDepths).length;
    var cEl = el("fil-count");
    if (n > 0) {
      cEl.textContent = T.customCount(n);
      cEl.style.display = "inline-block";
    } else {
      cEl.style.display = "none";
    }
  }

  function syncFollowFilamentRowsToGlobal() {
    filaments.forEach(function (f) {
      var key = String(Number(f.slot));
      if (Object.prototype.hasOwnProperty.call(state.filamentDepths, key)) return;
      var fc = filControls[key];
      if (!fc) return;
      fc.inp.value = String(state.global.depth_percent);
      fc.qbtns.forEach(function (b) { b.classList.remove("active"); });
    });
  }

  function setFilamentSectionOpen(open) {
    var sec = el("fil-section");
    sec.classList.toggle("is-open", !!open);
    el("fil-toggle").setAttribute("aria-expanded", open ? "true" : "false");
  }

  function renderFilamentList() {
    var sec = el("fil-section");
    if (!filaments.length) {
      sec.style.display = "none";
      return;
    }
    sec.style.display = "block";
    var list = el("fil-list");
    list.innerHTML = "";
    filControls = {};
    var ro = !!context.readOnly;

    filaments.forEach(function (f) {
      var slotNum = Number(f.slot);
      var key = String(slotNum);
      var hasOv = Object.prototype.hasOwnProperty.call(state.filamentDepths, key);
      var curVal = hasOv ? state.filamentDepths[key] : state.global.depth_percent;

      var row = document.createElement("div");
      row.className = "fil-row" + (hasOv ? " is-custom" : "");

      var cName = document.createElement("div");
      cName.className = "obj-name-wrap";
      var dot = document.createElement("span");
      dot.className = "obj-dot";
      var sw = document.createElement("span");
      updateSwatch(sw, slotNum);
      var nm = document.createElement("span");
      nm.className = "obj-name";
      var lblText = T.slotLabel(slotNum, f.label);
      nm.textContent = lblText;
      nm.title = lblText;
      cName.appendChild(dot);
      cName.appendChild(sw);
      cName.appendChild(nm);
      row.appendChild(cName);

      var qWrap = document.createElement("div");
      qWrap.className = "cell-ctrl qlinks";
      var qbtns = [];
      [0, 15, 100].forEach(function (preset) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "qlink" + (hasOv && Number(curVal) === preset ? " active" : "");
        b.textContent = preset + "%";
        b.disabled = ro;
        qWrap.appendChild(b);
        qbtns.push(b);
      });
      row.appendChild(qWrap);

      var cDepth = document.createElement("div");
      cDepth.className = "cell-ctrl num-unit";
      var inp = document.createElement("input");
      inp.type = "number"; inp.min = "0"; inp.max = "100"; inp.step = "1";
      inp.value = String(curVal);
      inp.disabled = ro;
      var uPct = document.createElement("span"); uPct.className = "unit"; uPct.textContent = "%";
      cDepth.appendChild(inp); cDepth.appendChild(uPct);
      row.appendChild(cDepth);

      var btnReset = document.createElement("button");
      btnReset.type = "button";
      btnReset.className = "btn-reset-row";
      btnReset.textContent = "↺";
      btnReset.title = T.resetRow;
      btnReset.disabled = ro;
      row.appendChild(btnReset);

      function updateQActive(val, isCustom) {
        qbtns.forEach(function (b, idx) {
          var preset = [0, 15, 100][idx];
          b.classList.toggle("active", !!isCustom && Number(val) === preset);
        });
      }

      function setCustomDepth(val, syncInput) {
        var clamped = clamp(val, 0, 100);
        state.filamentDepths[key] = clamped;
        row.classList.add("is-custom");
        if (syncInput) inp.value = String(clamped);
        updateQActive(clamped, true);
        updateFilamentCount();
        el("deps").classList.toggle("hidden", state.global.depth_percent >= 100 && !hasActiveFilamentOverride());
        pendingSave = false;
        el("status").textContent = "";
      }

      qbtns.forEach(function (b, idx) {
        var preset = [0, 15, 100][idx];
        b.addEventListener("click", function () {
          if (ro) return;
          setCustomDepth(preset, true);
        });
      });

      inp.addEventListener("input", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) return;
        setCustomDepth(d, false);
      });
      inp.addEventListener("blur", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) {
          this.value = String(Object.prototype.hasOwnProperty.call(state.filamentDepths, key) ? state.filamentDepths[key] : state.global.depth_percent);
          return;
        }
        setCustomDepth(d, true);
      });
      btnReset.addEventListener("click", function () {
        delete state.filamentDepths[key];
        row.classList.remove("is-custom");
        inp.value = String(state.global.depth_percent);
        updateQActive(state.global.depth_percent, false);
        updateFilamentCount();
        el("deps").classList.toggle("hidden", state.global.depth_percent >= 100 && !hasActiveFilamentOverride());
        pendingSave = false;
        el("status").textContent = "";
      });

      list.appendChild(row);
      filControls[key] = { row: row, inp: inp, qbtns: qbtns };
    });

    updateFilamentCount();
    if (!filPanelTouched) {
      setFilamentSectionOpen(Object.keys(state.filamentDepths).length > 0);
    }
  }

  function updateCustomCount() {
    var n = Object.keys(state.overrides).length;
    var cEl = el("obj-count");
    if (n > 0) {
      cEl.textContent = T.customCount(n);
      cEl.style.display = "inline-block";
    } else {
      cEl.style.display = "none";
    }
  }

  function syncFollowRowsToGlobal() {
    plateObjects.forEach(function (o) {
      var key = o.name;
      if (Object.prototype.hasOwnProperty.call(state.overrides, key)) return;
      var rc = rowControls[key];
      if (!rc) return;
      rc.depth.value = String(state.global.depth_percent);
      rc.walls.value = String(state.global.min_walls);
      rc.smooth.checked = !!state.global.smooth_transition;
      rc.base.value = String(state.global.base_filament);
      updateSwatch(rc.sw, state.global.base_filament);
    });
  }

  function renderObjectList() {
    var sec = el("obj-section");
    if (!plateObjects.length) {
      sec.style.display = "none";
      return;
    }
    sec.style.display = "block";
    var list = el("obj-list");
    list.innerHTML = "";
    rowControls = {};
    var ro = !!context.readOnly;

    var head = document.createElement("div");
    head.className = "obj-colhead";
    [T.colObj, T.colDepth, T.colWalls, T.colSmooth, T.colBase, ""].forEach(function (label, i) {
      var sp = document.createElement("span");
      sp.textContent = label;
      if (i === 3) sp.style.textAlign = "center";
      head.appendChild(sp);
    });
    list.appendChild(head);

    plateObjects.forEach(function (o) {
      var key = o.name;
      var ov = Object.prototype.hasOwnProperty.call(state.overrides, key) ? state.overrides[key] : null;
      var val = ov || state.global;

      var row = document.createElement("div");
      row.className = "obj-row" + (ov ? " is-custom" : "");

      // Col 1: status dot + extruder swatch + name
      var cName = document.createElement("div");
      cName.className = "obj-name-wrap";
      var dot = document.createElement("span");
      dot.className = "obj-dot";
      var objSw = document.createElement("span");
      updateSwatch(objSw, o.extruder || 1);
      var nm = document.createElement("span");
      nm.className = "obj-name";
      nm.textContent = o.name;
      nm.title = o.name;
      cName.appendChild(dot);
      cName.appendChild(objSw);
      cName.appendChild(nm);
      row.appendChild(cName);

      // Col 2: depth %
      var cDepth = document.createElement("div");
      cDepth.className = "cell-ctrl num-unit";
      var inpD = document.createElement("input");
      inpD.type = "number"; inpD.min = "0"; inpD.max = "100"; inpD.step = "1";
      inpD.value = String(val.depth_percent);
      inpD.disabled = ro;
      var uPct = document.createElement("span"); uPct.className = "unit"; uPct.textContent = "%";
      cDepth.appendChild(inpD); cDepth.appendChild(uPct);
      row.appendChild(cDepth);

      // Col 3: walls
      var cWalls = document.createElement("div");
      cWalls.className = "cell-ctrl";
      var inpW = document.createElement("input");
      inpW.type = "number"; inpW.min = "2"; inpW.max = "100"; inpW.step = "2";
      inpW.value = String(val.min_walls);
      inpW.disabled = ro;
      cWalls.appendChild(inpW);
      row.appendChild(cWalls);

      // Col 4: smooth switch
      var cSm = document.createElement("div");
      cSm.className = "cell-ctrl";
      cSm.style.textAlign = "center";
      var swLbl = document.createElement("label");
      swLbl.className = "switch";
      var inpS = document.createElement("input");
      inpS.type = "checkbox"; inpS.checked = !!val.smooth_transition; inpS.disabled = ro;
      var trk = document.createElement("span"); trk.className = "switch-track";
      swLbl.appendChild(inpS); swLbl.appendChild(trk);
      cSm.appendChild(swLbl);
      row.appendChild(cSm);

      // Col 5: base filament
      var cBase = document.createElement("div");
      cBase.className = "cell-ctrl base-wrap";
      var swB = document.createElement("span");
      var selB = document.createElement("select");
      fillBaseSelect(selB, val.base_filament);
      updateSwatch(swB, val.base_filament);
      selB.disabled = ro;
      cBase.appendChild(swB); cBase.appendChild(selB);
      row.appendChild(cBase);

      // Col 6: one-click revert to global
      var btnReset = document.createElement("button");
      btnReset.type = "button";
      btnReset.className = "btn-reset-row";
      btnReset.textContent = "↺";
      btnReset.title = T.resetRow;
      btnReset.disabled = ro;
      row.appendChild(btnReset);

      function currentOrGlobal() {
        return Object.prototype.hasOwnProperty.call(state.overrides, key) ? state.overrides[key] : state.global;
      }

      function markCustom(patch) {
        var prev = currentOrGlobal();
        state.overrides[key] = {
          depth_percent: patch && patch.depth_percent !== undefined ? patch.depth_percent : prev.depth_percent,
          min_walls: patch && patch.min_walls !== undefined ? patch.min_walls : prev.min_walls,
          smooth_transition: patch && patch.smooth_transition !== undefined ? patch.smooth_transition : prev.smooth_transition,
          base_filament: patch && patch.base_filament !== undefined ? patch.base_filament : prev.base_filament
        };
        row.classList.add("is-custom");
        updateCustomCount();
        pendingSave = false;
        el("status").textContent = "";
      }

      inpD.addEventListener("input", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) return;
        markCustom({ depth_percent: clamp(d, 0, 100) });
      });
      inpD.addEventListener("blur", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) {
          this.value = String(currentOrGlobal().depth_percent);
          return;
        }
        var clamped = clamp(d, 0, 100);
        this.value = String(clamped);
        markCustom({ depth_percent: clamped });
      });
      inpW.addEventListener("input", function () {
        var w = numOr(this.value, NaN);
        if (!Number.isFinite(w)) return;
        markCustom({ min_walls: evenWalls(w) });
      });
      inpW.addEventListener("change", function () {
        var w = numOr(this.value, NaN);
        if (!Number.isFinite(w)) {
          this.value = String(currentOrGlobal().min_walls);
          return;
        }
        var ev = evenWalls(w);
        this.value = String(ev);
        markCustom({ min_walls: ev });
      });
      inpW.addEventListener("blur", function () {
        var w = numOr(this.value, NaN);
        if (!Number.isFinite(w)) {
          this.value = String(currentOrGlobal().min_walls);
        }
      });
      inpS.addEventListener("change", function () {
        markCustom({ smooth_transition: !!this.checked });
      });
      selB.addEventListener("change", function () {
        var b = normBase(this.value, 0);
        updateSwatch(swB, b);
        markCustom({ base_filament: b });
      });
      btnReset.addEventListener("click", function () {
        delete state.overrides[key];
        row.classList.remove("is-custom");
        inpD.value = String(state.global.depth_percent);
        inpW.value = String(state.global.min_walls);
        inpS.checked = !!state.global.smooth_transition;
        selB.value = String(state.global.base_filament);
        updateSwatch(swB, state.global.base_filament);
        updateCustomCount();
        pendingSave = false;
        el("status").textContent = "";
      });

      list.appendChild(row);
      rowControls[key] = { row: row, depth: inpD, walls: inpW, smooth: inpS, base: selB, sw: swB };
    });

    updateCustomCount();
  }

  function refreshGlobalUI(skipDepthInput) {
    var d = state.global.depth_percent;
    el("r-depth").value = d;
    if (!skipDepthInput) el("n-depth").value = d;
    el("n-walls").value = state.global.min_walls;
    el("c-smooth").checked = !!state.global.smooth_transition;
    fillBaseSelect(el("s-base"), state.global.base_filament);
    updateSwatch(el("base-swatch"), state.global.base_filament);

    el("deps").classList.toggle("hidden", d >= 100 && !hasActiveFilamentOverride());
    document.querySelectorAll(".qlink[data-depth]").forEach(function (btn) {
      btn.classList.toggle("active", Number(btn.dataset.depth) === Number(d));
    });
    syncFollowFilamentRowsToGlobal();
    syncFollowRowsToGlobal();
  }

  function load(cfg) {
    var c = Object.assign({}, DEFAULTS, cfg || {});
    state.global = {
      depth_percent: clamp(numOr(c.depth_percent, DEFAULTS.depth_percent), 0, 100),
      min_walls: evenWalls(numOr(c.min_walls, DEFAULTS.min_walls)),
      smooth_transition: parseBool(c.smooth_transition, !!DEFAULTS.smooth_transition),
      base_filament: normBase(c.base_filament, DEFAULTS.base_filament)
    };

    state.filamentDepths = {};
    state.extraFilamentDepths = {};
    if (c.filament_depth_overrides && typeof c.filament_depth_overrides === "object" && !Array.isArray(c.filament_depth_overrides)) {
      Object.keys(c.filament_depth_overrides).forEach(function (k) {
        if (!/^\d+$/.test(String(k).trim())) return;
        var slot = Number(k);
        if (!Number.isInteger(slot) || slot <= 0) return;
        var d = numOr(c.filament_depth_overrides[k], NaN);
        if (!Number.isFinite(d)) return;
        var sk = String(slot);
        var clamped = clamp(d, 0, 100);
        if (filamentBySlot[slot]) {
          state.filamentDepths[sk] = clamped;
        } else {
          state.extraFilamentDepths[sk] = clamped;
        }
      });
    }

    var parsedLegacy = parseLegacyOverridesText(typeof c.object_overrides === "string" ? c.object_overrides : "");
    state.overrides = parsedLegacy.overrides;
    state.extraLines = parsedLegacy.extraLines;
    state.extraMap = {};

    var plateSet = {};
    plateObjects.forEach(function (o) { plateSet[o.name] = true; });
    if (c.object_overrides_map && typeof c.object_overrides_map === "object" && !Array.isArray(c.object_overrides_map)) {
      Object.keys(c.object_overrides_map).forEach(function (k) {
        var raw = c.object_overrides_map[k];
        if (!raw || typeof raw !== "object" || Array.isArray(raw)) return;
        var norm = normalizeEntry(raw, state.global);
        if (plateSet[k]) {
          state.overrides[k] = norm;
        } else {
          state.extraMap[k] = norm;
        }
      });
    }

    var ro = !!context.readOnly;
    ["r-depth", "n-depth", "n-walls", "c-smooth", "s-base", "save"].forEach(function (id) {
      el(id).disabled = ro;
    });
    refreshGlobalUI(false);
    renderFilamentList();
    renderObjectList();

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
      filament_depth_overrides: serializeFilamentDepths(),
      object_overrides: state.extraLines.join("\n"),
      object_overrides_map: serializeOverridesMap()
    };
  }

  el("fil-toggle").addEventListener("click", function () {
    filPanelTouched = true;
    var open = !el("fil-section").classList.contains("is-open");
    setFilamentSectionOpen(open);
  });

  el("r-depth").addEventListener("input", function () {
    var d = numOr(this.value, NaN);
    if (!Number.isFinite(d)) return;
    state.global.depth_percent = clamp(d, 0, 100);
    refreshGlobalUI(false);
    pendingSave = false;
    el("status").textContent = "";
  });
  el("n-depth").addEventListener("input", function () {
    var d = numOr(this.value, NaN);
    if (!Number.isFinite(d)) return;
    state.global.depth_percent = clamp(d, 0, 100);
    refreshGlobalUI(true);
    pendingSave = false;
    el("status").textContent = "";
  });
  el("n-depth").addEventListener("blur", function () {
    var d = numOr(this.value, NaN);
    if (!Number.isFinite(d)) {
      this.value = String(state.global.depth_percent);
      return;
    }
    state.global.depth_percent = clamp(d, 0, 100);
    refreshGlobalUI(false);
  });
  el("n-walls").addEventListener("change", function () {
    var w = numOr(this.value, NaN);
    if (!Number.isFinite(w)) {
      this.value = String(state.global.min_walls);
      return;
    }
    state.global.min_walls = evenWalls(w);
    refreshGlobalUI(false);
    pendingSave = false;
    el("status").textContent = "";
  });
  el("n-walls").addEventListener("blur", function () {
    var w = numOr(this.value, NaN);
    if (!Number.isFinite(w)) {
      this.value = String(state.global.min_walls);
    }
  });
  el("c-smooth").addEventListener("change", function () {
    state.global.smooth_transition = !!this.checked;
    syncFollowRowsToGlobal();
    pendingSave = false;
    el("status").textContent = "";
  });
  el("s-base").addEventListener("change", function () {
    state.global.base_filament = normBase(this.value, 0);
    updateSwatch(el("base-swatch"), state.global.base_filament);
    syncFollowRowsToGlobal();
    pendingSave = false;
    el("status").textContent = "";
  });

  document.querySelectorAll(".qlink[data-depth]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (context.readOnly) return;
      state.global.depth_percent = clamp(numOr(btn.dataset.depth, 15), 0, 100);
      refreshGlobalUI(false);
      pendingSave = false;
      el("status").textContent = "";
    });
  });

  el("save").addEventListener("click", function () {
    pendingSave = true;
    if (host && host.saveConfig) host.saveConfig(buildPayload());
  });
  el("restore").addEventListener("click", function () {
    pendingSave = false;
    if (host && host.restoreDefaults) host.restoreDefaults();
  });

  load((host && host.getConfig) ? host.getConfig() : DEFAULTS);
  if (host && host.onConfig) {
    host.onConfig(function (cfg) {
      if (host.getContext) context = host.getContext();
      load(cfg);
      if (pendingSave) {
        pendingSave = false;
        el("status").textContent = T.saved;
      }
    });
  }
})();
</script>
</body>
</html>
"""


_HOST_BRIDGE_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_PLACEHOLDER_RE = re.compile(r"__PLUGIN_DEFAULTS__|__SCENE_DATA__|__HOST_BRIDGE__")


def _safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for inline <script> injection."""
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_config_ui(
    defaults: dict[str, Any] | None = None,
    host_bridge: str = "orca",
    scene_data: dict[str, Any] | None = None,
) -> str:
    """Render the embedded HTML config panel bound to `window.<host_bridge>`."""
    if not _HOST_BRIDGE_RE.match(host_bridge):
        raise ValueError(f"Invalid host_bridge identifier: {host_bridge!r}")
    cfg = defaults if defaults is not None else DEFAULTS
    scene = scene_data if scene_data is not None else {"objects": [], "filaments": [], "language": ""}
    replacements = {
        "__PLUGIN_DEFAULTS__": _safe_json_for_script(cfg),
        "__SCENE_DATA__": _safe_json_for_script(scene),
        "__HOST_BRIDGE__": host_bridge,
    }
    return _PLACEHOLDER_RE.sub(lambda m: replacements[m.group(0)], _CONFIG_UI_TEMPLATE)
