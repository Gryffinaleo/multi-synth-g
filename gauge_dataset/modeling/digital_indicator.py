from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bpy

from gauge_dataset.modeling.common import (
    apply_palette,
    material,
    reset_scene,
    save_template,
    tag,
)
from gauge_dataset.schema import DIGITAL_INDICATOR, convert_displacement
from gauge_dataset.synth.gauge_types import DigitalSpec
from gauge_dataset.synth.meshkit import add_box, add_cylinder, add_cylinder_between, add_sphere, add_text
from gauge_dataset.synth.scene import link
from gauge_dataset.synth_assets.instances import create_asset_digital


TEMPLATE_SPECS = {
    "digital_indicator": {"range_mm": 12.7, "resolution_mm": 0.001, "decimals": {"mm": 3, "inch": 5}},
    "digital_indicator_holdout": {"range_mm": 25.4, "resolution_mm": 0.01, "decimals": {"mm": 2, "inch": 4}},
}


@dataclass
class DigitalIndicatorSpec(DigitalSpec):
    value_mm: float | None = None
    resolution_mm: float = 0.001


def sample_indicator_spec(template_id: str, rng, review: dict | None = None) -> DigitalIndicatorSpec:
    if template_id not in TEMPLATE_SPECS:
        raise ValueError(f"unknown digital indicator template: {template_id}")
    review = review or {}
    status = review.get("status", "normal")
    unit = review.get("unit")
    if review.get("value_mm") is not None or status != "normal":
        return make_indicator_spec(
            template_id,
            float(review.get("value_mm", 0.0)),
            unit or "mm",
            status,
        )
    meta = TEMPLATE_SPECS[template_id]
    resolution_mm = float(meta["resolution_mm"])
    max_steps = int(round(float(meta["range_mm"]) / resolution_mm))
    index = 0 if rng.random() < 0.08 else rng.randint(-max_steps, max_steps)
    value_mm = round(index * resolution_mm, 12)
    return make_indicator_spec(template_id, value_mm, unit or rng.choice(("mm", "inch")))


def make_indicator_spec(template_id: str, value_mm: float, unit: str, status: str = "normal") -> DigitalIndicatorSpec:
    if template_id not in TEMPLATE_SPECS:
        raise ValueError(f"unknown digital indicator template: {template_id}")
    if unit not in {"mm", "inch"}:
        raise ValueError("digital indicator unit must be mm or inch")
    meta = TEMPLATE_SPECS[template_id]
    decimals = int(meta["decimals"][unit])
    resolution_mm = float(meta["resolution_mm"])
    digits = 10
    if status == "overload":
        return DigitalIndicatorSpec("OL", None, unit, 0, digits, "lcd", True, None, resolution_mm)
    if status == "blank":
        return DigitalIndicatorSpec(" " * digits, None, unit, decimals, digits, "lcd", False, None, resolution_mm)
    if status != "normal":
        raise ValueError("status must be normal, overload or blank")
    if abs(float(value_mm)) > float(meta["range_mm"]):
        raise ValueError(f"relative displacement {value_mm} exceeds template range +/-{meta['range_mm']} mm")
    converted = convert_displacement(float(value_mm), "mm", unit)
    text = f"{converted:.{decimals}f}"
    if len(text) > digits:
        raise ValueError(f"display text {text!r} exceeds {digits} cells")
    return DigitalIndicatorSpec(
        text,
        float(text),
        unit,
        decimals,
        digits,
        "lcd",
        False,
        float(value_mm),
        resolution_mm,
    )


def _bevel(obj, width: float = 0.025, segments: int = 3):
    modifier = obj.modifiers.new("Manufactured edge radii", "BEVEL")
    modifier.width = width
    modifier.segments = segments
    modifier.limit_method = "ANGLE"
    normal = obj.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
    normal.keep_sharp = True
    return obj


def _button(name: str, label: str, x: float, y: float, z: float, width: float, font, button_mat, ink):
    tag(_bevel(add_box(name, (width, 0.12, 0.045), (x, y, z), material=button_mat), 0.012), "accent")
    add_text(f"{name}_LABEL", label, 0.036, (x, y, z + 0.024), font, ink)


def _probe(stem_top: float, metal, probe_mat, rubber) -> None:
    add_cylinder_between("STEM", (0.0, stem_top, -0.09), (0.0, -0.91, -0.09), 0.068, material=metal, segments=48)
    add_cylinder_between("STEM_PROTECTIVE_SLEEVE", (0.0, stem_top + 0.04, -0.09), (0.0, stem_top - 0.20, -0.09), 0.095, material=rubber, segments=48)
    add_cylinder_between("PROBE_LOCK_COLLAR", (0.0, -0.83, -0.09), (0.0, -0.96, -0.09), 0.082, material=probe_mat, segments=48)
    add_cylinder_between("PROBE", (0.0, -0.95, -0.09), (0.0, -1.30, -0.09), 0.032, material=probe_mat, segments=32)
    add_sphere("CONTACT", 0.052, (0.0, -1.33, -0.09), material=probe_mat, rings=16, segments=32)


def _screen_frame(width: float, height: float, center_y: float, z: float, frame_mat, glass_mat):
    rail = 0.055
    _bevel(add_box("SCREEN_BEZEL_TOP", (width + 2 * rail, rail, 0.07), (0.0, center_y + height / 2 + rail / 2, z), material=frame_mat), 0.015)
    _bevel(add_box("SCREEN_BEZEL_BOTTOM", (width + 2 * rail, rail, 0.07), (0.0, center_y - height / 2 - rail / 2, z), material=frame_mat), 0.015)
    for side, x in (("LEFT", -width / 2 - rail / 2), ("RIGHT", width / 2 + rail / 2)):
        _bevel(add_box(f"SCREEN_BEZEL_{side}", (rail, height, 0.07), (x, center_y, z), material=frame_mat), 0.015)
    tag(_bevel(add_box("SCREEN_GLASS", (width, height, 0.025), (0.0, center_y, z + 0.005), material=glass_mat), 0.012), "glass")


def _screw(name: str, x: float, y: float, z: float, steel, slot_mat):
    add_cylinder(name, 0.036, 0.018, (x, y, z), material=steel, segments=32)
    add_box(f"{name}_SLOT", (0.042, 0.008, 0.004), (x, y, z + 0.011), material=slot_mat)


def build_template(template_id: str, output_root: Path) -> Path:
    if template_id not in TEMPLATE_SPECS:
        raise ValueError(f"unknown digital indicator template: {template_id}")
    reset_scene()
    root = bpy.data.objects.new("MODEL_ROOT", None)
    link(root)
    body_mat = material(f"{template_id}_body", (0.12, 0.14, 0.16, 1.0), roughness=0.30, metallic=0.72)
    panel_mat = material(f"{template_id}_panel", (0.72, 0.75, 0.74, 1.0), roughness=0.38, metallic=0.28)
    accent_mat = material(f"{template_id}_accent", (0.035, 0.042, 0.048, 1.0), roughness=0.56)
    probe_mat = material(f"{template_id}_probe", (0.55, 0.58, 0.60, 1.0), roughness=0.20, metallic=0.94)
    rubber = material(f"{template_id}_rubber", (0.018, 0.022, 0.026, 1.0), roughness=0.78)
    glass_mat = material(f"{template_id}_glass", (0.80, 0.88, 0.90, 1.0), roughness=0.12)
    glass_mat.node_tree.nodes.get("Principled BSDF").inputs["Alpha"].default_value = 0.05
    ink = material(f"{template_id}_ink", (0.055, 0.065, 0.075, 1.0), roughness=0.72)
    font_path = Path(__file__).resolve().parents[2] / "assets" / "font_files" / "arial.ttf"
    font = bpy.data.fonts.load(str(font_path))
    if template_id == "digital_indicator":
        tag(_bevel(add_cylinder("CASE", 0.70, 0.30, (0.0, 0.30, -0.17), material=body_mat, segments=96), 0.035), "body")
        tag(_bevel(add_cylinder("REAR_PROTECTIVE_RIM", 0.715, 0.08, (0.0, 0.30, -0.27), material=rubber, segments=96), 0.025), "body")
        tag(_bevel(add_cylinder("FRONT_PANEL", 0.635, 0.065, (0.0, 0.30, 0.025), material=panel_mat, segments=96), 0.022), "panel")
        _screen_frame(1.02, 0.44, 0.45, 0.105, accent_mat, glass_mat)
        for name, label, x in (("BUTTON_ZERO", "ZERO", -0.32), ("BUTTON_ORIGIN", "ORIGIN", 0.0), ("BUTTON_UNIT", "mm/in", 0.32)):
            _button(name, label, x, 0.025, 0.075, 0.23, font, accent_mat, panel_mat)
        add_text("FACE_LABEL", "DIGITAL INDICATOR", 0.052, (0.0, 0.79, 0.064), font, ink)
        for index, (x, y) in enumerate(((-0.48, 0.70), (0.48, 0.70), (-0.48, -0.02), (0.48, -0.02))):
            _screw(f"FACE_SCREW_{index}", x, y, 0.072, probe_mat, accent_mat)
        _probe(-0.34, body_mat, probe_mat, rubber)
    else:
        tag(_bevel(add_box("CASE", (1.48, 1.36, 0.28), (0.0, 0.25, -0.10), material=body_mat), 0.075, 5), "body")
        for side, x in (("LEFT", -0.73), ("RIGHT", 0.73)):
            _bevel(add_box(f"PROTECTIVE_EDGE_{side}", (0.10, 1.18, 0.30), (x, 0.25, -0.08), material=rubber), 0.035)
        tag(_bevel(add_box("FRONT_PANEL", (1.31, 1.18, 0.055), (0.0, 0.25, 0.055), material=panel_mat), 0.040, 4), "panel")
        _screen_frame(1.12, 0.52, 0.44, 0.115, accent_mat, glass_mat)
        _button("BUTTON_ZERO", "ZERO", -0.42, -0.12, 0.095, 0.29, font, accent_mat, panel_mat)
        _button("BUTTON_ORIGIN", "ORIGIN", 0.0, -0.12, 0.095, 0.29, font, accent_mat, panel_mat)
        _button("BUTTON_UNIT", "mm/in", 0.42, -0.12, 0.095, 0.29, font, accent_mat, panel_mat)
        add_text("FACE_LABEL", "DISPLACEMENT", 0.058, (0.0, 0.80, 0.087), font, ink)
        for index, (x, y) in enumerate(((-0.56, 0.76), (0.56, 0.76), (-0.56, -0.25), (0.56, -0.25))):
            _screw(f"FACE_SCREW_{index}", x, y, 0.096, probe_mat, accent_mat)
        _probe(-0.44, body_mat, probe_mat, rubber)
    spec = dict(TEMPLATE_SPECS[template_id])
    spec["holdout"] = template_id.endswith("_holdout")
    return save_template(root, template_id, 2, output_root / template_id / "template.blend", spec)


def create_indicator(template, idx: int, xy, roll: float, spec: DigitalIndicatorSpec,
                     screen_px, unit_font=None, palette: str = "ivory"):
    instance = create_asset_digital(
        template,
        idx,
        xy,
        roll,
        spec,
        None,
        screen_px,
        unit_font=unit_font,
    )
    instance.instrument_class = DIGITAL_INDICATOR
    instance.template_id = template.id
    instance.template_version = int(template.meta["template_version"])
    instance.height = instance._bounds[3] - instance._bounds[2]
    apply_palette(instance.objs, palette, idx)
    return instance


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--template", required=True, choices=sorted(TEMPLATE_SPECS))
    parser.add_argument("--out", type=Path, default=Path("assets/generated"))
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    print(build_template(args.template, args.out))


if __name__ == "__main__":
    main()
