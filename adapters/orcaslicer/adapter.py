"""OrcaSlicer 2.5+ SlicingPipeline adapter for Paint Depth Core.

Implements `GeometryBackend` directly over OrcaSlicer's native C++ `orca.host.ExPolygon`
Clipper operations (zero external Python dependencies) and hooks `orca.slicing.Step.posSlice`.
"""

from __future__ import annotations

import math
import re
from typing import Any

import orca

from paint_depth_core.algorithm import run_paint_depth
from paint_depth_core.backend import (
    BBox,
    LayerInput,
    SlicerObjectInput,
    WallLineSpec,
    bb_overlap,
)
from paint_depth_core.config import (
    DEFAULTS,
    has_any_active_paint_depth,
    parse_bool,
    parse_config,
    parse_first_float,
    resolve_line_width_mm,
    resolve_object_config,
)
from paint_depth_core.ui_html import render_config_ui


class OrcaGeometryBackend:
    """GeometryBackend backed by OrcaSlicer's native C++ `orca.host.ExPolygon`."""

    def bbox(self, poly: Any) -> BBox | None:
        pts = poly.contour.points
        if not pts:
            return None
        p0 = pts[0]
        min_x = max_x = p0.x
        min_y = max_y = p0.y
        for pt in pts[1:]:
            x = pt.x
            y = pt.y
            if x < min_x:
                min_x = x
            elif x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            elif y > max_y:
                max_y = y
        return (min_x, min_y, max_x, max_y)

    def union(self, polys: list[Any]) -> list[Any]:
        if len(polys) <= 1:
            return list(polys)
        items = []
        for p in polys:
            bb = self.bbox(p)
            if bb is not None:
                items.append((p, bb))
        if len(items) <= 1:
            return [x[0] for x in items]

        out: list[tuple[Any, BBox]] = []
        for cur_p, cur_bb in items:
            pending = [(cur_p, cur_bb)]
            while pending:
                p, bb = pending.pop()
                merged_any = False
                for idx in range(len(out)):
                    op, obb = out[idx]
                    if bb_overlap(bb, obb):
                        res = op.union_ex(p)
                        if len(res) == 0:
                            out.pop(idx)
                            merged_any = True
                            break
                        if len(res) == 1:
                            out.pop(idx)
                            nbb = self.bbox(res[0])
                            if nbb is not None:
                                pending.append((res[0], nbb))
                            merged_any = True
                            break
                        res_items = []
                        for r in res:
                            rbb = self.bbox(r)
                            if rbb is not None:
                                res_items.append((r, rbb))
                        # Disjoint polygons with overlapping AABBs come back unchanged; keep searching.
                        if len(res_items) == 2 and sorted([res_items[0][1], res_items[1][1]]) == sorted([bb, obb]):
                            continue
                        out.pop(idx)
                        pending.extend(res_items)
                        merged_any = True
                        break
                if not merged_any:
                    out.append((p, bb))
        return [x[0] for x in out]

    def offset(self, polys: list[Any], delta: int) -> list[Any]:
        if not polys:
            return []
        if delta == 0:
            return list(polys)
        out = []
        for p in polys:
            res = p.offset(delta)
            if res:
                out.extend(res)
        if delta > 0 and len(out) > 1:
            return self.union(out)
        return out

    def diff(self, subject: list[Any], clip: list[Any]) -> list[Any]:
        if not subject or not clip:
            return list(subject)
        b_items = []
        for b in clip:
            bb = self.bbox(b)
            if bb is not None:
                b_items.append((b, bb))
        if not b_items:
            return list(subject)

        out = []
        for a in subject:
            abb = self.bbox(a)
            if abb is None:
                continue
            cur = [(a, abb)]
            for b, bbb in b_items:
                if not cur:
                    break
                next_cur = []
                for piece, pbb in cur:
                    if bb_overlap(pbb, bbb):
                        rem = piece.diff_ex(b)
                        for r in rem:
                            rbb = self.bbox(r)
                            if rbb is not None:
                                next_cur.append((r, rbb))
                    else:
                        next_cur.append((piece, pbb))
                cur = next_cur
            for piece, _ in cur:
                out.append(piece)
        return out

    def intersect(self, a: list[Any], b: list[Any]) -> list[Any]:
        if not a or not b:
            return []
        b_items = []
        for poly in b:
            bb = self.bbox(poly)
            if bb is not None:
                b_items.append((poly, bb))
        if not b_items:
            return []

        out = []
        for poly_a in a:
            abb = self.bbox(poly_a)
            if abb is None:
                continue
            for poly_b, bbb in b_items:
                if bb_overlap(abb, bbb):
                    inter = poly_a.intersection_ex(poly_b)
                    if inter:
                        out.extend(inter)
        return self.union(out) if len(out) > 1 else out


def _cfg_or(first: str | None, second: str | None) -> str | None:
    return first if (first is not None and str(first).strip() != "") else second


def _parse_nozzle_diameters(raw: str | None) -> list[float]:
    if not raw:
        return [0.4]
    vals: list[float] = []
    for tok in re.split(r"[,;\s]+", str(raw).strip()):
        if not tok:
            continue
        try:
            v = float(tok)
            if math.isfinite(v) and v > 0.05:
                vals.append(v)
        except (ValueError, OverflowError):
            pass
    return vals if vals else [0.4]


def _nozzle_for_fid(nozzles: list[float], fid: int) -> float:
    idx = fid - 1
    if 0 <= idx < len(nozzles):
        return nozzles[idx]
    return nozzles[0] if nozzles else 0.4


def _poly_bbox_area(backend: OrcaGeometryBackend, polys: list[Any]) -> float:
    total = 0.0
    for p in polys:
        bb = backend.bbox(p)
        if bb is not None:
            total += float(bb[2] - bb[0]) * float(bb[3] - bb[1])
    return total


def apply_orca_paint_depth(ctx: Any, cfg: dict[str, Any]) -> str:
    """Extract OrcaSlicer layer regions, run core V6 Paint Depth, and write results back."""
    obj = ctx.object
    layers = obj.layers()
    num_layers = len(layers)
    if num_layers == 0:
        return ""

    if parse_bool(obj.config_value("interlocking_beam"), False):
        return ""

    if not has_any_active_paint_depth(cfg):
        return ""

    model_obj = obj.model_object()
    has_mm_paint = False
    part_extruders: set[int] = set()
    for vol in model_obj.volumes():
        if vol.is_model_part():
            ext = int(vol.extruder_id())
            if ext > 0:
                part_extruders.add(ext)
            if vol.is_mm_painted():
                has_mm_paint = True
    if not has_mm_paint:
        return ""

    backend = OrcaGeometryBackend()
    mm_to_scaled = 1.0 / float(orca.slicing.unscale(1))
    nozzles = _parse_nozzle_diameters(ctx.config_value("nozzle_diameter"))
    default_lw_raw = _cfg_or(obj.config_value("line_width"), ctx.config_value("line_width"))
    init_lw_raw = _cfg_or(
        obj.config_value("initial_layer_line_width"),
        ctx.config_value("initial_layer_line_width"),
    )
    default_lw = resolve_line_width_mm(default_lw_raw, nozzles[0], nozzles[0] * 1.05)

    single_part_fid = next(iter(part_extruders)) if len(part_extruders) == 1 else 0
    layer_region_fids: list[list[int]] = []
    layer_region_stypes: list[list[Any]] = []
    layer_region_orig_polys: list[list[list[Any]]] = []
    layer_inputs: list[LayerInput] = []
    all_fids: set[int] = set()
    active_fids: set[int] = set()
    fid_bbox_area: dict[int, float] = {}

    saw_region = False
    top_n = 0
    bot_n = 0

    for z, layer in enumerate(layers):
        if ctx.cancelled():
            return "cancelled"
        ls = list(layer.lslices())
        reg_fids: list[int] = []
        reg_stypes: list[Any] = []
        reg_orig_polys: list[list[Any]] = []
        wall_specs: list[WallLineSpec] = []
        cdict: dict[int, list[Any]] = {}

        for region in layer.regions():
            saw_region = True
            fid = int(round(parse_first_float(region.config_value("outer_wall_filament_id"), 0.0)))
            if fid <= 0:
                fid = int(round(parse_first_float(region.config_value("wall_filament"), 0.0)))
            if fid <= 0:
                fid = single_part_fid or 1
            reg_fids.append(fid)
            all_fids.add(fid)

            # Read penetration & shell layer counts per PrintRegionConfig (not PrintObjectConfig).
            top_shell = max(0, int(round(parse_first_float(region.config_value("top_shell_layers"), 4.0))))
            top_val = int(round(parse_first_float(region.config_value("top_color_penetration_layers"), 0.0)))
            reg_top = top_val if top_val > 0 else top_shell
            if reg_top > top_n:
                top_n = reg_top

            bot_shell = max(0, int(round(parse_first_float(region.config_value("bottom_shell_layers"), 3.0))))
            bot_val = int(round(parse_first_float(region.config_value("bottom_color_penetration_layers"), 0.0)))
            reg_bot = bot_val if bot_val > 0 else bot_shell
            if reg_bot > bot_n:
                bot_n = reg_bot

            noz = _nozzle_for_fid(nozzles, fid)
            base_lw = resolve_line_width_mm(default_lw_raw, noz, noz * 1.05)
            reg_lw = resolve_line_width_mm(region.config_value("line_width"), noz, base_lw)
            if z == 0 and init_lw_raw:
                init_lw = resolve_line_width_mm(init_lw_raw, noz, 0.0)
                if init_lw > 0.0:
                    ext_w = init_lw
                    in_w = init_lw
                else:
                    ext_w = resolve_line_width_mm(region.config_value("outer_wall_line_width"), noz, reg_lw)
                    in_w = resolve_line_width_mm(region.config_value("inner_wall_line_width"), noz, reg_lw)
            else:
                ext_w = resolve_line_width_mm(region.config_value("outer_wall_line_width"), noz, reg_lw)
                in_w = resolve_line_width_mm(region.config_value("inner_wall_line_width"), noz, reg_lw)
            wall_specs.append(WallLineSpec(outer_wall_mm=ext_w, inner_wall_mm=in_w))

            surfs = region.slices.surfaces
            st = surfs[0].surface_type if surfs else orca.host.stInternal
            reg_stypes.append(st)
            if surfs:
                active_fids.add(fid)
                ex_list = [s.expolygon for s in surfs]
                reg_orig_polys.append(list(ex_list))
                fid_bbox_area[fid] = fid_bbox_area.get(fid, 0.0) + _poly_bbox_area(backend, ex_list)
                if fid in cdict:
                    cdict[fid].extend(ex_list)
                else:
                    cdict[fid] = ex_list
            else:
                reg_orig_polys.append([])

        for fid, plist in list(cdict.items()):
            if len(plist) > 1:
                cdict[fid] = backend.union(plist)

        layer_region_fids.append(reg_fids)
        layer_region_stypes.append(reg_stypes)
        layer_region_orig_polys.append(reg_orig_polys)
        layer_inputs.append(
            LayerInput(
                slice_z_mm=float(layer.slice_z),
                height_mm=float(layer.height),
                islands=ls,
                color_polys=cdict,
                wall_specs=wall_specs,
            )
        )

    if not saw_region:
        top_n = 4
        bot_n = 3

    region_owner_fids = sorted(part_extruders, key=lambda f: (-fid_bbox_area.get(f, 0.0), f))
    if len(part_extruders) == 1:
        default_fid = single_part_fid
    elif region_owner_fids:
        active_owners = [f for f in region_owner_fids if f in all_fids]
        default_fid = active_owners[0] if active_owners else region_owner_fids[0]
    else:
        default_fid = 0

    obj_input = SlicerObjectInput(
        name=model_obj.name or "",
        mm_to_scaled=mm_to_scaled,
        layers=layer_inputs,
        all_fids=all_fids,
        active_fids=active_fids,
        default_fid=default_fid,
        top_penetration_layers=top_n,
        bottom_penetration_layers=bot_n,
        default_line_width_mm=default_lw,
        interlocking_beam=False,
        is_mm_painted=True,
        region_owner_fids=region_owner_fids,
    )

    result = run_paint_depth(obj_input, backend, cfg, is_cancelled=ctx.cancelled)
    if result.cancelled or not result.applied:
        return result.message

    base_fid = result.base_fid
    for z in range(num_layers):
        if not result.layers_modified[z]:
            continue
        layer = layers[z]
        regions = layer.regions()
        fids_z = layer_region_fids[z]
        stypes_z = layer_region_stypes[z]
        orig_z = layer_region_orig_polys[z]

        # Identify primary region per filament (largest original bbox area, or first region with that fid).
        primary_r_by_fid: dict[int, int] = {}
        r_indices_by_fid: dict[int, list[int]] = {}
        for r_idx, fid in enumerate(fids_z):
            r_indices_by_fid.setdefault(fid, []).append(r_idx)
        for fid, r_list in r_indices_by_fid.items():
            best_area = -1.0
            best_r = r_list[0]
            for r_idx in r_list:
                area = _poly_bbox_area(backend, orig_z[r_idx])
                if area > best_area:
                    best_area = area
                    best_r = r_idx
            primary_r_by_fid[fid] = best_r

        kept_by_r: dict[int, list[Any]] = {}
        gained_by_fid: dict[int, list[Any]] = {}
        for fid, r_list in r_indices_by_fid.items():
            target_fid = result.color_polys[z].get(fid, [])
            if len(r_list) == 1:
                # Single region owns this filament on layer z: write target directly
                # without an unnecessary intersect+diff+union split that can re-open 1-unit seams.
                kept_by_r[r_list[0]] = list(target_fid)
                continue
            all_kept: list[Any] = []
            for r_idx in r_list:
                kept = backend.intersect(orig_z[r_idx], target_fid) if (orig_z[r_idx] and target_fid) else []
                kept_by_r[r_idx] = kept
                if kept:
                    all_kept.extend(kept)
            if target_fid:
                union_kept = backend.union(all_kept) if len(all_kept) > 1 else all_kept
                gained = backend.diff(target_fid, union_kept) if union_kept else list(target_fid)
            else:
                gained = []
            if gained:
                gained_by_fid[fid] = gained

        for r_idx, region in enumerate(regions):
            fid = fids_z[r_idx]
            st = stypes_z[r_idx]
            new_polys = list(kept_by_r.get(r_idx, []))
            if r_idx == primary_r_by_fid.get(fid) and fid in gained_by_fid:
                gained = gained_by_fid[fid]
                new_polys = backend.union(new_polys + gained) if new_polys else list(gained)
            if new_polys:
                region.slices.set(new_polys, st)
            else:
                region.slices.clear()
        layer.make_slices()

    return result.message


def _collect_orca_scene_data() -> dict[str, Any]:
    """Safely read current plate objects and filament colors on the UI thread for the Config UI."""
    objects_out: list[dict[str, Any]] = []
    filaments_out: list[dict[str, Any]] = []
    try:
        model = orca.host.model()
        if model is not None:
            for mo in model.objects():
                name = str(getattr(mo, "name", "") or "").strip()
                if not name:
                    continue
                painted = False
                try:
                    painted = bool(mo.is_mm_painted())
                except Exception:
                    pass
                extruder = 1
                try:
                    for vol in mo.volumes():
                        if vol.is_model_part():
                            eid = int(vol.extruder_id())
                            if eid > 0:
                                extruder = eid
                                break
                except Exception:
                    pass
                objects_out.append({"name": name, "painted": painted, "extruder": extruder})
    except Exception:
        pass

    try:
        bundle = orca.host.preset_bundle()
        if bundle is not None:
            cols_raw = str(bundle.full_config_value("filament_colour") or "")
            types_raw = str(bundle.full_config_value("filament_type") or "")
            names: list[str] = []
            try:
                names = list(bundle.current_filament_preset_names())
            except Exception:
                pass
            cols = [c.strip() for c in cols_raw.split(";")] if cols_raw else []
            types = [t.strip() for t in types_raw.split(";")] if types_raw else []
            count = max(len(cols), len(names), len(types))
            for i in range(count):
                color = cols[i] if i < len(cols) else ""
                label = names[i] if i < len(names) and names[i] else (types[i] if i < len(types) and types[i] else "PLA")
                filaments_out.append({"slot": i + 1, "color": color, "label": label})
    except Exception:
        pass

    language = ""
    try:
        info = orca.host.app_info()
        if isinstance(info, dict):
            language = str(info.get("language") or "")
    except Exception:
        pass

    return {"objects": objects_out, "filaments": filaments_out, "language": language}


class PaintDepthPipeline(orca.slicing.SlicingPipelineCapabilityBase):
    def get_name(self) -> str:
        return "Paint Depth"

    def get_default_config(self) -> dict[str, Any]:
        return dict(DEFAULTS)

    def has_config_ui(self) -> bool:
        return True

    def get_config_ui(self) -> str:
        return render_config_ui(DEFAULTS, host_bridge="orca", scene_data=_collect_orca_scene_data())

    def execute(self, ctx: Any) -> Any:
        if ctx.step != orca.slicing.Step.posSlice or ctx.object is None:
            return orca.ExecutionResult.success()

        base_cfg = parse_config(self.get_config())
        obj_name = ""
        try:
            obj_name = ctx.object.model_object().name or ""
        except Exception:
            pass
        cfg = resolve_object_config(base_cfg, obj_name)
        msg = apply_orca_paint_depth(ctx, cfg)
        return orca.ExecutionResult.success(msg)


@orca.plugin
class PaintDepthPluginPackage(orca.base):
    def register_capabilities(self) -> None:
        orca.register_capability(PaintDepthPipeline)
