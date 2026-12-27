"""Minimalist native-style HTML configuration panel generator.

Layout (auto-matches ZH / EN and OrcaSlicer Light / Dark themes):
  1. Global 4 options (`Paint depth`, `Paint minimum wall lines`, `Smooth paint depth transition`,
     `Paint base filament`) + `Per-filament depth` toggle switch.
  2. When `Per-filament depth` is ON, the Global Per-Filament Table appears directly below:
       - Row 1 (gray read-only): Global parameters (`depth_percent`, `min_walls`)
       - Rows 2..N (one per filament slot, with color swatch):
           `Follow global` switch | `Paint depth (%)` input | `Min wall lines` input
  3. Per-Object Table (every object on the current plate):
       - Each object row:
           Object name | `Follow global` switch | `Paint depth (%)` | `Min wall lines` |
           `Smooth` switch | `Base filament` select | `Per-filament` switch
       - When an object's `Per-filament` switch is ON, indented filament sub-rows appear
         directly underneath that row:
           Filament slot (with color swatch) | `Follow prev table` switch |
           `Paint depth (%)` | `Min wall lines`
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
    --ref-row: #eef1f5;
    --sub-bg: #fafbfc;
    --input-bg: #ffffff;
    --hover: #eef2f5;
    --border-ui: #d0d7de;
    --divider: #eaeef2;
    --active-row: rgba(0, 150, 136, 0.06);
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
    --ref-row: #2d333d;
    --sub-bg: #1f242b;
    --input-bg: #1c2128;
    --hover: #323842;
    --border-ui: #444c56;
    --divider: #333a44;
    --active-row: rgba(0, 168, 150, 0.11);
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
      --ref-row: #2d333d;
      --sub-bg: #1f242b;
      --input-bg: #1c2128;
      --hover: #323842;
      --border-ui: #444c56;
      --divider: #333a44;
      --active-row: rgba(0, 168, 150, 0.11);
      --pill-bg: rgba(0, 168, 150, 0.18);
      --pill-fg: #5eead4;
    }
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    padding: 16px 18px 18px;
    font-family: var(--font);
    font-size: 13px;
    color: var(--fg);
    background: var(--bg);
    line-height: 1.4;
  }

  .wrap { max-width: 780px; }

  /* Top global block */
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
  .switch input:disabled + .switch-track { opacity: 0.45; cursor: not-allowed; }

  .switch.sm .switch-track { width: 28px; height: 16px; border-radius: 8px; }
  .switch.sm .switch-track::after { width: 12px; height: 12px; }
  .switch.sm input:checked + .switch-track::after { transform: translateX(12px); }

  .base-wrap { display: inline-flex; align-items: center; gap: 6px; min-width: 0; }
  #s-base { min-width: 170px; max-width: 220px; }

  .swatch {
    display: inline-block; width: 11px; height: 11px;
    border-radius: 50%; border: 1px solid var(--border-ui); flex-shrink: 0;
  }
  .swatch.follow { background: linear-gradient(135deg, #c8d1da 50%, transparent 50%); }

  /* Global Per-Filament Table */
  .fil-table-wrap {
    margin-top: 8px;
    border: 1px solid var(--divider);
    border-radius: 7px;
    overflow: hidden;
  }
  .fil-table-wrap.hidden { display: none; }

  .fil-colhead, .fil-row {
    display: grid;
    grid-template-columns: minmax(170px, 1fr) 76px 94px 86px;
    align-items: center;
    gap: 8px;
    padding: 6px 10px;
  }
  .fil-colhead {
    background: var(--surface);
    border-bottom: 1px solid var(--divider);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--muted);
  }
  .fil-row {
    border-bottom: 1px solid var(--divider);
    transition: background 0.12s;
  }
  .fil-row:last-child { border-bottom: none; }
  .fil-row.ref-global {
    background: var(--ref-row);
    color: var(--muted);
    font-weight: 500;
  }
  .fil-row.is-custom { background: var(--active-row); }
  .fil-row:not(.ref-global):not(.is-custom):hover { background: var(--surface); }
  .fil-row input[type="number"] { width: 54px; height: 25px; padding: 0 5px; font-size: 12px; text-align: right; }
  .ref-val { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }
  .center { text-align: center; justify-self: center; }

  /* Per-Object Table */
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
    overflow-x: auto;
    overflow-y: hidden;
  }
  .obj-colhead, .obj-row {
    display: grid;
    grid-template-columns: minmax(88px, 1fr) 48px 64px 48px 36px 110px 44px;
    min-width: 492px;
    align-items: center;
    gap: 6px;
    padding: 6px 8px;
  }
  .obj-colhead {
    background: var(--surface);
    border-bottom: 1px solid var(--divider);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--muted);
    white-space: nowrap;
  }
  .obj-group {
    border-bottom: 1px solid var(--divider);
  }
  .obj-group:last-child { border-bottom: none; }

  .obj-row { transition: background 0.12s; }
  .obj-row:hover { background: var(--surface); }
  .obj-row.is-custom { background: var(--active-row); }

  .name-wrap {
    display: flex; align-items: center; gap: 6px; min-width: 0;
  }
  .row-name {
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-size: 12.5px; font-weight: 500;
  }
  .obj-row input[type="number"] { width: 44px; height: 25px; padding: 0 4px; font-size: 12px; text-align: right; }
  .obj-row select { height: 25px; padding: 0 4px; font-size: 12px; width: 92px; }

  /* Object Per-Filament Sub-rows */
  .obj-subwrap {
    background: var(--sub-bg);
    border-top: 1px dashed var(--divider);
    border-left: 3px solid var(--accent);
    padding: 4px 0 4px 12px;
  }
  .obj-subwrap.hidden { display: none; }
  .sub-colhead, .sub-row {
    display: grid;
    grid-template-columns: minmax(160px, 1fr) 76px 94px 86px;
    align-items: center;
    gap: 8px;
    padding: 4px 10px;
  }
  .sub-colhead {
    font-size: 11px;
    font-weight: 600;
    color: var(--muted);
    border-bottom: 1px solid var(--divider);
  }
  .sub-row {
    border-bottom: 1px solid var(--divider);
  }
  .sub-row:last-child { border-bottom: none; }
  .sub-row.is-custom { background: var(--active-row); }
  .sub-row input[type="number"] { width: 54px; height: 24px; padding: 0 5px; font-size: 12px; text-align: right; }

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

    <div class="opt-row" id="row-per-fil" style="display:none;">
      <span class="opt-label" id="lbl-per-fil"></span>
      <label class="switch">
        <input id="c-per-fil" type="checkbox" />
        <span class="switch-track"></span>
      </label>
    </div>
  </div>

  <div class="fil-table-wrap hidden" id="fil-table"></div>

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
    perFil: "按耗材区分深度",
    tipPerFil: "开启后可按耗材槽位分别设置涂色深度与最小墙数（未单独设置的槽位跟随全局）。",
    globalRef: "全局参数",
    colSlot: "耗材槽位",
    colFollowGlobal: "跟随全局",
    colFollowPrev: "跟随前表",
    colDepthFull: "涂色深度",
    colWallsFull: "最小墙数",
    followObj: "跟随对象",
    slotLabel: function (s, lbl) { return "#" + s + " " + (lbl || ("耗材 " + s)); },
    objects: "单对象设置",
    customCount: function (n) { return n + " 个已自定义"; },
    colObj: "对象", colDepth: "深度", colWalls: "墙线", colSmooth: "平滑", colBase: "基色", colPerFil: "按耗材",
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
    perFil: "Per-filament depth",
    tipPerFil: "Enable to set individual paint depth and minimum wall lines per filament slot.",
    globalRef: "Global",
    colSlot: "Filament slot",
    colFollowGlobal: "Follow global",
    colFollowPrev: "Follow table",
    colDepthFull: "Paint depth",
    colWallsFull: "Min walls",
    followObj: "Follow object",
    slotLabel: function (s, lbl) { return "#" + s + " " + (lbl || ("Slot " + s)); },
    objects: "Per-object overrides",
    customCount: function (n) { return n + " custom"; },
    colObj: "Object", colDepth: "Depth", colWalls: "Walls", colSmooth: "Smooth", colBase: "Base", colPerFil: "By slot",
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

  el("lbl-depth").textContent = T.depth;     el("lbl-depth").title = T.tipDepth;
  el("q-15").textContent = T.q15;            el("q-0").textContent = T.q0; el("q-100").textContent = T.q100;
  el("lbl-walls").textContent = T.walls;     el("lbl-walls").title = T.tipWalls;
  el("unit-walls").textContent = T.unitWalls;
  el("lbl-smooth").textContent = T.smooth;   el("lbl-smooth").title = T.tipSmooth;
  el("lbl-base").textContent = T.base;       el("lbl-base").title = T.tipBase;
  el("lbl-per-fil").textContent = T.perFil;  el("lbl-per-fil").title = T.tipPerFil;
  el("lbl-objects").textContent = T.objects;
  el("save").textContent = T.save;

  var plateObjects = Array.isArray(SCENE.objects) ? SCENE.objects : [];
  var filaments = Array.isArray(SCENE.filaments) ? SCENE.filaments : [];
  var slotCount = filaments.length;
  var filamentBySlot = {};
  filaments.forEach(function (f) { filamentBySlot[Number(f.slot)] = f; });

  var state = {
    global: { depth_percent: 15, min_walls: 2, smooth_transition: true, base_filament: 0 },
    perFilamentEnabled: false,
    filamentOverrides: {},      // slot string on plate -> { follow_global: bool, depth_percent, min_walls }
    extraFilamentOverrides: {}, // slot strings beyond current plate (preserved losslessly)
    objects: {},                // exact object name -> { follow_global, depth_percent, min_walls, smooth_transition, base_filament, per_filament_enabled, filament_overrides, extra_filament_overrides }
    extraObjMap: {},            // exact object names not currently on plate (preserved losslessly)
    extraLines: []              // legacy wildcard/comment lines
  };
  var pendingSave = false;

  var filRefEls = { depth: null, walls: null };
  var filRowCtrls = {}; // slot string -> { row, chkFollow, inpD, inpW }
  var objCtrls = {};    // obj name -> { row, chkFollow, inpD, inpW, chkSm, selB, swB, chkPF, subWrap, subCtrls }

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

  function defaultObjState() {
    return {
      follow_global: true,
      depth_percent: state.global.depth_percent,
      min_walls: state.global.min_walls,
      smooth_transition: !!state.global.smooth_transition,
      base_filament: state.global.base_filament,
      per_filament_enabled: false,
      filament_overrides: {},
      extra_filament_overrides: {}
    };
  }

  function getObjState(name) {
    if (!Object.prototype.hasOwnProperty.call(state.objects, name)) {
      state.objects[name] = defaultObjState();
    }
    return state.objects[name];
  }

  function getFilState(slotKey) {
    if (!Object.prototype.hasOwnProperty.call(state.filamentOverrides, slotKey)) {
      state.filamentOverrides[slotKey] = {
        follow_global: true,
        depth_percent: state.global.depth_percent,
        min_walls: state.global.min_walls
      };
    }
    return state.filamentOverrides[slotKey];
  }

  function getObjSubState(objState, slotKey) {
    if (!Object.prototype.hasOwnProperty.call(objState.filament_overrides, slotKey)) {
      var prev = getPrevTableValueForObject(objState, slotKey);
      objState.filament_overrides[slotKey] = {
        follow_prev: true,
        depth_percent: prev.depth_percent,
        min_walls: prev.min_walls
      };
    }
    return objState.filament_overrides[slotKey];
  }

  function getPrevTableValueForObject(objState, slotKey) {
    if (state.perFilamentEnabled) {
      var fs = state.filamentOverrides[slotKey];
      if (fs && !fs.follow_global) {
        return { depth_percent: fs.depth_percent, min_walls: fs.min_walls };
      }
    }
    if (!objState.follow_global) {
      return { depth_percent: objState.depth_percent, min_walls: objState.min_walls };
    }
    return { depth_percent: state.global.depth_percent, min_walls: state.global.min_walls };
  }

  function hasActiveGlobalFilamentDepth() {
    if (!state.perFilamentEnabled) return false;
    var keys = Object.keys(state.filamentOverrides);
    for (var i = 0; i < keys.length; i++) {
      var fs = state.filamentOverrides[keys[i]];
      if (fs && !fs.follow_global && Number(fs.depth_percent) < 100) return true;
    }
    var ek = Object.keys(state.extraFilamentOverrides);
    for (var j = 0; j < ek.length; j++) {
      var efs = state.extraFilamentOverrides[ek[j]];
      if (efs && !efs.follow_global && Number(efs.depth_percent) < 100) return true;
    }
    return false;
  }

  function syncDependentVisibility() {
    var hideDeps = state.global.depth_percent >= 100 && !state.perFilamentEnabled && !hasActiveGlobalFilamentDepth();
    el("deps").classList.toggle("hidden", hideDeps);
  }

  function syncAllFollowedRows() {
    if (filRefEls.depth) filRefEls.depth.textContent = String(state.global.depth_percent) + "%";
    if (filRefEls.walls) filRefEls.walls.textContent = String(state.global.min_walls) + " " + T.unitWalls;

    filaments.forEach(function (f) {
      var sk = String(Number(f.slot));
      var fs = getFilState(sk);
      var fc = filRowCtrls[sk];
      if (fs.follow_global) {
        fs.depth_percent = state.global.depth_percent;
        fs.min_walls = state.global.min_walls;
        if (fc) {
          fc.inpD.value = String(fs.depth_percent);
          fc.inpW.value = String(fs.min_walls);
        }
      }
    });

    plateObjects.forEach(function (o) {
      var os = getObjState(o.name);
      var oc = objCtrls[o.name];
      if (os.follow_global) {
        os.depth_percent = state.global.depth_percent;
        os.min_walls = state.global.min_walls;
        os.smooth_transition = !!state.global.smooth_transition;
        os.base_filament = state.global.base_filament;
        if (oc) {
          oc.inpD.value = String(os.depth_percent);
          oc.inpW.value = String(os.min_walls);
          oc.chkSm.checked = !!os.smooth_transition;
          oc.selB.value = String(os.base_filament);
          updateSwatch(oc.swB, os.base_filament);
        }
      }
      if (oc && oc.subCtrls) {
        filaments.forEach(function (f) {
          var sk = String(Number(f.slot));
          var ss = getObjSubState(os, sk);
          var sc = oc.subCtrls[sk];
          if (ss.follow_prev) {
            var prev = getPrevTableValueForObject(os, sk);
            ss.depth_percent = prev.depth_percent;
            ss.min_walls = prev.min_walls;
            if (sc) {
              sc.inpD.value = String(ss.depth_percent);
              sc.inpW.value = String(ss.min_walls);
            }
          }
        });
      }
    });
  }

  function updateCustomObjectCount() {
    var n = 0;
    plateObjects.forEach(function (o) {
      var os = state.objects[o.name];
      if (!os) return;
      var hasSub = os.per_filament_enabled && Object.keys(os.filament_overrides || {}).some(function (sk) {
        return os.filament_overrides[sk] && !os.filament_overrides[sk].follow_prev;
      });
      if (!os.follow_global || os.per_filament_enabled || hasSub) n++;
    });
    var cEl = el("obj-count");
    if (n > 0) {
      cEl.textContent = T.customCount(n);
      cEl.style.display = "inline-block";
    } else {
      cEl.style.display = "none";
    }
  }

  function makeMiniSwitch(checked, disabled) {
    var lbl = document.createElement("label");
    lbl.className = "switch sm";
    var inp = document.createElement("input");
    inp.type = "checkbox";
    inp.checked = !!checked;
    inp.disabled = !!disabled;
    var trk = document.createElement("span");
    trk.className = "switch-track";
    lbl.appendChild(inp);
    lbl.appendChild(trk);
    return { label: lbl, input: inp };
  }

  function renderFilamentTable() {
    var rowSwitch = el("row-per-fil");
    var tbl = el("fil-table");
    if (!filaments.length) {
      rowSwitch.style.display = "none";
      tbl.classList.add("hidden");
      return;
    }
    rowSwitch.style.display = "flex";
    el("c-per-fil").checked = !!state.perFilamentEnabled;
    tbl.classList.toggle("hidden", !state.perFilamentEnabled);
    tbl.innerHTML = "";
    filRowCtrls = {};
    var ro = !!context.readOnly;

    var head = document.createElement("div");
    head.className = "fil-colhead";
    [T.colSlot, T.colFollowGlobal, T.colDepthFull, T.colWallsFull].forEach(function (lbl, i) {
      var sp = document.createElement("span");
      sp.textContent = lbl;
      if (i === 1) sp.className = "center";
      head.appendChild(sp);
    });
    tbl.appendChild(head);

    // Row 1: gray read-only Global Parameters reference row
    var refRow = document.createElement("div");
    refRow.className = "fil-row ref-global";
    var rName = document.createElement("div");
    rName.className = "name-wrap";
    var rSw = document.createElement("span");
    rSw.className = "swatch follow";
    var rTxt = document.createElement("span");
    rTxt.className = "row-name";
    rTxt.textContent = T.globalRef;
    rName.appendChild(rSw);
    rName.appendChild(rTxt);
    refRow.appendChild(rName);

    var rDash = document.createElement("span");
    rDash.className = "center ref-val";
    rDash.textContent = "—";
    refRow.appendChild(rDash);

    var rDepth = document.createElement("span");
    rDepth.className = "ref-val";
    rDepth.textContent = String(state.global.depth_percent) + "%";
    refRow.appendChild(rDepth);

    var rWalls = document.createElement("span");
    rWalls.className = "ref-val";
    rWalls.textContent = String(state.global.min_walls) + " " + T.unitWalls;
    refRow.appendChild(rWalls);

    tbl.appendChild(refRow);
    filRefEls = { depth: rDepth, walls: rWalls };

    // Rows 2..N: one row per filament slot
    filaments.forEach(function (f) {
      var slotNum = Number(f.slot);
      var sk = String(slotNum);
      var fs = getFilState(sk);

      var row = document.createElement("div");
      row.className = "fil-row" + (!fs.follow_global ? " is-custom" : "");

      var cName = document.createElement("div");
      cName.className = "name-wrap";
      var sw = document.createElement("span");
      updateSwatch(sw, slotNum);
      var nm = document.createElement("span");
      nm.className = "row-name";
      var lblText = T.slotLabel(slotNum, f.label);
      nm.textContent = lblText;
      nm.title = lblText;
      cName.appendChild(sw);
      cName.appendChild(nm);
      row.appendChild(cName);

      var cFol = document.createElement("div");
      cFol.className = "center";
      var swFol = makeMiniSwitch(fs.follow_global, ro);
      cFol.appendChild(swFol.label);
      row.appendChild(cFol);

      var cDepth = document.createElement("div");
      cDepth.className = "num-unit";
      var inpD = document.createElement("input");
      inpD.type = "number"; inpD.min = "0"; inpD.max = "100"; inpD.step = "1";
      inpD.value = String(fs.follow_global ? state.global.depth_percent : fs.depth_percent);
      inpD.disabled = ro || fs.follow_global;
      var uPct = document.createElement("span"); uPct.className = "unit"; uPct.textContent = "%";
      cDepth.appendChild(inpD); cDepth.appendChild(uPct);
      row.appendChild(cDepth);

      var cWalls = document.createElement("div");
      cWalls.className = "num-unit";
      var inpW = document.createElement("input");
      inpW.type = "number"; inpW.min = "2"; inpW.max = "100"; inpW.step = "2";
      inpW.value = String(fs.follow_global ? state.global.min_walls : fs.min_walls);
      inpW.disabled = ro || fs.follow_global;
      var uW = document.createElement("span"); uW.className = "unit"; uW.textContent = T.unitWalls;
      cWalls.appendChild(inpW); cWalls.appendChild(uW);
      row.appendChild(cWalls);

      swFol.input.addEventListener("change", function () {
        fs.follow_global = !!this.checked;
        if (fs.follow_global) {
          fs.depth_percent = state.global.depth_percent;
          fs.min_walls = state.global.min_walls;
          inpD.value = String(fs.depth_percent);
          inpW.value = String(fs.min_walls);
        }
        inpD.disabled = ro || fs.follow_global;
        inpW.disabled = ro || fs.follow_global;
        row.classList.toggle("is-custom", !fs.follow_global);
        syncDependentVisibility();
        syncAllFollowedRows();
        pendingSave = false;
        el("status").textContent = "";
      });

      inpD.addEventListener("input", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) return;
        fs.depth_percent = clamp(d, 0, 100);
        syncDependentVisibility();
        syncAllFollowedRows();
        pendingSave = false;
        el("status").textContent = "";
      });
      inpD.addEventListener("blur", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) {
          this.value = String(fs.depth_percent);
          return;
        }
        fs.depth_percent = clamp(d, 0, 100);
        this.value = String(fs.depth_percent);
        syncDependentVisibility();
        syncAllFollowedRows();
      });

      inpW.addEventListener("change", function () {
        var w = numOr(this.value, NaN);
        if (!Number.isFinite(w)) {
          this.value = String(fs.min_walls);
          return;
        }
        fs.min_walls = evenWalls(w);
        this.value = String(fs.min_walls);
        syncAllFollowedRows();
        pendingSave = false;
        el("status").textContent = "";
      });
      inpW.addEventListener("blur", function () {
        var w = numOr(this.value, NaN);
        if (!Number.isFinite(w)) {
          this.value = String(fs.min_walls);
          return;
        }
        fs.min_walls = evenWalls(w);
        this.value = String(fs.min_walls);
      });

      tbl.appendChild(row);
      filRowCtrls[sk] = { row: row, chkFollow: swFol.input, inpD: inpD, inpW: inpW };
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
    objCtrls = {};
    var ro = !!context.readOnly;

    var head = document.createElement("div");
    head.className = "obj-colhead";
    [T.colObj, T.colFollowGlobal, T.colDepth, T.colWalls, T.colSmooth, T.colBase, T.colPerFil].forEach(function (label, i) {
      var sp = document.createElement("span");
      sp.textContent = label;
      if (i === 1 || i === 4 || i === 6) sp.className = "center";
      head.appendChild(sp);
    });
    list.appendChild(head);

    plateObjects.forEach(function (o) {
      var key = o.name;
      var os = getObjState(key);

      var group = document.createElement("div");
      group.className = "obj-group";

      var row = document.createElement("div");
      row.className = "obj-row" + (!os.follow_global || os.per_filament_enabled ? " is-custom" : "");

      // Col 1: extruder swatch + object name
      var cName = document.createElement("div");
      cName.className = "name-wrap";
      var objSw = document.createElement("span");
      updateSwatch(objSw, o.extruder || 1);
      var nm = document.createElement("span");
      nm.className = "row-name";
      nm.textContent = o.name;
      nm.title = o.name;
      cName.appendChild(objSw);
      cName.appendChild(nm);
      row.appendChild(cName);

      // Col 2: follow global switch
      var cFol = document.createElement("div");
      cFol.className = "center";
      var swFol = makeMiniSwitch(os.follow_global, ro);
      cFol.appendChild(swFol.label);
      row.appendChild(cFol);

      // Col 3: depth %
      var cDepth = document.createElement("div");
      cDepth.className = "num-unit";
      var inpD = document.createElement("input");
      inpD.type = "number"; inpD.min = "0"; inpD.max = "100"; inpD.step = "1";
      inpD.value = String(os.follow_global ? state.global.depth_percent : os.depth_percent);
      inpD.disabled = ro || os.follow_global;
      var uPct = document.createElement("span"); uPct.className = "unit"; uPct.textContent = "%";
      cDepth.appendChild(inpD); cDepth.appendChild(uPct);
      row.appendChild(cDepth);

      // Col 4: min walls
      var cWalls = document.createElement("div");
      var inpW = document.createElement("input");
      inpW.type = "number"; inpW.min = "2"; inpW.max = "100"; inpW.step = "2";
      inpW.value = String(os.follow_global ? state.global.min_walls : os.min_walls);
      inpW.disabled = ro || os.follow_global;
      cWalls.appendChild(inpW);
      row.appendChild(cWalls);

      // Col 5: smooth switch
      var cSm = document.createElement("div");
      cSm.className = "center";
      var swSm = makeMiniSwitch(os.follow_global ? state.global.smooth_transition : os.smooth_transition, ro || os.follow_global);
      cSm.appendChild(swSm.label);
      row.appendChild(cSm);

      // Col 6: base filament select
      var cBase = document.createElement("div");
      cBase.className = "base-wrap";
      var swB = document.createElement("span");
      var selB = document.createElement("select");
      var curBase = os.follow_global ? state.global.base_filament : os.base_filament;
      fillBaseSelect(selB, curBase);
      updateSwatch(swB, curBase);
      selB.disabled = ro || os.follow_global;
      cBase.appendChild(swB); cBase.appendChild(selB);
      row.appendChild(cBase);

      // Col 7: per-filament toggle switch
      var cPF = document.createElement("div");
      cPF.className = "center";
      var swPF = makeMiniSwitch(os.per_filament_enabled, ro || !filaments.length);
      cPF.appendChild(swPF.label);
      row.appendChild(cPF);

      group.appendChild(row);

      // Sub-rows container for per-filament overrides on this object
      var subWrap = document.createElement("div");
      subWrap.className = "obj-subwrap" + (os.per_filament_enabled && filaments.length ? "" : " hidden");
      var subCtrls = {};

      if (filaments.length) {
        var subHead = document.createElement("div");
        subHead.className = "sub-colhead";
        [T.colSlot, T.colFollowPrev, T.colDepthFull, T.colWallsFull].forEach(function (lbl, i) {
          var sp = document.createElement("span");
          sp.textContent = lbl;
          if (i === 1) sp.className = "center";
          subHead.appendChild(sp);
        });
        subWrap.appendChild(subHead);

        filaments.forEach(function (f) {
          var slotNum = Number(f.slot);
          var sk = String(slotNum);
          var ss = getObjSubState(os, sk);
          var prevVal = getPrevTableValueForObject(os, sk);

          var sRow = document.createElement("div");
          sRow.className = "sub-row" + (!ss.follow_prev ? " is-custom" : "");

          var scName = document.createElement("div");
          scName.className = "name-wrap";
          var sSw = document.createElement("span");
          updateSwatch(sSw, slotNum);
          var sNm = document.createElement("span");
          sNm.className = "row-name";
          var sTxt = T.slotLabel(slotNum, f.label);
          sNm.textContent = sTxt;
          sNm.title = sTxt;
          scName.appendChild(sSw);
          scName.appendChild(sNm);
          sRow.appendChild(scName);

          var scFol = document.createElement("div");
          scFol.className = "center";
          var swSubFol = makeMiniSwitch(ss.follow_prev, ro);
          scFol.appendChild(swSubFol.label);
          sRow.appendChild(scFol);

          var scDepth = document.createElement("div");
          scDepth.className = "num-unit";
          var sInpD = document.createElement("input");
          sInpD.type = "number"; sInpD.min = "0"; sInpD.max = "100"; sInpD.step = "1";
          sInpD.value = String(ss.follow_prev ? prevVal.depth_percent : ss.depth_percent);
          sInpD.disabled = ro || ss.follow_prev;
          var suPct = document.createElement("span"); suPct.className = "unit"; suPct.textContent = "%";
          scDepth.appendChild(sInpD); scDepth.appendChild(suPct);
          sRow.appendChild(scDepth);

          var scWalls = document.createElement("div");
          scWalls.className = "num-unit";
          var sInpW = document.createElement("input");
          sInpW.type = "number"; sInpW.min = "2"; sInpW.max = "100"; sInpW.step = "2";
          sInpW.value = String(ss.follow_prev ? prevVal.min_walls : ss.min_walls);
          sInpW.disabled = ro || ss.follow_prev;
          var suW = document.createElement("span"); suW.className = "unit"; suW.textContent = T.unitWalls;
          scWalls.appendChild(sInpW); scWalls.appendChild(suW);
          sRow.appendChild(scWalls);

          swSubFol.input.addEventListener("change", function () {
            ss.follow_prev = !!this.checked;
            if (ss.follow_prev) {
              var pv = getPrevTableValueForObject(os, sk);
              ss.depth_percent = pv.depth_percent;
              ss.min_walls = pv.min_walls;
              sInpD.value = String(ss.depth_percent);
              sInpW.value = String(ss.min_walls);
            }
            sInpD.disabled = ro || ss.follow_prev;
            sInpW.disabled = ro || ss.follow_prev;
            sRow.classList.toggle("is-custom", !ss.follow_prev);
            updateCustomObjectCount();
            pendingSave = false;
            el("status").textContent = "";
          });

          sInpD.addEventListener("input", function () {
            var d = numOr(this.value, NaN);
            if (!Number.isFinite(d)) return;
            ss.depth_percent = clamp(d, 0, 100);
            pendingSave = false;
            el("status").textContent = "";
          });
          sInpD.addEventListener("blur", function () {
            var d = numOr(this.value, NaN);
            if (!Number.isFinite(d)) {
              this.value = String(ss.depth_percent);
              return;
            }
            ss.depth_percent = clamp(d, 0, 100);
            this.value = String(ss.depth_percent);
          });

          sInpW.addEventListener("change", function () {
            var w = numOr(this.value, NaN);
            if (!Number.isFinite(w)) {
              this.value = String(ss.min_walls);
              return;
            }
            ss.min_walls = evenWalls(w);
            this.value = String(ss.min_walls);
            pendingSave = false;
            el("status").textContent = "";
          });
          sInpW.addEventListener("blur", function () {
            var w = numOr(this.value, NaN);
            if (!Number.isFinite(w)) {
              this.value = String(ss.min_walls);
              return;
            }
            ss.min_walls = evenWalls(w);
            this.value = String(ss.min_walls);
          });

          subWrap.appendChild(sRow);
          subCtrls[sk] = { row: sRow, chkFollow: swSubFol.input, inpD: sInpD, inpW: sInpW };
        });
      }

      group.appendChild(subWrap);

      function refreshObjRowCustomState() {
        row.classList.toggle("is-custom", !os.follow_global || os.per_filament_enabled);
        updateCustomObjectCount();
      }

      swFol.input.addEventListener("change", function () {
        os.follow_global = !!this.checked;
        if (os.follow_global) {
          os.depth_percent = state.global.depth_percent;
          os.min_walls = state.global.min_walls;
          os.smooth_transition = !!state.global.smooth_transition;
          os.base_filament = state.global.base_filament;
          inpD.value = String(os.depth_percent);
          inpW.value = String(os.min_walls);
          swSm.input.checked = !!os.smooth_transition;
          selB.value = String(os.base_filament);
          updateSwatch(swB, os.base_filament);
        }
        var dis = ro || os.follow_global;
        inpD.disabled = dis;
        inpW.disabled = dis;
        swSm.input.disabled = dis;
        selB.disabled = dis;
        refreshObjRowCustomState();
        syncAllFollowedRows();
        pendingSave = false;
        el("status").textContent = "";
      });

      inpD.addEventListener("input", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) return;
        os.depth_percent = clamp(d, 0, 100);
        syncAllFollowedRows();
        pendingSave = false;
        el("status").textContent = "";
      });
      inpD.addEventListener("blur", function () {
        var d = numOr(this.value, NaN);
        if (!Number.isFinite(d)) {
          this.value = String(os.depth_percent);
          return;
        }
        os.depth_percent = clamp(d, 0, 100);
        this.value = String(os.depth_percent);
        syncAllFollowedRows();
      });

      inpW.addEventListener("change", function () {
        var w = numOr(this.value, NaN);
        if (!Number.isFinite(w)) {
          this.value = String(os.min_walls);
          return;
        }
        os.min_walls = evenWalls(w);
        this.value = String(os.min_walls);
        syncAllFollowedRows();
        pendingSave = false;
        el("status").textContent = "";
      });
      inpW.addEventListener("blur", function () {
        var w = numOr(this.value, NaN);
        if (!Number.isFinite(w)) {
          this.value = String(os.min_walls);
          return;
        }
        os.min_walls = evenWalls(w);
        this.value = String(os.min_walls);
      });

      swSm.input.addEventListener("change", function () {
        os.smooth_transition = !!this.checked;
        pendingSave = false;
        el("status").textContent = "";
      });

      selB.addEventListener("change", function () {
        os.base_filament = normBase(this.value, 0);
        updateSwatch(swB, os.base_filament);
        pendingSave = false;
        el("status").textContent = "";
      });

      swPF.input.addEventListener("change", function () {
        os.per_filament_enabled = !!this.checked;
        subWrap.classList.toggle("hidden", !os.per_filament_enabled || !filaments.length);
        refreshObjRowCustomState();
        syncAllFollowedRows();
        pendingSave = false;
        el("status").textContent = "";
      });

      list.appendChild(group);
      objCtrls[key] = {
        row: row, chkFollow: swFol.input, inpD: inpD, inpW: inpW,
        chkSm: swSm.input, selB: selB, swB: swB, chkPF: swPF.input,
        subWrap: subWrap, subCtrls: subCtrls
      };
    });

    updateCustomObjectCount();
  }

  function refreshGlobalUI(skipDepthInput) {
    var d = state.global.depth_percent;
    el("r-depth").value = d;
    if (!skipDepthInput) el("n-depth").value = d;
    el("n-walls").value = state.global.min_walls;
    el("c-smooth").checked = !!state.global.smooth_transition;
    fillBaseSelect(el("s-base"), state.global.base_filament);
    updateSwatch(el("base-swatch"), state.global.base_filament);
    el("c-per-fil").checked = !!state.perFilamentEnabled;

    syncDependentVisibility();
    document.querySelectorAll(".qlink[data-depth]").forEach(function (btn) {
      btn.classList.toggle("active", Number(btn.dataset.depth) === Number(d));
    });
    syncAllFollowedRows();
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
      var entry = defaultObjState();
      entry.follow_global = false;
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

  function load(cfg) {
    var c = Object.assign({}, DEFAULTS, cfg || {});
    state.global = {
      depth_percent: clamp(numOr(c.depth_percent, DEFAULTS.depth_percent), 0, 100),
      min_walls: evenWalls(numOr(c.min_walls, DEFAULTS.min_walls)),
      smooth_transition: parseBool(c.smooth_transition, !!DEFAULTS.smooth_transition),
      base_filament: normBase(c.base_filament, DEFAULTS.base_filament)
    };
    state.perFilamentEnabled = parseBool(c.per_filament_enabled, false);
    state.filamentOverrides = {};
    state.extraFilamentOverrides = {};

    var rawFil = (c.filament_overrides && typeof c.filament_overrides === "object" && !Array.isArray(c.filament_overrides))
      ? c.filament_overrides : {};
    if (!Object.keys(rawFil).length && c.filament_depth_overrides && typeof c.filament_depth_overrides === "object") {
      rawFil = c.filament_depth_overrides;
      if (c.per_filament_enabled === undefined && Object.keys(rawFil).length > 0) {
        state.perFilamentEnabled = true;
      }
    }
    Object.keys(rawFil).forEach(function (k) {
      if (!/^\d+$/.test(String(k).trim())) return;
      var slot = Number(k);
      if (!Number.isInteger(slot) || slot <= 0) return;
      var sk = String(slot);
      var rawEnt = rawFil[k];
      var ent;
      if (rawEnt && typeof rawEnt === "object" && !Array.isArray(rawEnt)) {
        ent = {
          follow_global: parseBool(rawEnt.follow_global, false),
          depth_percent: clamp(numOr(rawEnt.depth_percent, state.global.depth_percent), 0, 100),
          min_walls: evenWalls(numOr(rawEnt.min_walls, state.global.min_walls))
        };
      } else {
        var d = numOr(rawEnt, NaN);
        if (!Number.isFinite(d)) return;
        ent = {
          follow_global: false,
          depth_percent: clamp(d, 0, 100),
          min_walls: state.global.min_walls
        };
      }
      if (filamentBySlot[slot]) {
        state.filamentOverrides[sk] = ent;
      } else {
        state.extraFilamentOverrides[sk] = ent;
      }
    });

    var parsedLegacy = parseLegacyOverridesText(typeof c.object_overrides === "string" ? c.object_overrides : "");
    state.objects = parsedLegacy.overrides;
    state.extraLines = parsedLegacy.extraLines;
    state.extraObjMap = {};

    var plateSet = {};
    plateObjects.forEach(function (o) { plateSet[o.name] = true; });
    if (c.object_overrides_map && typeof c.object_overrides_map === "object" && !Array.isArray(c.object_overrides_map)) {
      Object.keys(c.object_overrides_map).forEach(function (k) {
        var raw = c.object_overrides_map[k];
        if (!raw || typeof raw !== "object" || Array.isArray(raw)) return;
        if (!plateSet[k]) {
          state.extraObjMap[k] = raw;
          return;
        }
        var os = defaultObjState();
        os.follow_global = (raw.follow_global !== undefined) ? parseBool(raw.follow_global, false) : false;
        if (!os.follow_global) {
          os.depth_percent = clamp(numOr(raw.depth_percent, state.global.depth_percent), 0, 100);
          os.min_walls = evenWalls(numOr(raw.min_walls, state.global.min_walls));
          os.smooth_transition = parseBool(raw.smooth_transition, state.global.smooth_transition);
          os.base_filament = normBase(raw.base_filament, state.global.base_filament);
        }
        os.per_filament_enabled = parseBool(raw.per_filament_enabled, false);
        if (raw.filament_overrides && typeof raw.filament_overrides === "object" && !Array.isArray(raw.filament_overrides)) {
          Object.keys(raw.filament_overrides).forEach(function (skRaw) {
            if (!/^\d+$/.test(String(skRaw).trim())) return;
            var slot = Number(skRaw);
            if (!Number.isInteger(slot) || slot <= 0) return;
            var sk = String(slot);
            var subRaw = raw.filament_overrides[skRaw];
            if (!subRaw || typeof subRaw !== "object" || Array.isArray(subRaw)) return;
            var pv = getPrevTableValueForObject(os, sk);
            var subEnt = {
              follow_prev: parseBool(subRaw.follow_prev, false),
              depth_percent: clamp(numOr(subRaw.depth_percent, pv.depth_percent), 0, 100),
              min_walls: evenWalls(numOr(subRaw.min_walls, pv.min_walls))
            };
            if (filamentBySlot[slot]) {
              os.filament_overrides[sk] = subEnt;
            } else {
              os.extra_filament_overrides[sk] = subEnt;
            }
          });
        }
        state.objects[k] = os;
      });
    }

    var ro = !!context.readOnly;
    ["r-depth", "n-depth", "n-walls", "c-smooth", "s-base", "c-per-fil", "save"].forEach(function (id) {
      el(id).disabled = ro;
    });
    renderFilamentTable();
    renderObjectList();
    refreshGlobalUI(false);

    var restore = el("restore");
    var isPreset = context.scope === "preset";
    restore.textContent = isPreset ? T.useGlobal : T.restore;
    restore.disabled = ro || (isPreset && !context.hasPresetOverride);
  }

  function serializeFilamentOverrides() {
    var out = {};
    Object.keys(state.extraFilamentOverrides).forEach(function (sk) {
      var e = state.extraFilamentOverrides[sk];
      if (e && !e.follow_global) {
        out[sk] = {
          follow_global: false,
          depth_percent: clamp(numOr(e.depth_percent, state.global.depth_percent), 0, 100),
          min_walls: evenWalls(numOr(e.min_walls, state.global.min_walls))
        };
      }
    });
    filaments.forEach(function (f) {
      var sk = String(Number(f.slot));
      var e = state.filamentOverrides[sk];
      if (e && !e.follow_global) {
        out[sk] = {
          follow_global: false,
          depth_percent: clamp(numOr(e.depth_percent, state.global.depth_percent), 0, 100),
          min_walls: evenWalls(numOr(e.min_walls, state.global.min_walls))
        };
      }
    });
    return out;
  }

  function serializeObjectOverridesMap() {
    var out = {};
    Object.keys(state.extraObjMap).forEach(function (k) {
      out[k] = state.extraObjMap[k];
    });
    plateObjects.forEach(function (o) {
      var os = state.objects[o.name];
      if (!os) return;
      var subOut = {};
      Object.keys(os.extra_filament_overrides || {}).forEach(function (sk) {
        var se = os.extra_filament_overrides[sk];
        if (se && !se.follow_prev) {
          subOut[sk] = {
            follow_prev: false,
            depth_percent: clamp(numOr(se.depth_percent, os.depth_percent), 0, 100),
            min_walls: evenWalls(numOr(se.min_walls, os.min_walls))
          };
        }
      });
      filaments.forEach(function (f) {
        var sk = String(Number(f.slot));
        var se = os.filament_overrides && os.filament_overrides[sk];
        if (se && !se.follow_prev) {
          subOut[sk] = {
            follow_prev: false,
            depth_percent: clamp(numOr(se.depth_percent, os.depth_percent), 0, 100),
            min_walls: evenWalls(numOr(se.min_walls, os.min_walls))
          };
        }
      });

      if (os.follow_global && !os.per_filament_enabled && !Object.keys(subOut).length) {
        return;
      }
      var entry = {
        follow_global: !!os.follow_global,
        per_filament_enabled: !!os.per_filament_enabled
      };
      if (!os.follow_global) {
        entry.depth_percent = clamp(numOr(os.depth_percent, state.global.depth_percent), 0, 100);
        entry.min_walls = evenWalls(numOr(os.min_walls, state.global.min_walls));
        entry.smooth_transition = !!os.smooth_transition;
        entry.base_filament = normBase(os.base_filament, state.global.base_filament);
      }
      if (Object.keys(subOut).length) {
        entry.filament_overrides = subOut;
      }
      out[o.name] = entry;
    });
    return out;
  }

  function buildPayload() {
    return {
      depth_percent: state.global.depth_percent,
      min_walls: state.global.min_walls,
      smooth_transition: !!state.global.smooth_transition,
      base_filament: state.global.base_filament,
      per_filament_enabled: !!state.perFilamentEnabled,
      filament_overrides: serializeFilamentOverrides(),
      object_overrides: state.extraLines.join("\n"),
      object_overrides_map: serializeObjectOverridesMap()
    };
  }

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
    syncAllFollowedRows();
    pendingSave = false;
    el("status").textContent = "";
  });
  el("s-base").addEventListener("change", function () {
    state.global.base_filament = normBase(this.value, 0);
    updateSwatch(el("base-swatch"), state.global.base_filament);
    syncAllFollowedRows();
    pendingSave = false;
    el("status").textContent = "";
  });
  el("c-per-fil").addEventListener("change", function () {
    state.perFilamentEnabled = !!this.checked;
    el("fil-table").classList.toggle("hidden", !state.perFilamentEnabled);
    syncDependentVisibility();
    syncAllFollowedRows();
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
