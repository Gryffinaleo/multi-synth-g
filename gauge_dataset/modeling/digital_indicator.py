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
from gauge_dataset.synth.assets.instances import create_asset_digital


TEMPLATE_SPECS = {
    "digital_indicator": {"range_mm": 12.7, "resolution_mm": 0.001, "decimals": {"mm": 3, "inch": 5}},
    "digital_holdout": {"range_mm": 25.4, "resolution_mm": 0.01, "decimals": {"mm": 2, "inch": 4}},
}


@dataclass
class DigitalIndicatorSpec(DigitalSpec):
    value_mm: float | None = None
    resolution_mm: float = 0.001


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


def _button(name: str, label: str, x: float, y: float, z: float, width: float, font, button_mat, ink):
    from gauge_dataset.modeling.detail import rounded_box
    tag(rounded_box(name, (width, 0.13, 0.045), (x, y, z), button_mat, radius=0.022), "accent")
    add_text(f"{name}_LABEL", label, 0.043, (x, y, z + 0.025), font, ink)


def _probe(stem_top: float, metal, probe_mat) -> None:
    from gauge_dataset.modeling.detail import bevel
    stem = add_cylinder_between("STEM", (0.0, stem_top, -0.09), (0.0, -0.93, -0.09), 0.073, material=metal, segments=64)
    bevel(stem, 0.009, 3)
    sleeve = add_cylinder_between("STEM_SLEEVE", (0.0, -0.72, -0.09), (0.0, -1.00, -0.09), 0.087, material=probe_mat, segments=64)
    bevel(sleeve, 0.010, 3)
    probe = add_cylinder_between("PROBE", (0.0, -0.98, -0.09), (0.0, -1.31, -0.09), 0.032, material=probe_mat, segments=48)
    bevel(probe, 0.006, 3)
    add_sphere("CONTACT", 0.052, (0.0, -1.33, -0.09), material=probe_mat, rings=24, segments=48)


def build_template(template_id: str, output_root: Path) -> Path:
    from gauge_dataset.modeling.detail import antireflective_glass, bevel, lathe, rounded_box, screw, torus
    if template_id not in TEMPLATE_SPECS:
        raise ValueError(f"unknown digital indicator template: {template_id}")
    reset_scene()
    root = bpy.data.objects.new("MODEL_ROOT", None)
    link(root)
    body_mat = material(f"{template_id}_body", (0.075, 0.090, 0.105, 1.0), roughness=0.29, metallic=0.82, coat=0.10)
    panel_mat = material(f"{template_id}_panel", (0.028, 0.035, 0.042, 1.0), roughness=0.38, metallic=0.38)
    accent_mat = material(f"{template_id}_accent", (0.055, 0.065, 0.075, 1.0), roughness=0.42, coat=0.12)
    probe_mat = material(f"{template_id}_probe", (0.58, 0.62, 0.65, 1.0), roughness=0.20, metallic=0.96)
    trim_mat = material(f"{template_id}_trim", (0.32, 0.36, 0.38, 1.0), roughness=0.22, metallic=0.92)
    glass_mat = antireflective_glass(f"{template_id}_glass", glass_fraction=0.10)
    ink = material(f"{template_id}_ink", (0.78, 0.82, 0.84, 1.0), roughness=0.60)
    font_path = Path(__file__).resolve().parents[2] / "assets" / "font_files" / "arial.ttf"
    font = bpy.data.fonts.load(str(font_path))
    if template_id == "digital_indicator":
        case = add_cylinder("CASE", 0.72, 0.34, (0.0, 0.30, -0.17), material=body_mat, segments=192)
        tag(case, "body")
        bevel(case, 0.045, 4)
        panel = add_cylinder("FRONT_PANEL", 0.655, 0.070, (0.0, 0.30, 0.035), material=panel_mat, segments=192)
        bevel(panel, 0.018, 3)
        rim = lathe("BEZEL", [(0.64, 0.02), (0.65, 0.09), (0.69, 0.12), (0.73, 0.07), (0.74, -0.08), (0.69, -0.16)], trim_mat, 192)
        rim.location.y = 0.30
        torus("PANEL_SEAM", 0.648, 0.008, (0.0, 0.30, 0.076), accent_mat)
        rounded_box("SCREEN_BEZEL", (1.18, 0.56, 0.050), (0.0, 0.43, 0.095), accent_mat, radius=0.055)
        tag(rounded_box("SCREEN_GLASS", (1.08, 0.46, 0.018), (0.0, 0.43, 0.135), glass_mat, radius=0.025), "glass")
        for name, label, x in (("BUTTON_ZERO", "ZERO", -0.34), ("BUTTON_ORIGIN", "ORIGIN", 0.0), ("BUTTON_UNIT", "mm/in", 0.34)):
            _button(name, label, x, 0.025, 0.086, 0.25, font, accent_mat, ink)
        add_text("FACE_LABEL", "DIGITAL INDICATOR", 0.061, (0.0, 0.855, 0.075), font, ink)
        add_text("FACE_SPEC", "0–12.7 mm  /  0.001 mm", 0.035, (0.0, 0.748, 0.075), font, ink)
        _probe(-0.30, body_mat, probe_mat)
    else:
        tag(rounded_box("CASE", (1.50, 1.40, 0.30), (0.0, 0.25, -0.12), body_mat, radius=0.085), "body")
        rounded_box("FRONT_PANEL", (1.38, 1.28, 0.060), (0.0, 0.25, 0.045), panel_mat, radius=0.060)
        rounded_box("SCREEN_BEZEL", (1.24, 0.64, 0.050), (0.0, 0.45, 0.095), accent_mat, radius=0.045)
        tag(rounded_box("SCREEN_GLASS", (1.14, 0.52, 0.018), (0.0, 0.45, 0.135), glass_mat, radius=0.025), "glass")
        _button("BUTTON_ZERO", "ZERO", -0.43, -0.12, 0.086, 0.30, font, accent_mat, ink)
        _button("BUTTON_ORIGIN", "ORIGIN", 0.0, -0.12, 0.086, 0.30, font, accent_mat, ink)
        _button("BUTTON_UNIT", "mm/in", 0.43, -0.12, 0.086, 0.30, font, accent_mat, ink)
        add_text("FACE_LABEL", "DISPLACEMENT", 0.068, (0.0, 0.835, 0.080), font, ink)
        add_text("FACE_SPEC", "0–25.4 mm  /  0.01 mm", 0.037, (0.0, 0.725, 0.080), font, ink)
        for index, (x, y) in enumerate(((-0.61, 0.82), (0.61, 0.82), (-0.61, -0.31), (0.61, -0.31))):
            screw(f"FACE_SCREW_{index}", (x, y, 0.083), 0.030, trim_mat, panel_mat)
        _probe(-0.40, body_mat, probe_mat)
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
