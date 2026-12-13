"""Project analytic instrument models into the canonical annotation schema.

All coordinates come from the dial-plane homography or real 3D indicator
vertices, never from rendered pixels.  The writer directly emits the replacement
``instruments/channels/scales/indicators`` structure.
"""
from __future__ import annotations

import math

import numpy as np
from mathutils import Vector

from gauge_dataset.schema import (
    ANALOG_POINTER,
    DIGITAL_DISPLAY,
    INSTRUMENT_CLASSES,
    LIQUID_COLUMN,
    convert_pressure,
    quantity_for_unit,
)
from gauge_dataset.synth import geometry
from gauge_dataset.synth.constants import (
    LABEL_RADIUS,
    TICK_R_IN_MAJOR,
    TICK_R_IN_MINOR,
    TICK_R_OUT,
    TICK_WIDTH_MAJOR,
    TICK_WIDTH_MINOR,
)
from gauge_dataset.synth.instances import pointer_tip_local, pointer_tip_world, pointer_width_world
from gauge_dataset.synth.camera import log, project_point

POINTER_STYLES = {"pointer1": "blade", "pointer2": "needle", "pointer3": "tapered"}


def _unit_text(inst, width: float, height: float, scale_id: str | None, unit: str) -> dict | None:
    objects = getattr(inst, "unit_texts", {}) or {}
    obj = objects.get(scale_id) if scale_id is not None else None
    if obj is None:
        obj = getattr(inst, "unit_text", None)
    if obj is None:
        return None
    return {
        "content": unit,
        "bbox": _object_bbox_px(obj, width, height),
        "role": "unit",
    }


def _channel(inst, spec, indicator_id: str, scale_id: str | None, value, frac,
             is_primary: bool, width: float, height: float) -> dict:
    unit = getattr(spec, "unit", inst.unit)
    region_id = getattr(spec, "region_id", None) or getattr(inst, "region_id", "region_primary")
    channel_id = getattr(spec, "channel_id", None) or f"{quantity_for_unit(unit)}_{scale_id or indicator_id}"
    return {
        "channel_id": channel_id,
        "region_id": region_id,
        "quantity": quantity_for_unit(unit),
        "unit": unit,
        "unit_text": _unit_text(inst, width, height, scale_id, unit),
        "scale_id": scale_id,
        "indicator_id": indicator_id,
        "is_primary": bool(is_primary),
        "value": None if value is None else round(float(value), 8),
        "value_mm": getattr(spec, "value_mm", None),
        "decimals": getattr(spec, "decimals", None),
        "frac": None if frac is None else round(float(frac), 6),
    }


def _common_fields(inst, info: dict, camera_info: dict) -> dict:
    x0, y0, x1, y1 = info["bbox"]
    instrument_class = getattr(inst, "instrument_class", INSTRUMENT_CLASSES[inst.kind])
    return {
        "instrument_id": inst.idx,
        "instrument_class": instrument_class,
        "reading_method": inst.kind,
        "template_id": getattr(inst, "template_id", instrument_class),
        "template_version": int(getattr(inst, "template_version", 1)),
        "bbox_2d": [
            round(float(x0), 2), round(float(y0), 2),
            round(float(x1 - x0), 2), round(float(y1 - y0), 2),
        ],
        "footprint": [[round(float(x), 2), round(float(y), 2)] for x, y in info["poly"]],
        "viewport": {
            "view_angle_deg": round(_instance_view_angle(inst), 3),
            "camera_view_angle_deg": round(camera_info["view_angle"], 3),
            "azimuth_deg": round(camera_info["azimuth"], 3),
            "roll_deg": round(camera_info["roll"] + inst.roll, 3),
            "visibility": round(info["inside"], 4),
            "truncation": round(1.0 - info["inside"], 4),
            "occlusion": 0.0,
        },
        "regions": [],
        "channels": [],
        "scales": [],
        "indicators": [],
    }


def annotate_instance(inst, info: dict, cfg: dict, camera_info: dict) -> dict:
    """Annotate a single-pointer pressure gauge with one or more scales."""
    width, height = float(cfg["width"]), float(cfg["height"])
    primary = inst.spec
    specs = getattr(inst, "specs", None) or [primary]
    h = info["H"]
    center = info["center"]

    scales = []
    primary_ticks = None
    for index, spec in enumerate(specs):
        ticks = _build_ticks(inst, h, center, spec)
        labels = _build_labels(inst, h, center, width, height, spec)
        scale_id = getattr(spec, "scale_id", "scale_primary" if index == 0 else f"scale_{index}")
        scales.append({
            "scale_id": scale_id,
            "region_id": getattr(spec, "region_id", "region_primary"),
            "geometry_type": "arc",
            "direction": "clockwise",
            "quantity": quantity_for_unit(getattr(spec, "unit", inst.unit)),
            "unit": getattr(spec, "unit", inst.unit),
            "value_start": spec.vmin,
            "value_end": spec.vmax,
            "range": {"min": spec.vmin, "max": spec.vmax},
            "division": spec.division,
            "divisions": spec.divisions,
            "label_step": round(spec.label_step, 8),
            "span_deg": spec.span_deg,
            "angle_start_deg": round(ticks[0]["angle_deg"], 4),
            "angle_end_deg": round(ticks[-1]["angle_deg"], 4),
            "start_kp": ticks[0]["kp"],
            "end_kp": ticks[-1]["kp"],
            "model_start_deg": 90.0 + spec.span_deg / 2.0,
            "ticks": ticks,
            "labels": labels,
            "bands": list(getattr(spec, "bands", [])),
        })
        if index == 0:
            primary_ticks = ticks

    tip_px, tail_px, pointer_angle, frac_seen, reading = _build_pointer(
        inst, center, primary_ticks, width, height
    )
    scale_ids = [scale["scale_id"] for scale in scales]
    pointer_width_px = max(1.5, pointer_width_world(inst) * float(info["radius_px"]) / 2.0)
    pointer_obb = geometry.obb8(geometry.oriented_box_around_segment(tip_px, tail_px, pointer_width_px))
    indicator = {
        "indicator_id": "pointer_0",
        "region_id": "region_primary",
        "kind": "pointer",
        "obb8": pointer_obb,
        "tip_kp": _round_pt(tip_px),
        "tail_kp": _round_pt(tail_px),
        "style": POINTER_STYLES.get(_pointer_mesh_key(inst), "blade"),
        "color_rgb": _pointer_color(inst),
        "scale_ids": scale_ids,
        "angle_deg": round(pointer_angle, 4),
        "commanded_frac": round(inst.read_frac, 6),
    }

    ellipse = geometry.ellipse_from_homography(h)
    dial_bbox = geometry.bbox_of(info["circle"])
    record = _common_fields(inst, {
        **info,
        "bbox": (dial_bbox[0], dial_bbox[1], dial_bbox[2], dial_bbox[3]),
    }, camera_info)
    record.update({
        "case_mm": primary.case_mm,
        "accuracy_class": primary.accuracy,
        "regions": [{
            "region_id": "region_primary",
            "region_type": "dial",
            "bbox_2d": [
                round(float(dial_bbox[0]), 2), round(float(dial_bbox[1]), 2),
                round(float(dial_bbox[2] - dial_bbox[0]), 2), round(float(dial_bbox[3] - dial_bbox[1]), 2),
            ],
            "polygon": [_round_pt(point) for point in info["circle"]],
            "homo_region": [[round(float(v), 10) for v in row] for row in h],
            "geometry": {
                "center": _round_pt(center),
                "radius": round(float(info["radius_px"]), 3),
                "ellipse": {"a": ellipse["a"], "b": ellipse["b"], "theta_deg": ellipse["theta_deg"]},
                "dial_top": _round_pt(_project_local(h, TICK_R_OUT, 90.0)),
                "dial_right": _round_pt(_project_local(h, TICK_R_OUT, 0.0)),
            },
        }],
        "uncertainty": {
            "reading_fs": round((primary.division / 5.0) / max(primary.value_span, 1e-9), 6),
            "angle_deg": 0.5,
        },
        "scales": scales,
        "indicators": [indicator],
    })
    primary_unit = getattr(primary, "unit", inst.unit)
    for index, (spec, scale) in enumerate(zip(specs, scales)):
        target_unit = getattr(spec, "unit", inst.unit)
        if index == 0:
            value = reading
        elif primary_unit in {"MPa", "kPa", "bar", "psi", "kgf/cm²"} and target_unit in {"MPa", "kPa", "bar", "psi", "kgf/cm²"}:
            value = convert_pressure(reading, primary_unit, target_unit)
        else:
            value = spec.vmin + frac_seen * spec.value_span
        record["channels"].append(_channel(
            inst, spec, indicator["indicator_id"], scale["scale_id"], value, frac_seen,
            index == 0, width, height,
        ))
    return record


def _build_ticks(inst, h: np.ndarray, center, spec) -> list[dict]:
    step = spec.minor_step_deg
    offset = float(getattr(spec, "radial_offset", 0.0))
    tick_r_out = float(getattr(spec, "tick_r_out", TICK_R_OUT + offset))
    r_in_major = float(getattr(spec, "tick_r_in_major", TICK_R_IN_MAJOR + offset))
    r_in_minor = float(getattr(spec, "tick_r_in_minor", TICK_R_IN_MINOR + offset))
    ticks = []
    for index in range(spec.divisions + 1):
        phi = math.radians(90.0 + spec.span_deg / 2.0 - index * step)
        has_label = index in spec.label_indices
        is_major = (index % spec.label_every) == 0
        r_in = r_in_major if is_major else r_in_minor
        length = tick_r_out - r_in
        width = TICK_WIDTH_MAJOR if is_major else TICK_WIDTH_MINOR
        r_mid = r_in + length / 2.0
        radial = np.array([math.cos(phi), math.sin(phi)], dtype=float)
        tangential = np.array([-math.sin(phi), math.cos(phi)], dtype=float)
        middle = radial * r_mid
        corners = np.array([
            middle + radial * (length / 2.0) + tangential * (width / 2.0),
            middle + radial * (length / 2.0) - tangential * (width / 2.0),
            middle - radial * (length / 2.0) - tangential * (width / 2.0),
            middle - radial * (length / 2.0) + tangential * (width / 2.0),
        ], dtype=float)
        quad = geometry.apply_homography(h, corners)
        outer = geometry.apply_homography(h, [radial * tick_r_out])[0]
        ticks.append({
            "kind": "major" if is_major else "minor",
            "tick_level": "major" if is_major else "minor",
            "has_label": bool(has_label),
            "index": index,
            "angle_deg": round(_math_angle(outer, center), 4),
            "value": round(spec.value_at_division(index), 8),
            "obb8": geometry.obb8(quad),
            "kp": _round_pt(outer),
        })
    return ticks


def _build_labels(inst, h: np.ndarray, center, width: float, height: float, spec) -> list[dict]:
    labels = []
    scale_id = getattr(spec, "scale_id", "scale_primary")
    label_radius = float(getattr(spec, "label_radius", LABEL_RADIUS))
    for item in inst.texts:
        if len(item) == 2:
            item_scale, index, obj = scale_id, *item
        else:
            item_scale, index, obj = item
        if item_scale != scale_id:
            continue
        phi = math.radians(90.0 + spec.span_deg / 2.0 - index * spec.minor_step_deg)
        anchor = geometry.apply_homography(
            h, [[label_radius * math.cos(phi), label_radius * math.sin(phi)]]
        )[0]
        labels.append({
            "bbox": _object_bbox_px(obj, width, height),
            "content": str(obj.data.body),
            "role": "value",
            "conf": 1.0,
            "value": round(spec.value_at_division(index), 8),
            "decimals": spec.decimals,
            "angle_deg": round(_math_angle(anchor, center), 4),
        })
    return labels


def _build_pointer(inst, center, ticks: list[dict], width: float, height: float):
    spec = inst.spec
    tip_local = pointer_tip_local(inst)
    tip_px = project_point(pointer_tip_world(inst), width, height)
    pointer_angle = _math_angle(tip_px, center)
    local_angle = math.degrees(math.atan2(tip_local[1], tip_local[0])) % 360.0
    frac_seen = ((spec.start_deg - local_angle) % 360.0) / spec.span_deg
    if not -0.02 <= frac_seen <= 1.02:
        raise RuntimeError(
            f"pointer angle out of arc inst={inst.idx}: local={local_angle:.2f} "
            f"frac={frac_seen:.3f} start={spec.start_deg:.2f} span={spec.span_deg}"
        )
    frac_seen = min(1.0, max(0.0, frac_seen))
    if abs(frac_seen - inst.read_frac) > 0.02:
        log(f"  WARN inst={inst.idx} commanded={inst.read_frac:.4f} seen={frac_seen:.4f}")
    tail_px = project_point(inst.pointer.matrix_world.translation, width, height)
    reading = spec.vmin + frac_seen * spec.value_span
    return tip_px, tail_px, pointer_angle, frac_seen, reading


def _project_local(h: np.ndarray, radius: float, angle_deg: float):
    rad = math.radians(angle_deg)
    return geometry.apply_homography(h, [[radius * math.cos(rad), radius * math.sin(rad)]])[0]


def _round_pt(point) -> list[float]:
    return [round(float(point[0]), 2), round(float(point[1]), 2)]


def _math_angle(point, center) -> float:
    dy = -(float(point[1]) - float(center[1]))
    dx = float(point[0]) - float(center[0])
    return math.degrees(math.atan2(dy, dx)) % 360.0


def _object_bbox_px(obj, width: float, height: float) -> list[float]:
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    pts = np.array([project_point(c, width, height) for c in corners], dtype=float)
    bbox = geometry.bbox_of(pts)
    return [round(float(v), 2) for v in bbox]


def _pointer_mesh_key(inst) -> str:
    return inst.pointer.name.rsplit("_", 1)[-1]


def _pointer_color(inst) -> list[int]:
    try:
        mat = inst.pointer.data.materials[0]
    except (IndexError, AttributeError):
        return [30, 30, 30]
    if mat is None or not getattr(mat, "use_nodes", False):
        return [30, 30, 30]
    for node in mat.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            color = node.inputs["Base Color"].default_value
            return [int(round(min(1.0, max(0.0, color[i])) * 255)) for i in range(3)]
    return [30, 30, 30]


def _instance_view_angle(inst) -> float:
    import bpy
    cam_pos = bpy.data.objects["Camera"].location
    dial_pos = inst.empty.matrix_world.translation
    direction = (cam_pos - dial_pos).normalized()
    cos_angle = max(-1.0, min(1.0, direction.z))
    return math.degrees(math.acos(cos_angle))


def annotate_gauge(inst, info: dict, cfg: dict, camera_info: dict) -> dict:
    if getattr(inst, "instrument_class", None) == "thermo_hygrometer":
        from gauge_dataset.modeling.thermo_hygrometer import annotate_thermo_hygrometer

        return annotate_thermo_hygrometer(inst, info, cfg, camera_info)
    kind = getattr(inst, "kind", ANALOG_POINTER)
    if kind == ANALOG_POINTER:
        return annotate_instance(inst, info, cfg, camera_info)
    if kind == DIGITAL_DISPLAY:
        return _annotate_digital(inst, info, cfg, camera_info)
    if kind == LIQUID_COLUMN:
        return _annotate_liquid(inst, info, cfg, camera_info)
    raise ValueError(f"unknown reading_method {kind!r}")


def _project_instance_point(inst, point, width: float, height: float):
    world = inst.empty.matrix_world @ Vector((float(point[0]), float(point[1]), float(point[2])))
    return project_point(world, width, height)


def _local_bbox(inst, points, width: float, height: float) -> list[float]:
    projected = np.array([_project_instance_point(inst, point, width, height) for point in points])
    return [round(float(value), 2) for value in geometry.bbox_of(projected)]


def _make_region(region_id: str, region_type: str, polygon, homography) -> dict:
    bbox = geometry.bbox_of(np.asarray(polygon, dtype=float))
    return {
        "region_id": region_id,
        "region_type": region_type,
        "bbox_2d": [
            round(float(bbox[0]), 2), round(float(bbox[1]), 2),
            round(float(bbox[2] - bbox[0]), 2), round(float(bbox[3] - bbox[1]), 2),
        ],
        "polygon": [_round_pt(point) for point in polygon],
        "homo_region": [[round(float(value), 10) for value in row] for row in homography],
        "geometry": {},
    }


def _annotate_digital(inst, info: dict, cfg: dict, camera_info: dict) -> dict:
    width, height = float(cfg["width"]), float(cfg["height"])
    spec = inst.spec
    record = _common_fields(inst, info, camera_info)
    display_quad = [
        _round_pt(_project_instance_point(inst, point, width, height)) for point in inst.screen_quad
    ]
    homography = geometry.solve_homography(
        np.asarray([(point[0], point[1]) for point in inst.screen_quad], dtype=float),
        np.asarray(display_quad, dtype=float),
    )
    record["regions"] = [_make_region("region_primary", "display", display_quad, homography)]
    indicator = {
        "indicator_id": "display_0",
        "region_id": "region_primary",
        "kind": "digital_display",
        "display_quad": display_quad,
        "display_text": spec.text,
        "screen_mode": spec.mode,
        "status": "blank" if not str(spec.text).strip() else ("overload" if spec.overload else "normal"),
        "overload": bool(spec.overload),
        "resolution_mm": getattr(spec, "resolution_mm", None),
        "char_boxes": [],
    }
    for cell in inst.cells:
        if cell["ch"] == " ":
            continue
        z = float(getattr(inst, "char_z", 0.006))
        corners = [
            (cell["x0"], cell["y0"], z), (cell["x1"], cell["y0"], z),
            (cell["x1"], cell["y1"], z), (cell["x0"], cell["y1"], z),
        ]
        indicator["char_boxes"].append({"ch": cell["ch"], "bbox": _local_bbox(inst, corners, width, height)})
    record["indicators"] = [indicator]
    record["channels"] = [_channel(
        inst, spec, indicator["indicator_id"], None, spec.value, None, True, width, height,
    )]
    return record


def _annotate_liquid(inst, info: dict, cfg: dict, camera_info: dict) -> dict:
    width, height = float(cfg["width"]), float(cfg["height"])
    spec = inst.spec
    record = _common_fields(inst, info, camera_info)
    local_panel = inst.footprint_local()[:4]
    panel_points = [_project_instance_point(inst, point, width, height) for point in local_panel]
    homography = geometry.solve_homography(
        np.asarray([(point[0], point[1]) for point in local_panel], dtype=float),
        np.asarray(panel_points, dtype=float),
    )
    record["regions"] = [_make_region("region_primary", "panel", info["poly"], homography)]
    fraction = (float(spec.value) - float(spec.vmin)) / (float(spec.vmax) - float(spec.vmin))
    scale = {
        "scale_id": "temperature_scale",
        "region_id": "region_primary",
        "geometry_type": "line",
        "direction": "increasing",
        "quantity": quantity_for_unit(spec.unit),
        "unit": spec.unit,
        "value_start": float(spec.vmin),
        "value_end": float(spec.vmax),
        "range": {"min": float(spec.vmin), "max": float(spec.vmax)},
        "division": round(float(spec.division), 6),
        "divisions": int(round((float(spec.vmax) - float(spec.vmin)) / float(spec.division))),
        "label_step": round(float(spec.division) * max(1, int(spec.label_every)), 6),
        "scale_min_pt": _round_pt(_project_instance_point(inst, inst.scale_min_pt, width, height)),
        "scale_max_pt": _round_pt(_project_instance_point(inst, inst.scale_max_pt, width, height)),
        "ticks": [],
        "labels": [],
        "bands": [],
    }
    indicator = {
        "indicator_id": "column_0",
        "region_id": "region_primary",
        "kind": "liquid_column",
        "column_top": _round_pt(_project_instance_point(inst, inst.column_top, width, height)),
        "tube_axis": [_round_pt(_project_instance_point(inst, point, width, height)) for point in inst.tube_axis],
    }
    record["scales"] = [scale]
    record["indicators"] = [indicator]
    record["channels"] = [_channel(
        inst, spec, indicator["indicator_id"], scale["scale_id"], spec.value, fraction, True, width, height,
    )]
    return record
