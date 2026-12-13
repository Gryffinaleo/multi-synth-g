from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bpy
import numpy as np
from mathutils import Vector

from gauge_dataset.modeling.common import (
    apply_palette,
    material,
    object_by_source_name,
    reset_scene,
    save_template,
    tag,
)
from gauge_dataset.schema import THERMO_HYGROMETER, quantity_for_unit
from gauge_dataset.synth import geometry
from gauge_dataset.synth.annotate import _common_fields
from gauge_dataset.synth.camera import project_point
from gauge_dataset.synth.gauge_types import ANALOG
from gauge_dataset.synth.meshkit import add_box, add_cylinder, add_text
from gauge_dataset.synth.scene import link
from gauge_dataset.synth.assets.assetlib import instantiate
from gauge_dataset.modeling.detail import antireflective_glass, bevel, lathe, screw, torus


ACTIVE_THERMO_TEMPLATES = ("round_hygro", "circular_hygro")
CHANNEL_LAYOUTS = {
    "round_hygro": {
        "bounds": [-1.29, 1.29, -1.29, 1.53],
        "channels": [(0.0, 0.0, 0.88), (0.0, 0.0, 1.12)],
    },
    "circular_hygro": {
        "bounds": [-1.25, 1.25, -1.25, 1.25],
        "channels": [(0.0, 0.22, 0.82), (0.0, -0.58, 0.32)],
    },
}
CHANNEL_NAMES = ("temperature", "humidity")
RANGES = {"temperature": (-30.0, 50.0), "humidity": (0.0, 100.0)}
UNITS = {"temperature": "°C", "humidity": "%RH"}
DIVISIONS = {"temperature": 2.0, "humidity": 2.0}
BANDS = {"temperature": (18.0, 24.0), "humidity": (40.0, 60.0)}
LABEL_SIZE_FACTOR = 0.145
UNIT_SIZE_FACTOR = 0.170


def template_spec(template_id: str) -> dict:
    layout = CHANNEL_LAYOUTS[template_id]
    channels = []
    for channel, (cx, cy, radius) in zip(CHANNEL_NAMES, layout["channels"]):
        vmin, vmax = RANGES[channel]
        channels.append({
            "channel_id": channel,
            "region_id": f"region_{channel}",
            "scale_id": f"scale_{channel}",
            "indicator_id": f"pointer_{channel}",
            "quantity": channel,
            "unit": UNITS[channel],
            "value_start": vmin,
            "value_end": vmax,
            "division": DIVISIONS[channel],
            "label_step": 10.0,
            "center": [cx, cy],
            "radius": radius,
            "start_deg": 210.0,
            "span_deg": 240.0,
            "band": {"value_start": BANDS[channel][0], "value_end": BANDS[channel][1]},
            "template_id": template_id,
        })
    return {"bounds": layout["bounds"], "channels": channels}


def _build_band(name: str, spec: dict, mat) -> None:
    cx, cy = spec["center"]
    radius = spec["radius"]
    vmin, vmax = spec["value_start"], spec["value_end"]
    band = spec["band"]
    start = spec["start_deg"] - (band["value_start"] - vmin) / (vmax - vmin) * spec["span_deg"]
    end = spec["start_deg"] - (band["value_end"] - vmin) / (vmax - vmin) * spec["span_deg"]
    angles = np.linspace(math.radians(start), math.radians(end), 72)
    vertices = []
    for angle in angles:
        for radial in (0.972, 1.012):
            vertices.append((cx + radius * radial * math.cos(angle), cy + radius * radial * math.sin(angle), 0.010))
    faces = [(2 * index, 2 * index + 1, 2 * index + 3, 2 * index + 2) for index in range(len(angles) - 1)]
    mesh = bpy.data.meshes.new(f"{name}_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    link(obj)


def _build_pointer(spec: dict, pointer_mat, hub_mat, dark_mat) -> None:
    channel = spec["channel_id"]
    cx, cy = spec["center"]
    radius = spec["radius"]
    outline = [
        (0.0, 0.88), (0.022, 0.72), (0.032, 0.10), (0.048, -0.06),
        (0.026, -0.15), (-0.026, -0.15), (-0.048, -0.06), (-0.032, 0.10), (-0.022, 0.72),
    ]
    count = len(outline)
    vertices = [(x, y, z) for z in (-0.007, 0.007) for x, y in outline]
    faces = [tuple(range(count - 1, -1, -1)), tuple(range(count, 2 * count))]
    for index in range(count):
        nxt = (index + 1) % count
        faces.append((index, nxt, count + nxt, count + index))
    mesh = bpy.data.meshes.new(f"POINTER_{channel}_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(pointer_mat)
    pointer = bpy.data.objects.new(f"POINTER_{channel}", mesh)
    link(pointer)
    pointer.location = (cx, cy, 0.047 if channel == "temperature" else 0.037)
    pointer.scale = (radius, radius, radius)
    pointer["channel_id"] = channel
    bevel(pointer, 0.006, 3)
    hub = add_cylinder(f"HUB_{channel}", radius * 0.060, 0.040, (cx, cy, 0.066), material=hub_mat, segments=64)
    bevel(hub, radius * 0.008, 3)
    screw(f"PIVOT_{channel}", (cx, cy, 0.091), radius * 0.027, hub_mat, dark_mat)


def _build_dial(spec: dict, font, bold_font, ink, temp_mat, humidity_mat, band_mat, hub_mat) -> None:
    channel = spec["channel_id"]
    cx, cy = spec["center"]
    radius = spec["radius"]
    vmin, vmax = spec["value_start"], spec["value_end"]
    division = spec["division"]
    divisions = int(round((vmax - vmin) / division))
    label_every = int(round(spec["label_step"] / division))
    for index in range(divisions + 1):
        value = vmin + index * division
        angle_deg = spec["start_deg"] - index * spec["span_deg"] / divisions
        angle = math.radians(angle_deg)
        major = index % label_every == 0
        inner = 0.84 if major else 0.91
        length = 1.0 - inner
        width = 0.020 if major else 0.009
        radial = np.array([math.cos(angle), math.sin(angle)])
        middle = radial * ((1.0 + inner) / 2.0)
        obj = add_box(
            f"TICK_{channel}_{index}",
            (length * radius, width * radius, 0.006),
            (cx + middle[0] * radius, cy + middle[1] * radius, 0.021),
            rotation=(0.0, 0.0, angle),
            material=ink,
        )
        obj["channel_id"] = channel
        obj["value"] = float(value)
        obj["tick_level"] = "major" if major else "minor"
        if major:
            add_text(
                f"LABEL_{channel}_{index}", f"{value:g}", radius * LABEL_SIZE_FACTOR,
                (cx + 0.68 * radius * math.cos(angle), cy + 0.68 * radius * math.sin(angle), 0.027),
                font, ink,
            )
    if spec["template_id"] == "round_hygro":
        unit_x = cx + (0.30 if channel == "temperature" else -0.30)
        unit_y = cy - 0.42
    else:
        unit_x = cx
        unit_y = cy - 0.36 * radius
    add_text(f"UNIT_{channel}", spec["unit"], radius * UNIT_SIZE_FACTOR, (unit_x, unit_y, 0.030), bold_font, ink)
    if spec["template_id"] == "circular_hygro" and channel == "temperature":
        add_text(f"TITLE_{channel}", "TEMPERATURE", radius * 0.070, (cx, cy - 0.51 * radius, 0.028), font, ink)
    _build_band(f"BAND_{channel}", spec, band_mat)
    pointer_mat = temp_mat if channel == "temperature" else humidity_mat
    _build_pointer(spec, pointer_mat, hub_mat, ink)


def _round_case(template_id, body_mat, panel_mat, trim_mat, glass, subdial=False):
    case = add_cylinder("CASE", 1.22 if not subdial else 1.21, 0.30, (0.0, 0.0, -0.16), material=body_mat, segments=192)
    tag(case, "body")
    bevel(case, 0.045, 4)
    panel = add_cylinder("PANEL", 1.145 if not subdial else 1.115, 0.042, (0.0, 0.0, -0.018), material=panel_mat, segments=192)
    tag(panel, "panel")
    bevel(panel, 0.012, 3)
    lathe("BEZEL", [
        (1.13, 0.00), (1.13, 0.12), (1.16, 0.17), (1.22, 0.19),
        (1.27, 0.12), (1.28, 0.01), (1.25, -0.10), (1.18, -0.13), (1.16, -0.02),
    ], trim_mat, 192)
    torus("BEZEL_POLISHED_LIP", 1.145, 0.015, (0.0, 0.0, 0.157), trim_mat)
    lens = add_cylinder("GLASS", 1.135 if not subdial else 1.105, 0.018, (0.0, 0.0, 0.145), material=glass, segments=192)
    tag(lens, "glass")
    bevel(lens, 0.008, 3)
    if subdial:
        torus("SUBDIAL_BEZEL", 0.333, 0.012, (0.0, -0.58, 0.030), trim_mat)
    else:
        torus("HANGER", 0.12, 0.025, (0.0, 1.39, -0.06), trim_mat)
        lug = add_box("HANGER_LUG", (0.16, 0.20, 0.12), (0.0, 1.22, -0.08), material=trim_mat)
        bevel(lug, 0.035, 4, apply_scale=True)


def build_template(template_id: str, output_root: Path) -> Path:
    if template_id not in ACTIVE_THERMO_TEMPLATES:
        raise ValueError(f"unsupported or excluded thermo-hygrometer template: {template_id}")
    reset_scene()
    spec = template_spec(template_id)
    root = bpy.data.objects.new("MODEL_ROOT", None)
    link(root)
    body_mat = tag_material("body", (0.54, 0.32, 0.11, 1.0) if template_id == "round_hygro" else (0.70, 0.72, 0.70, 1.0), 0.30)
    panel_mat = tag_material("panel", (0.91, 0.89, 0.82, 1.0), 0.58)
    trim_mat = material(f"{template_id}_machined_trim", (0.64, 0.40, 0.15, 1.0) if template_id == "round_hygro" else (0.55, 0.59, 0.62, 1.0), roughness=0.22, metallic=0.95, coat=0.16)
    ink = material(f"{template_id}_ink", (0.012, 0.017, 0.020, 1.0), roughness=0.62)
    temp_mat = material(f"{template_id}_temperature_pointer", (0.46, 0.018, 0.012, 1.0), roughness=0.24, metallic=0.30, coat=0.25)
    humidity_mat = material(f"{template_id}_humidity_pointer", (0.009, 0.014, 0.018, 1.0) if template_id == "round_hygro" else (0.018, 0.08, 0.26, 1.0), roughness=0.25, metallic=0.60)
    band_mat = material(f"{template_id}_comfort_band", (0.12, 0.34, 0.20, 1.0), roughness=0.60)
    hub_mat = material(f"{template_id}_hub_metal", (0.40, 0.27, 0.10, 1.0), roughness=0.23, metallic=0.92)
    glass = antireflective_glass(f"{template_id}_glass")
    _round_case(template_id, body_mat, panel_mat, trim_mat, glass, subdial=template_id == "circular_hygro")
    fonts = Path(__file__).resolve().parents[2] / "assets" / "font_files"
    font = bpy.data.fonts.load(str(fonts / "arial.ttf"))
    bold_font = bpy.data.fonts.load(str(fonts / "arialbd.ttf"))
    for channel_spec in spec["channels"]:
        _build_dial(channel_spec, font, bold_font, ink, temp_mat, humidity_mat, band_mat, hub_mat)
    if template_id == "round_hygro":
        add_text("FACE_BRAND", "PRECISION", 0.075, (0.0, -0.70, 0.030), bold_font, ink)
        add_text("FACE_SUBTITLE", "THERMO  •  HYGROMETER", 0.034, (0.0, -0.79, 0.030), font, ink)
    else:
        add_text("FACE_BRAND", "THERMO  •  HYGROMETER", 0.044, (0.0, -1.005, 0.030), font, ink)
    return save_template(root, template_id, 2, output_root / template_id / "template.blend", spec)


def tag_material(role: str, color, roughness: float):
    mat = material(f"phase2_{role}", color, roughness=roughness, metallic=0.25 if role == "body" else 0.0)
    mat["style_role"] = role
    return mat


class ThermoHygrometerInstance:
    kind = ANALOG
    instrument_class = THERMO_HYGROMETER

    def __init__(self, template, idx: int, xy, roll: float, readings: dict, palette: str):
        self.idx = idx
        self.empty = bpy.data.objects.new(f"GEN_phase2_thermo_{idx}", None)
        link(self.empty)
        self.empty.location = Vector((float(xy[0]), float(xy[1]), 0.0))
        self.empty.rotation_euler.z = math.radians(float(roll))
        self.roll = float(roll)
        self.template_id = template.id
        self.template_version = int(template.meta["template_version"])
        self.objs = instantiate(template, idx, self.empty)
        self.channels = []
        for source in template.meta["channels"]:
            channel = dict(source)
            value = float(readings.get(channel["channel_id"], (channel["value_start"] + channel["value_end"]) / 2.0))
            if not channel["value_start"] <= value <= channel["value_end"]:
                raise ValueError(f"{channel['channel_id']} reading {value} is outside its scale")
            fraction = (value - channel["value_start"]) / (channel["value_end"] - channel["value_start"])
            pointer = object_by_source_name(self.objs, f"POINTER_{channel['channel_id']}")
            pointer.rotation_euler.z = math.radians(channel["start_deg"] - fraction * channel["span_deg"] - 90.0)
            channel.update({"value": value, "frac": fraction, "pointer_object": pointer})
            self.channels.append(channel)
        self._bounds = template.meta["bounds"]
        self.width = self._bounds[1] - self._bounds[0]
        self.height = self._bounds[3] - self._bounds[2]
        apply_palette(self.objs, palette, idx)

    @property
    def name(self) -> str:
        return f"g{self.idx}"

    def footprint_local(self):
        x0, x1, y0, y1 = self._bounds
        return [(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)]

    def size_metric(self):
        return "width", self.width


def _project_local(instance, point, width: int, height: int):
    return project_point(instance.empty.matrix_world @ Vector(point), width, height)


def _object_bbox(obj, width: int, height: int) -> list[float]:
    points = [project_point(obj.matrix_world @ Vector(corner), width, height) for corner in obj.bound_box]
    return [round(float(value), 2) for value in geometry.bbox_of(np.asarray(points))]


def _round_point(point) -> list[float]:
    return [round(float(point[0]), 2), round(float(point[1]), 2)]


def _image_angle(point, center) -> float:
    return math.degrees(math.atan2(-(float(point[1]) - center[1]), float(point[0]) - center[0])) % 360.0


def _region_geometry(instance, channel: dict, width: int, height: int):
    cx, cy = channel["center"]
    radius = channel["radius"]
    local = np.array([[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]])
    world = [(cx + radius * x, cy + radius * y, channel.get("plane_z", 0.022)) for x, y in local]
    projected = np.asarray([_project_local(instance, point, width, height) for point in world])
    homography = geometry.solve_homography(local, projected)
    center = geometry.apply_homography(homography, [[0.0, 0.0]])[0]
    circle = geometry.apply_homography(homography, geometry.circle_points(1.0, 64))
    return homography, center, circle


def _pointer_annotation(instance, channel: dict, homography, center, radius_px: float, width: int, height: int):
    pointer = channel["pointer_object"]
    world_tip = pointer.matrix_world @ Vector((0.0, 0.88, 0.0))
    tip = project_point(world_tip, width, height)
    tail = project_point(pointer.matrix_world @ Vector((0.0, -0.15, 0.0)), width, height)
    # The physical reading is the needle's normal projection onto the printed
    # scale. A camera-ray projection would encode parallax instead of the true
    # instrument value. Keep the actual elevated needle pixels for detection.
    plane_point = instance.empty.matrix_world @ Vector((channel["center"][0], channel["center"][1], channel.get("plane_z", 0.022)))
    plane_normal = (instance.empty.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    scale_tip_world = world_tip - plane_normal * (world_tip - plane_point).dot(plane_normal)
    reading_tip = project_point(scale_tip_world, width, height)
    local_tip = geometry.apply_homography(np.linalg.inv(homography), [reading_tip])[0]
    local_angle = math.degrees(math.atan2(local_tip[1], local_tip[0])) % 360.0
    fraction = ((channel["start_deg"] - local_angle) % 360.0) / channel["span_deg"]
    # At the exact lower bound, floating-point projection can produce a tiny
    # negative angle whose modulo is one full turn rather than zero.
    if math.isclose(fraction, 360.0 / channel["span_deg"], abs_tol=1e-6):
        fraction = 0.0
    if not -0.001 <= fraction <= 1.001:
        raise RuntimeError(f"pointer fraction outside scale: {channel['channel_id']} {fraction}")
    fraction = min(1.0, max(0.0, fraction))
    if abs(fraction - channel["frac"]) > 1e-5:
        raise RuntimeError(f"pointer mapping mismatch: {channel['channel_id']} {fraction} != {channel['frac']}")
    value = channel["value_start"] + fraction * (channel["value_end"] - channel["value_start"])
    obb = geometry.obb8(geometry.oriented_box_around_segment(tip, tail, max(1.5, 0.07 * radius_px)))
    return {
        "indicator_id": channel["indicator_id"],
        "region_id": channel["region_id"],
        "kind": "pointer",
        "obb8": obb,
        "tip_kp": _round_point(tip),
        "tail_kp": _round_point(tail),
        "style": "needle",
        "color_rgb": [180, 35, 30] if channel["channel_id"] == "temperature" else [30, 65, 150],
        "scale_ids": [channel["scale_id"]],
        "angle_deg": round(_image_angle(tip, center), 4),
        "commanded_frac": round(channel["frac"], 8),
    }, fraction, value


def _scale_annotation(instance, channel: dict, homography, center, width: int, height: int):
    ticks = []
    labels = []
    vmin, vmax = channel["value_start"], channel["value_end"]
    divisions = int(round((vmax - vmin) / channel["division"]))
    label_every = int(round(channel["label_step"] / channel["division"]))
    for index in range(divisions + 1):
        value = vmin + index * channel["division"]
        angle_deg = channel["start_deg"] - index * channel["span_deg"] / divisions
        angle = math.radians(angle_deg)
        major = index % label_every == 0
        inner = 0.84 if major else 0.91
        width_norm = 0.025 if major else 0.012
        radial = np.array([math.cos(angle), math.sin(angle)])
        tangent = np.array([-math.sin(angle), math.cos(angle)])
        middle = radial * ((1.0 + inner) / 2.0)
        length = 1.0 - inner
        corners = np.array([
            middle + radial * (length / 2.0) + tangent * (width_norm / 2.0),
            middle + radial * (length / 2.0) - tangent * (width_norm / 2.0),
            middle - radial * (length / 2.0) - tangent * (width_norm / 2.0),
            middle - radial * (length / 2.0) + tangent * (width_norm / 2.0),
        ])
        outer = geometry.apply_homography(homography, [radial])[0]
        ticks.append({
            "kind": "major" if major else "minor",
            "tick_level": "major" if major else "minor",
            "has_label": major,
            "index": index,
            "angle_deg": round(_image_angle(outer, center), 4),
            "value": round(value, 8),
            "obb8": geometry.obb8(geometry.apply_homography(homography, corners)),
            "kp": _round_point(outer),
        })
        if major:
            label = object_by_source_name(instance.objs, f"LABEL_{channel['channel_id']}_{index}")
            labels.append({
                "bbox": _object_bbox(label, width, height),
                "content": str(label.data.body),
                "role": "value",
                "conf": 1.0,
                "value": round(value, 8),
                "decimals": 0,
                "angle_deg": round(_image_angle(outer, center), 4),
            })
    start = geometry.apply_homography(homography, [[math.cos(math.radians(channel["start_deg"])), math.sin(math.radians(channel["start_deg"]))]])[0]
    end_angle = channel["start_deg"] - channel["span_deg"]
    end = geometry.apply_homography(homography, [[math.cos(math.radians(end_angle)), math.sin(math.radians(end_angle))]])[0]
    return {
        "scale_id": channel["scale_id"],
        "region_id": channel["region_id"],
        "geometry_type": "arc",
        "direction": "clockwise",
        "quantity": channel["quantity"],
        "unit": channel["unit"],
        "value_start": vmin,
        "value_end": vmax,
        "range": {"min": vmin, "max": vmax},
        "division": channel["division"],
        "divisions": divisions,
        "label_step": channel["label_step"],
        "span_deg": channel["span_deg"],
        "angle_start_deg": round(_image_angle(start, center), 4),
        "angle_end_deg": round(_image_angle(end, center), 4),
        "start_kp": _round_point(start),
        "end_kp": _round_point(end),
        "ticks": ticks,
        "labels": labels,
        "bands": [{**channel["band"], "color_rgb": [40, 122, 66]}],
    }


def annotate_thermo_hygrometer(instance, info: dict, cfg: dict, camera_info: dict) -> dict:
    width, height = int(cfg["width"]), int(cfg["height"])
    record = _common_fields(instance, info, camera_info)
    for index, channel in enumerate(instance.channels):
        homography, center, circle = _region_geometry(instance, channel, width, height)
        radius_px = geometry.mean_radius(center, circle)
        ellipse = geometry.ellipse_from_homography(homography)
        bbox = geometry.bbox_of(circle)
        record["regions"].append({
            "region_id": channel["region_id"],
            "region_type": "dial",
            "bbox_2d": [round(bbox[0], 2), round(bbox[1], 2), round(bbox[2] - bbox[0], 2), round(bbox[3] - bbox[1], 2)],
            "polygon": [_round_point(point) for point in circle],
            "homo_region": [[round(float(value), 10) for value in row] for row in homography],
            "geometry": {
                "center": _round_point(center),
                "radius": round(radius_px, 3),
                "ellipse": ellipse,
                "dial_top": _round_point(geometry.apply_homography(homography, [[0.0, 1.0]])[0]),
                "dial_right": _round_point(geometry.apply_homography(homography, [[1.0, 0.0]])[0]),
            },
        })
        scale = _scale_annotation(instance, channel, homography, center, width, height)
        pointer, fraction, value = _pointer_annotation(instance, channel, homography, center, radius_px, width, height)
        unit_obj = object_by_source_name(instance.objs, f"UNIT_{channel['channel_id']}")
        record["scales"].append(scale)
        record["indicators"].append(pointer)
        record["channels"].append({
            "channel_id": channel["channel_id"],
            "region_id": channel["region_id"],
            "quantity": quantity_for_unit(channel["unit"]),
            "unit": channel["unit"],
            "unit_text": {"content": channel["unit"], "bbox": _object_bbox(unit_obj, width, height), "role": "unit"},
            "scale_id": channel["scale_id"],
            "indicator_id": channel["indicator_id"],
            "is_primary": index == 0,
            "value": round(value, 8),
            "value_mm": None,
            "decimals": 0,
            "frac": round(fraction, 8),
        })
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--template", required=True, choices=sorted(CHANNEL_LAYOUTS))
    parser.add_argument("--out", type=Path, default=Path("assets/generated"))
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    print(build_template(args.template, args.out))


if __name__ == "__main__":
    main()
