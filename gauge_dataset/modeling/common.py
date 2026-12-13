from __future__ import annotations

import json
from pathlib import Path

import bpy

from gauge_dataset.synth import meshkit
from gauge_dataset.synth.constants import GEN_PREFIX


PALETTES = {
    "ivory": {"body": (0.16, 0.18, 0.20, 1.0), "panel": (0.86, 0.84, 0.76, 1.0), "accent": (0.55, 0.58, 0.60, 1.0)},
    "sage": {"body": (0.12, 0.24, 0.20, 1.0), "panel": (0.76, 0.82, 0.75, 1.0), "accent": (0.30, 0.42, 0.35, 1.0)},
    "charcoal": {"body": (0.035, 0.045, 0.055, 1.0), "panel": (0.66, 0.70, 0.70, 1.0), "accent": (0.20, 0.24, 0.28, 1.0)},
}


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def material(name: str, color, roughness=0.5, metallic=0.0, transmission=0.0, coat=0.0):
    return meshkit.principled_material(
        name,
        color=color,
        roughness=roughness,
        metallic=metallic,
        transmission=transmission,
        coat=coat,
    )


def tag(obj, role: str):
    obj["style_role"] = role
    return obj


def save_template(root, template_id: str, template_version: int, output: Path, spec: dict) -> Path:
    collection = bpy.data.collections.new(f"MODEL_{template_id}")
    bpy.context.scene.collection.children.link(collection)
    for obj in list(bpy.context.scene.objects):
        obj["template_object_name"] = obj.name
        for current in list(obj.users_collection):
            current.objects.unlink(obj)
        collection.objects.link(obj)
    root["template_id"] = template_id
    root["template_version"] = int(template_version)
    root["phase2_spec"] = json.dumps(spec, ensure_ascii=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.scene["template_id"] = template_id
    bpy.context.scene["template_version"] = int(template_version)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    return output


def apply_palette(objects: list, palette_name: str, idx: int) -> None:
    palette = PALETTES.get(palette_name, PALETTES["ivory"])
    for role, color in palette.items():
        mat = material(
            f"{GEN_PREFIX}phase2_{palette_name}_{role}_{idx}",
            color,
            roughness=0.36 if role != "panel" else 0.72,
            metallic=0.55 if role == "accent" else 0.0,
        )
        for obj in objects:
            if obj.get("style_role") != role or obj.data is None:
                continue
            obj.data = obj.data.copy()
            obj.data.materials.clear()
            obj.data.materials.append(mat)


def object_by_source_name(objects: list, source_name: str):
    for obj in objects:
        if obj.get("asset_object_name") == source_name:
            return obj
    raise KeyError(f"generated template object not found: {source_name}")
