"""OrcaSlicer 2.5.4+ symbol parity & live MCP A/B verification for the bundled
`dist/orcaslicer/paint_depth.py` plugin.

Usage:
    python tests/test_orcaslicer_e2e.py --check-symbols
    python tests/test_orcaslicer_e2e.py --mcp-slice --bin <path/to/orca-slicer.exe> --model <path/to/test.3mf>
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_dist  # noqa: E402

REQUIRED_ORCA_SYMBOLS = [
    b"SlicingPipelineCapabilityBase",
    b"ExecutionResult",
    b"register_capability",
    b"posSlice",
    b"unscale",
    b"cancelled",
    b"layers",
    b"lslices",
    b"regions",
    b"slices",
    b"surfaces",
    b"surface_type",
    b"expolygon",
    b"contour",
    b"points",
    b"slice_z",
    b"height",
    b"make_slices",
    b"model_object",
    b"volumes",
    b"is_model_part",
    b"extruder_id",
    b"is_mm_painted",
    b"config_value",
    b"union_ex",
    b"diff_ex",
    b"intersection_ex",
    b"offset",
    b"stInternal",
    b"model",
    b"objects",
    b"name",
    b"preset_bundle",
    b"full_config_value",
    b"current_filament_preset_names",
    b"app_info",
    b"has_config_ui",
    b"get_config_ui",
    b"get_name",
    b"get_default_config",
    b"get_config",
    b"execute",
]


def check_dll_symbols(dll_path: Path) -> int:
    if not dll_path.is_file():
        print(f"SKIP: OrcaSlicer DLL not found at {dll_path}")
        return 0
    blob = dll_path.read_bytes()
    missing = [s.decode("ascii") for s in REQUIRED_ORCA_SYMBOLS if s not in blob]
    present = len(REQUIRED_ORCA_SYMBOLS) - len(missing)
    print(f"Symbol parity against {dll_path}: {present}/{len(REQUIRED_ORCA_SYMBOLS)} present")
    if missing:
        print("MISSING SYMBOLS:", missing)
        return 1
    return 0


def call_await(client, tool: str, **args):
    reply = client.call(tool, **args)
    while isinstance(reply, dict) and reply.get("status") == "blocked_by_dialog":
        dialogs = reply.get("dialogs", [])
        btn_objs = [b for d in dialogs for b in d.get("buttons", [])]
        ids = {b.get("id") for b in btn_objs}
        if 5103 in ids:
            btn = "yes"
        elif 5100 in ids:
            btn = "ok"
        elif btn_objs:
            btn = btn_objs[0].get("label", "ok").lower()
        else:
            btn = "ok"
        client.call("dialog_answer", button=btn)
        reply = client.call("app_wait", **{"for": "job", "job": reply["job"], "timeout_s": 45})
    return client.await_job(reply)


def run_mcp_ab_slice(orca_bin: str, test_3mf: str, mcp_dir: str) -> int:
    plugin_path = str(build_dist.build_orcaslicer())
    sys.path.insert(0, mcp_dir)
    from checks import launched  # type: ignore

    datadir = tempfile.mkdtemp(prefix="orca_pd_dist_e2e_")
    try:
        with launched(datadir, ["--bin", orca_bin], "paint-depth-dist-verify") as client:
            if client is None:
                print("FAIL: could not launch OrcaSlicer")
                return 2

            call_await(client, "plugin_install_local", path=plugin_path, overwrite=True)
            plist = client.call("plugin_list")["plugins"]
            pd_row = next((r for r in plist if "Paint Depth" in (r.get("name") or "")), None)
            if not pd_row:
                print("FAIL: Paint Depth plugin not listed after install")
                return 3
            plugin_key = pd_row.get("key") or pd_row.get("name")
            call_await(client, "plugin_enable", plugin=plugin_key, enabled=True)

            call_await(client, "project_open", path=test_3mf, discard_changes=True)
            objs = client.call("object_list")
            to_delete = [
                o["id"]
                for plate in objs.get("plates", [])
                for o in plate.get("objects", [])
                if "_15pct" in o["name"] or "_0pct" in o["name"]
            ]
            if to_delete:
                call_await(client, "object_delete", object_ids=to_delete)

            try:
                call_await(
                    client,
                    "settings_set",
                    type="printer",
                    values={"before_layer_change_gcode": ";BEFORE_LAYER_CHANGE\nG92 E0\n"},
                )
            except Exception:
                pass

            t0 = time.monotonic()
            call_await(client, "plate_slice", plates=0)
            t_base = time.monotonic() - t0
            stats_base = client.call("plate_slice_stats", plate=0, include=["objects"])

            call_await(client, "settings_set", type="process", values={"slicing_pipeline_plugin": ["Paint Depth"]})
            t1 = time.monotonic()
            call_await(client, "plate_slice", plates=0)
            t_plug = time.monotonic() - t1
            stats_plug = client.call("plate_slice_stats", plate=0, include=["objects"])

            print(f"\nBaseline ({t_base:.2f}s):", json.dumps(stats_base, ensure_ascii=False))
            print(f"\nPlugin 15% ({t_plug:.2f}s):", json.dumps(stats_plug, ensure_ascii=False))

            # Verify base filament (slot 1) mass increased substantially and painted filaments dropped.
            b_fils = {f["slot"]: f["model_g"] for f in stats_base["summary"]["filaments"]}
            p_fils = {f["slot"]: f["model_g"] for f in stats_plug["summary"]["filaments"]}
            base_gain = p_fils.get(1, 0.0) - b_fils.get(1, 0.0)
            b_painted = sum(v for k, v in b_fils.items() if k != 1)
            p_painted = sum(v for k, v in p_fils.items() if k != 1)
            print(
                f"\nBase filament (slot 1) model_g: {b_fils.get(1, 0.0):.2f}g -> {p_fils.get(1, 0.0):.2f}g "
                f"(delta={base_gain:+.2f}g)"
            )
            print(f"Painted filaments total model_g: {b_painted:.2f}g -> {p_painted:.2f}g ({(p_painted - b_painted) / max(b_painted, 1e-6) * 100:+.1f}%)")
            if base_gain < 5.0 or p_painted >= b_painted:
                print("FAIL: expected significant base filament increase and painted filament reduction")
                return 4
            print("PASS: bundled dist/orcaslicer/paint_depth.py verified end-to-end!")
            return 0
    finally:
        shutil.rmtree(datadir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-symbols", action="store_true")
    parser.add_argument("--dll", default=r"C:\Program Files\OrcaSlicer\OrcaSlicer.dll")
    parser.add_argument("--mcp-slice", action="store_true")
    parser.add_argument("--bin", default=r"d:\Coding\Slicer\OrcaSlicer\build\src\Release\orca-slicer.exe")
    parser.add_argument("--model", default=r"d:\Coding\Slicer\paint-depth-deliverables\test-models\paint_depth_showcase_orca.3mf")
    parser.add_argument("--mcp-dir", default=r"d:\Coding\Slicer\OrcaSlicer\tools\mcp")
    args = parser.parse_args()

    rc = 0
    if args.check_symbols or not args.mcp_slice:
        rc = check_dll_symbols(Path(args.dll))
        if rc != 0:
            return rc
    if args.mcp_slice:
        rc = run_mcp_ab_slice(args.bin, args.model, args.mcp_dir)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
