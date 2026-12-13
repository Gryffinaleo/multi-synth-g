from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bmesh
import bpy

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gauge_dataset.modeling.common import material, reset_scene, save_template
from gauge_dataset.modeling.detail import antireflective_glass, bevel, lathe, torus
from gauge_dataset.synth.meshkit import add_cylinder, add_cylinder_between
from gauge_dataset.synth.scene import link

SOURCE_OBJECTS = [
    "waike",
    "biaopan",
    "boli_waike",
    "Cylinder.001",
    "pointer1",
    "pointer2",
    "pointer3",
    "trim_bezel",
    "trim_seam",
    "connector_stem",
    "connector_hex",
    "connector_thread_0",
    "connector_thread_1",
    "connector_thread_2",
    "connector_thread_3",
    "pointer_hub",
    "pointer_hub_cap",
]


def _neutral_dial_material():
    mat = material("biaopan_neutral", (0.93, 0.925, 0.90, 1.0), roughness=0.82)
    nodes = mat.node_tree.nodes
    bsdf = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    image = bpy.data.images.new("DIAL_NEUTRAL_INTERNAL", width=8, height=8, alpha=True)
    image.colorspace_settings.name = "sRGB"
    image.pixels = [0.93, 0.925, 0.90, 1.0] * 64
    image.update()
    texture = nodes.new("ShaderNodeTexImage")
    texture.name = "biaopan_image"
    texture.label = "Neutral in-memory dial; runtime markings are editable objects"
    texture.image = image
    mat.node_tree.links.new(texture.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def _pointer(name: str, outline, mat, depth: float):
    count = len(outline)
    vertices = [(x, y, -depth / 2) for x, y in outline]
    vertices += [(x, y, depth / 2) for x, y in outline]
    faces = [tuple(reversed(range(count))), tuple(range(count, count * 2))]
    faces.extend((index, (index + 1) % count, (index + 1) % count + count, index + count) for index in range(count))
    mesh = bpy.data.meshes.new(f"{name}_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    link(obj)
    obj.location.z = 0.019
    mesh.materials.append(mat)
    bevel(obj, 0.003, 3)
    obj["rest_direction"] = "+X"
    obj["dial_plane_z"] = 0.0
    return obj


def _camera_and_lights() -> None:
    camera_data = bpy.data.cameras.new("Camera")
    camera = bpy.data.objects.new("Camera", camera_data)
    link(camera)
    camera.location = (0.0, 0.0, 4.0)
    camera_data.angle = math.radians(45.0)
    bpy.context.scene.camera = camera
    for name, location, energy, size in (
        ("environ_light", (-3.0, -4.0, 5.0), 260.0, 4.0),
        ("Point", (3.0, 1.5, 3.5), 90.0, 3.0),
    ):
        data = bpy.data.lights.new(name, "AREA")
        data.energy = energy
        data.shape = "DISK"
        data.size = size
        obj = bpy.data.objects.new(name, data)
        link(obj)
        obj.location = location
        obj.rotation_euler = (-obj.location).to_track_quat("-Z", "Y").to_euler()


def build_template(output: Path) -> Path:
    reset_scene()
    case_mat = material("gauge_case_powder_coat", (0.055, 0.065, 0.075, 1.0), roughness=0.38, metallic=0.72, coat=0.12)
    trim_mat = material("gauge_machined_stainless", (0.42, 0.46, 0.49, 1.0), roughness=0.23, metallic=0.96)
    connector_mat = material("gauge_connector_stainless", (0.50, 0.53, 0.55, 1.0), roughness=0.27, metallic=0.95)
    pointer_mat = material("gauge_pointer_enamel", (0.018, 0.022, 0.028, 1.0), roughness=0.42, metallic=0.12)
    hub_mat = material("gauge_hub_anodized", (0.035, 0.040, 0.048, 1.0), roughness=0.30, metallic=0.78)
    glass_mat = antireflective_glass("gauge_optical_glass", roughness=0.025, glass_fraction=0.08)

    case = add_cylinder("waike", 1.075, 0.32, (0.0, 0.0, -0.14), material=case_mat, segments=192)
    cutter = add_cylinder("Cylinder.001", 0.976, 0.32, (0.0, 0.0, 0.02), segments=192)
    cutter.display_type = "WIRE"
    cutter.hide_render = True
    boolean = case.modifiers.new("Editable dial cavity", "BOOLEAN")
    boolean.operation = "DIFFERENCE"
    boolean.solver = "EXACT"
    boolean.object = cutter
    bevel(case, 0.022, 4)
    case["dial_plane_z"] = 0.0

    lathe(
        "trim_bezel",
        [(0.975, 0.025), (0.970, 0.066), (0.990, 0.092), (1.055, 0.092), (1.083, 0.064), (1.083, 0.015), (1.050, -0.012)],
        trim_mat,
        192,
    )
    torus("trim_seam", 1.067, 0.007, (0.0, 0.0, -0.040), connector_mat, 192, 12)

    add_cylinder("biaopan", 0.986, 0.060, (0.0, 0.0, -0.030), material=_neutral_dial_material(), segments=192)
    glass = add_cylinder("boli_waike", 0.974, 0.005, (0.0, 0.0, 0.071), material=glass_mat, segments=192)
    bevel(glass, 0.002, 2)

    _pointer(
        "pointer1",
        [(-0.22, -0.020), (0.10, -0.030), (0.68, -0.072), (0.80, 0.0), (0.68, 0.072), (0.10, 0.030), (-0.22, 0.020)],
        pointer_mat,
        0.010,
    )
    _pointer(
        "pointer2",
        [(-0.20, -0.012), (0.06, -0.020), (0.83, -0.020), (0.88, 0.0), (0.83, 0.020), (0.06, 0.020), (-0.20, 0.012)],
        pointer_mat,
        0.008,
    )
    _pointer(
        "pointer3",
        [(-0.16, -0.016), (0.10, -0.026), (0.70, -0.032), (0.76, 0.0), (0.70, 0.032), (0.10, 0.026), (-0.16, 0.016)],
        pointer_mat,
        0.009,
    )
    add_cylinder("pointer_hub", 0.074, 0.032, (0.0, 0.0, 0.026), material=hub_mat, segments=80)
    add_cylinder("pointer_hub_cap", 0.039, 0.012, (0.0, 0.0, 0.048), material=trim_mat, segments=80)

    add_cylinder_between("connector_stem", (0.0, -0.96, -0.16), (0.0, -1.34, -0.16), 0.075, material=connector_mat, segments=64)
    add_cylinder_between("connector_hex", (0.0, -1.075, -0.16), (0.0, -1.205, -0.16), 0.125, material=connector_mat, segments=6)
    for index in range(4):
        ring = torus(
            f"connector_thread_{index}",
            0.076,
            0.009,
            (0.0, -1.235 - index * 0.030, -0.16),
            connector_mat,
            64,
            10,
        )
        ring.rotation_euler.x = math.pi / 2

    _camera_and_lights()
    root = bpy.data.objects.new("MODEL_ROOT", None)
    link(root)
    root.empty_display_size = 0.15
    world = bpy.data.worlds.new("Gauge neutral studio")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.12, 0.12, 0.12, 1.0)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.5
    bpy.context.scene.world = world
    bpy.context.scene["dial_plane_z"] = 0.0
    bpy.context.scene["source_objects"] = ",".join(SOURCE_OBJECTS)
    bpy.context.view_layer.update()
    spec = {
        "dial_radius": 1.0,
        "dial_plane_z": 0.0,
        "pointer_rest_direction": "+X",
        "source_objects": SOURCE_OBJECTS,
        "external_textures": False,
        "external_fonts": False,
    }
    return save_template(root, "gauge", 2, output, spec)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "assets" / "generated" / "gauge" / "template.blend")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None)
    output = args.out.resolve()
    print(build_template(output))


if __name__ == "__main__":
    main()
