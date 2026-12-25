"""OrcaSlicer 2.5+ SlicingPipeline adapter for Paint Depth Core.

Implements `GeometryBackend` directly over OrcaSlicer's native C++ `orca.host.ExPolygon`
Clipper operations (zero external Python dependencies) and hooks `orca.slicing.Step.posSlice`.
"""

from __future__ import annotations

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
                        if len(res) == 1:
                            out.pop(idx)
                            nbb = self.bbox(res[0])
                            if nbb is not None:
                                pending.append((res[0], nbb))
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


def apply_orca_paint_depth(ctx: Any, cfg: dict[str, Any]) -> str:
    """Extract OrcaSlicer layer regions, run core V6 Paint Depth, and write results back."""
    obj = ctx.object
    layers = obj.layers()
    num_layers = len(layers)
    if num_layers == 0:
        return ""

    if parse_bool(obj.config_value("interlocking_beam"), False):
        return ""

    if float(cfg["depth_percent"]) >= 100.0:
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
    nozzle_mm = parse_first_float(ctx.config_value("nozzle_diameter"), 0.4)
    if nozzle_mm <= 0.05:
        nozzle_mm = 0.4
    default_lw = resolve_line_width_mm(ctx.config_value("line_width"), nozzle_mm, nozzle_mm * 1.05)

    default_fid = next(iter(part_extruders)) if len(part_extruders) == 1 else 0
    layer_region_fids: list[list[int]] = []
    layer_region_stypes: list[list[Any]] = []
    layer_inputs: list[LayerInput] = []
    all_fids: set[int] = set()
    active_fids: set[int] = set()

    for layer in layers:
        if ctx.cancelled():
            return "cancelled"
        ls = list(layer.lslices())
        reg_fids: list[int] = []
        reg_stypes: list[Any] = []
        wall_specs: list[WallLineSpec] = []
        cdict: dict[int, list[Any]] = {}

        for region in layer.regions():
            fid_str = region.config_value("outer_wall_filament_id") or region.config_value("wall_filament")
            fid = int(parse_first_float(fid_str, float(default_fid or 1)))
            if fid <= 0:
                fid = default_fid or 1
            reg_fids.append(fid)
            all_fids.add(fid)

            reg_lw = resolve_line_width_mm(region.config_value("line_width"), nozzle_mm, default_lw)
            ext_w = resolve_line_width_mm(region.config_value("outer_wall_line_width"), nozzle_mm, reg_lw)
            in_w = resolve_line_width_mm(region.config_value("inner_wall_line_width"), nozzle_mm, reg_lw)
            wall_specs.append(WallLineSpec(outer_wall_mm=ext_w, inner_wall_mm=in_w))

            surfs = region.slices.surfaces
            st = surfs[0].surface_type if surfs else orca.host.stInternal
            reg_stypes.append(st)
            if surfs:
                active_fids.add(fid)
                ex_list = [s.expolygon for s in surfs]
                if fid in cdict:
                    cdict[fid].extend(ex_list)
                else:
                    cdict[fid] = ex_list

        for fid, plist in list(cdict.items()):
            if len(plist) > 1:
                cdict[fid] = backend.union(plist)

        layer_region_fids.append(reg_fids)
        layer_region_stypes.append(reg_stypes)
        layer_inputs.append(
            LayerInput(
                slice_z_mm=float(layer.slice_z),
                height_mm=float(layer.height),
                islands=ls,
                color_polys=cdict,
                wall_specs=wall_specs,
            )
        )

    top_n = max(0, int(round(parse_first_float(obj.config_value("top_color_penetration_layers"), 5.0))))
    bot_n = max(0, int(round(parse_first_float(obj.config_value("bottom_color_penetration_layers"), 3.0))))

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
    )

    result = run_paint_depth(obj_input, backend, cfg, is_cancelled=ctx.cancelled)
    if result.cancelled or not result.applied:
        return result.message

    for z in range(num_layers):
        if not result.layers_modified[z]:
            continue
        layer = layers[z]
        regions = layer.regions()
        written_fids: set[int] = set()
        for r_idx, region in enumerate(regions):
            fid = layer_region_fids[z][r_idx]
            st = layer_region_stypes[z][r_idx]
            if fid in written_fids:
                region.slices.clear()
                continue
            written_fids.add(fid)
            new_polys = result.color_polys[z].get(fid, [])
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
            cols = [c.strip() for c in cols_raw.split(";") if c.strip()] if cols_raw else []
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
