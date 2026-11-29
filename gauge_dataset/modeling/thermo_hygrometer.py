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
from gauge_dataset.synth_assets.assetlib import instantiate


CHANNEL_LAYOUTS = {
    "split_square_hygrometer": {
        "bounds": [-1.22, 1.22, -1.02, 1.02],
        "channels": [(-0.60, 0.0, 0.48), (0.60, 0.0, 0.48)],
    },
    "circular_subdial_hygrometer": {
        "bounds": [-1.20, 1.20, -1.20, 1.20],
        "channels": [(0.0, 0.22, 0.82), (0.0, -0.58, 0.30)],
    },
    "vertical_dual_hygrometer": {
        "bounds": [-0.72, 0.72, -1.18, 1.18],
        "channels": [(0.0, 0.56, 0.48), (0.0, -0.56, 0.48)],
    },
}
CHANNEL_NAMES = ("temperature", "humidity")
RANGES = {"temperature": (-30.0, 50.0), "humidity": (0.0, 100.0)}
UNITS = {"temperature": "°C", "humidity": "%RH"}
DIVISIONS = {"temperature": 2.0, "humidity": 2.0}
BANDS = {"temperature": (18.0, 24.0), "humidity": (40.0, 60.0)}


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
        })
    return {"bounds": layout["bounds"], "channels": channels}


def sample_thermo_hygrometer_readings(channels: list[dict], rng) -> dict[str, float]:
    readings = {}
    for channel in channels:
        division = float(channel["division"])
        divisions = int(round((channel["value_end"] - channel["value_start"]) / division))
        index = rng.randrange(divisions + 1)
        readings[channel["channel_id"]] = channel["value_start"] + index * division
    return readings


def _build_band(name: str, spec: dict, mat) -> None:
    cx, cy = spec["center"]
    radius = spec["radius"]
    vmin, vmax = spec["value_start"], spec["value_end"]
    band = spec["band"]
    start = spec["start_deg"] - (band["value_start"] - vmin) / (vmax - vmin) * spec["span_deg"]
    end = spec["start_deg"] - (band["value_end"] - vmin) / (vmax - vmin) * spec["span_deg"]
    angles = np.linspace(math.radians(start), math.radians(end), 24)
    vertices = []
    for angle in angles:
        for radial in (0.975, 1.015):
            vertices.append((cx + radius * radial * math.cos(angle), cy + radius * radial * math.sin(angle), 0.004))
    faces = [(2 * index, 2 * index + 1, 2 * index + 3, 2 * index + 2) for index in range(len(angles) - 1)]
    mesh = bpy.data.meshes.new(f"{name}_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    link(obj)


def _build_dial(spec: dict, font, ink, temp_mat, humidity_mat, band_mat) -> None:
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
        width = 0.025 if major else 0.012
        radial = np.array([math.cos(angle), math.sin(angle)])
        middle = radial * ((1.0 + inner) / 2.0)
        obj = add_box(
            f"TICK_{channel}_{index}",
            (length * radius, width * radius, 0.008),
            (cx + middle[0] * radius, cy + middle[1] * radius, 0.018),
            rotation=(0.0, 0.0, angle),
            material=ink,
        )
        obj["channel_id"] = channel
        obj["value"] = float(value)
        obj["tick_level"] = "major" if major else "minor"
        if major:
            add_text(
                f"LABEL_{channel}_{index}",
                f"{value:g}",
                radius * 0.145,
                (cx + 0.68 * radius * math.cos(angle), cy + 0.68 * radius * math.sin(angle), 0.020),
                font,
                ink,
            )
    add_text(
        f"UNIT_{channel}", spec["unit"], radius * 0.16,
        (cx, cy - 0.36 * radius, 0.022), font, ink,
    )
    add_text(
        f"TITLE_{channel}", "TEMPERATURE" if channel == "temperature" else "HUMIDITY",
        radius * 0.095, (cx, cy - 0.53 * radius, 0.022), font, ink,
    )
    _build_band(f"BAND_{channel}", spec, band_mat)
    pointer_mat = temp_mat if channel == "temperature" else humidity_mat
    mesh = bpy.data.meshes.new(f"POINTER_{channel}_mesh")
    width = 0.035
    mesh.from_pydata(
        [(-width, -0.15, 0.0), (width, -0.15, 0.0), (width, 0.64, 0.0),
         (0.0, 0.88, 0.0), (-width, 0.64, 0.0)],
        [],
        [(0, 1, 2, 3, 4)],
    )
    mesh.materials.append(pointer_mat)
    pointer = bpy.data.objects.new(f"POINTER_{channel}", mesh)
    link(pointer)
    pointer.location = (cx, cy, 0.022)
    pointer.scale = (radius, radius, radius)
    pointer["channel_id"] = channel
    add_cylinder(f"HUB_{channel}", radius * 0.065, 0.035, (cx, cy, 0.045), material=pointer_mat, segments=32)


def build_template(template_id: str, output_root: Path) -> Path:
    if template_id not in CHANNEL_LAYOUTS:
        raise ValueError(f"unknown thermo-hygrometer template: {template_id}")
    reset_scene()
    spec = template_spec(template_id)
    root = bpy.data.objects.new("MODEL_ROOT", None)
    link(root)
    body_mat = tag_material("body", (0.16, 0.18, 0.20, 1.0), 0.35)
    panel_mat = tag_material("panel", (0.86, 0.84, 0.76, 1.0), 0.72)
    ink = material(f"{template_id}_ink", (0.018, 0.025, 0.030, 1.0), roughness=0.72)
    temp_mat = material(f"{template_id}_temperature_pointer", (0.65, 0.035, 0.025, 1.0), roughness=0.36)
    humidity_mat = material(f"{template_id}_humidity_pointer", (0.025, 0.20, 0.48, 1.0), roughness=0.36)
    band_mat = material(f"{template_id}_comfort_band", (0.16, 0.48, 0.26, 1.0), roughness=0.60)
    glass = material(f"{template_id}_glass", (0.94, 0.98, 1.0, 1.0), roughness=0.18)
    glass.node_tree.nodes.get("Principled BSDF").inputs["Alpha"].default_value = 0.02
    if template_id == "split_square_hygrometer":
        tag(add_box("CASE", (2.44, 2.04, 0.22), (0.0, 0.0, -0.15), material=body_mat), "body")
        tag(add_box("PANEL", (2.26, 1.86, 0.04), (0.0, 0.0, -0.03), material=panel_mat), "panel")
        tag(add_box("GLASS", (2.26, 1.86, 0.008), (0.0, 0.0, 0.095), material=glass), "glass")
    elif template_id == "circular_subdial_hygrometer":
        tag(add_cylinder("CASE", 1.20, 0.22, (0.0, 0.0, -0.15), material=body_mat, segments=96), "body")
        tag(add_cylinder("PANEL", 1.10, 0.04, (0.0, 0.0, -0.03), material=panel_mat, segments=96), "panel")
        tag(add_cylinder("GLASS", 1.10, 0.008, (0.0, 0.0, 0.095), material=glass, segments=96), "glass")
    else:
        tag(add_box("CASE", (1.44, 2.36, 0.22), (0.0, 0.0, -0.15), material=body_mat), "body")
        tag(add_box("PANEL", (1.30, 2.20, 0.04), (0.0, 0.0, -0.03), material=panel_mat), "panel")
        tag(add_box("GLASS", (1.30, 2.20, 0.008), (0.0, 0.0, 0.095), material=glass), "glass")
    font_path = Path(__file__).resolve().parents[2] / "assets" / "font_files" / "arial.ttf"
    font = bpy.data.fonts.load(str(font_path))
    for channel_spec in spec["channels"]:
        _build_dial(channel_spec, font, ink, temp_mat, humidity_mat, band_mat)
    return save_template(root, template_id, 1, output_root / template_id / "template.blend", spec)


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
        return ("height", self.height) if self.template_id == "vertical_dual_hygrometer" else ("width", self.width)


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
    tip = project_point(pointer.matrix_world @ Vector((0.0, 0.88, 0.0)), width, height)
    tail = project_point(pointer.matrix_world @ Vector((0.0, -0.15, 0.0)), width, height)
    local_tip = geometry.apply_homography(np.linalg.inv(homography), [tip])[0]
    local_angle = math.degrees(math.atan2(local_tip[1], local_tip[0])) % 360.0
    fraction = ((channel["start_deg"] - local_angle) % 360.0) / channel["span_deg"]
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
