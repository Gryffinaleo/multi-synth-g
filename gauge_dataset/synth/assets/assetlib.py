"""Load editable Blender assets as reusable, normalized templates.

A purchased file is appended once, parented under a private template root,
normalized so its front face looks along local +Z and its vertical axis along
local +Y, then left hidden. Every rendered image copies that hierarchy, so a
4K-textured body is loaded from disk exactly once.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from gauge_dataset.synth.constants import GEN_PREFIX
from gauge_dataset.synth.scene import link

TEMPLATE_COLLECTION = "ASSET_TEMPLATES"
WHITE_PRINT_IMAGE = "ASSET_white_print"


@dataclass
class AssetTemplate:
    id: str
    kind: str
    blend: Path
    root: bpy.types.Object
    objects: list
    normalization: Matrix
    meta: dict


def load_templates(cfg: dict, groups=("digital", "mercury")) -> dict[str, dict[str, AssetTemplate]]:
    """Append and normalize only the asset groups required by the mode."""
    library = Path(cfg["asset_library"])
    collection = _template_collection()
    templates: dict[str, dict[str, AssetTemplate]] = {kind: {} for kind in groups}
    for kind in groups:
        for asset_id, entry in cfg["assets"][kind].items():
            templates[kind][asset_id] = _load_template(
                library, collection, kind, asset_id, entry
            )
    return templates


def instantiate(template: AssetTemplate, idx: int, slot: bpy.types.Object) -> list:
    """Copy a template hierarchy under one image slot."""
    copies = []

    def copy_object(source, parent):
        duplicate = source.copy()
        duplicate.data = source.data
        duplicate.name = f"{GEN_PREFIX}asset_{idx}_{source.name}"
        link(duplicate)
        duplicate.parent = parent
        duplicate.matrix_parent_inverse = source.matrix_parent_inverse.copy()
        duplicate.hide_render = False
        copies.append(duplicate)
        for child in source.children:
            copy_object(child, duplicate)
        return duplicate

    copy_object(template.root, slot)
    return copies


def purge_asset_data() -> None:
    """Remove generated screen images left without users after a scene."""
    for image in list(bpy.data.images):
        if image.name.startswith(GEN_PREFIX) and image.users == 0:
            bpy.data.images.remove(image)


def _template_collection():
    collection = bpy.data.collections.get(TEMPLATE_COLLECTION)
    if collection is None:
        collection = bpy.data.collections.new(TEMPLATE_COLLECTION)
        bpy.context.scene.collection.children.link(collection)
    collection.hide_render = True
    return collection


def _load_template(library: Path, collection, kind: str, asset_id: str, entry: dict) -> AssetTemplate:
    blend = library / entry["blend"]
    objects = _append_collection(blend, entry["collection"]) if entry.get("collection") else _append_objects(blend, entry["objects"])
    wrapper = bpy.data.objects.new(f"ASSET_TEMPLATE_{asset_id}", None)
    wrapper.empty_display_size = 0.1
    collection.objects.link(wrapper)
    _parent_top_level(objects, wrapper)
    bpy.context.view_layer.update()
    normalization = _normalization_matrix(objects, entry)
    wrapper.matrix_world = normalization
    bpy.context.view_layer.update()
    if kind == "digital":
        meta = _digital_meta(objects, entry)
    elif kind == "digital_indicator":
        meta = _digital_indicator_meta(objects, entry)
    elif kind == "thermo_hygrometer":
        meta = _thermo_hygrometer_meta(objects, normalization)
    else:
        meta = _mercury_meta(objects, entry)
    for obj in objects:
        obj.hide_render = True
    wrapper.hide_render = True
    return AssetTemplate(asset_id, kind, blend, wrapper, objects, normalization, meta)


def _append_collection(blend: Path, name: str) -> list:
    with bpy.data.libraries.load(str(blend), link=False) as (source, target):
        if name not in source.collections:
            raise ValueError(f"{blend.name} is missing collection {name}")
        target.collections = [name]
    collection = target.collections[0]
    objects = list(collection.objects)
    target_collection = _template_collection()
    for obj in objects:
        obj["asset_object_name"] = obj.get("template_object_name", obj.name)
        target_collection.objects.link(obj)
    bpy.data.collections.remove(collection)
    return objects


def _append_objects(blend: Path, names: list) -> list:
    with bpy.data.libraries.load(str(blend), link=False) as (source, target):
        missing = [name for name in names if name not in source.objects]
        if missing:
            raise ValueError(f"{blend.name} is missing objects: {missing}")
        target.objects = list(names)
    objects = [obj for obj in target.objects if obj is not None]
    for requested, obj in zip(names, objects):
        obj["asset_object_name"] = requested
    collection = _template_collection()
    for obj in objects:
        if obj.name not in collection.objects:
            collection.objects.link(obj)
    bpy.context.view_layer.update()
    return objects


def _parent_top_level(objects: list, wrapper) -> None:
    # Blender 5.1 lazily evaluates appended objects; reading matrix_world before
    # this update returns an identity transform and collapses every part to origin.
    bpy.context.view_layer.update()
    object_set = set(objects)
    for obj in objects:
        if obj.parent is not None and obj.parent in object_set:
            continue
        world = obj.matrix_world.copy()
        obj.parent = wrapper
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.matrix_basis = world


def _normalization_matrix(objects: list, entry: dict) -> Matrix:
    points = _world_vertices(objects)
    if not points:
        raise ValueError(f"asset {entry['blend']} has no mesh vertices")
    front = Vector(entry["front_axis"]).normalized()
    up = Vector(entry["up_axis"])
    up = (up - front * up.dot(front)).normalized()
    right = up.cross(front).normalized()
    rotation = Matrix((right, up, front)).transposed()
    local_to_world = rotation
    world_to_local = local_to_world.transposed()
    rotated = [world_to_local @ point for point in points]
    min_x = min(point.x for point in rotated)
    max_x = max(point.x for point in rotated)
    min_y = min(point.y for point in rotated)
    max_y = max(point.y for point in rotated)
    min_z = min(point.z for point in rotated)
    max_z = max(point.z for point in rotated)
    center = Vector(
        ((min_x + max_x) / 2.0, (min_y + max_y) / 2.0, (min_z + max_z) / 2.0)
    )
    axis_size = (max_y - min_y) if entry["target_axis"] == "height" else (max_x - min_x)
    if axis_size <= 1e-9:
        raise ValueError(f"asset {entry['blend']} has a degenerate target axis")
    scale = float(entry["target_size"]) / axis_size
    return (
        Matrix.Diagonal((scale, scale, scale, 1.0))
        @ Matrix.Translation(-center)
        @ world_to_local.to_4x4()
    )


def _digital_meta(objects: list, entry: dict) -> dict:
    glass_name = entry["screen"]["glass_object"]
    glass = _object_by_name(objects, glass_name)
    body_objects = [obj for obj in objects if obj is not glass]
    glass_points = _world_vertices([glass])
    body_points = _world_vertices(body_objects)
    glass_min_x, glass_max_x, glass_min_y, glass_max_y, _glass_min_z, _glass_max_z = _bounds(glass_points)
    inset = float(entry["screen"].get("inset", 0.0012))
    depth_offset = float(entry["screen"].get("depth_offset", 0.0005))
    body_min_x, body_max_x, body_min_y, body_max_y, _body_min_z, body_max_z = _bounds(body_points)
    screen_z = body_max_z + depth_offset
    x0, x1 = glass_min_x + inset, glass_max_x - inset
    y0, y1 = glass_min_y + inset, glass_max_y - inset
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"screen inset is larger than the glass: {entry['blend']}")
    _soften_glass(glass)
    return {
        "screen_quad": ((x0, y0, screen_z), (x1, y0, screen_z), (x1, y1, screen_z), (x0, y1, screen_z)),
        "screen_aspect": (x1 - x0) / (y1 - y0),
        "bounds": (body_min_x, body_max_x, body_min_y, body_max_y),
        "width": body_max_x - body_min_x,
    }


def _phase2_spec(objects: list) -> tuple[dict, int]:
    for obj in objects:
        if obj.get("phase2_spec"):
            return json.loads(obj["phase2_spec"]), int(obj.get("template_version", 1))
    raise ValueError("generated template is missing phase2_spec metadata")


def _digital_indicator_meta(objects: list, entry: dict) -> dict:
    meta = _digital_meta(objects, entry)
    spec, version = _phase2_spec(objects)
    meta.update({"indicator_spec": spec, "template_version": version})
    return meta


def _thermo_hygrometer_meta(objects: list, normalization: Matrix) -> dict:
    spec, version = _phase2_spec(objects)
    channels = []
    for source in spec["channels"]:
        channel = dict(source)
        cx, cy = channel["center"]
        center = normalization @ Vector((float(cx), float(cy), 0.022))
        radius = normalization.to_3x3() @ Vector((float(channel["radius"]), 0.0, 0.0))
        channel["center"] = [center.x, center.y]
        channel["plane_z"] = center.z
        channel["radius"] = radius.length
        channels.append(channel)
    bounds = _bounds(_world_vertices(objects))
    return {
        "channels": channels,
        "bounds": list(bounds[:4]),
        "template_version": version,
    }


def _mercury_meta(objects: list, entry: dict) -> dict:
    plate = _object_by_name(objects, entry["plate_object"])
    tube = _object_by_name(objects, entry["tube_object"])
    plate_points = _world_vertices([plate])
    tube_points = _world_vertices([tube])
    plate_min_x, plate_max_x, plate_min_y, plate_max_y, _plate_min_z, plate_max_z = _bounds(plate_points)
    tube_min_x, tube_max_x, tube_min_y, tube_max_y, tube_min_z, tube_max_z = _bounds(tube_points)
    plate_width = plate_max_x - plate_min_x
    plate_center_x = (plate_min_x + plate_max_x) / 2.0
    tube_center_x = (tube_min_x + tube_max_x) / 2.0
    tube_center_z = (tube_min_z + tube_max_z) / 2.0
    tube_span = tube_max_y - tube_min_y
    span_start, span_end = entry["scale_span_fraction"]
    y_min = tube_min_y + float(span_start) * tube_span
    y_max = tube_min_y + float(span_end) * tube_span
    label_x = plate_center_x + float(entry["label_x_fraction"]) * plate_width
    tick_start = plate_center_x + float(entry["tick_x_fraction"][0]) * plate_width
    tick_end = plate_center_x + float(entry["tick_x_fraction"][1]) * plate_width
    _blank_print(plate)
    return {
        "plate_front_z": plate_max_z,
        "scale": {
            "x_label": label_x,
            "x_tick_start": tick_start,
            "x_tick_end": tick_end,
            "y_min": y_min,
            "y_max": y_max,
            "z_front": plate_max_z,
            "label_size": float(entry.get("label_size", 0.055)),
            "unit_y": y_max + float(entry.get("unit_y_fraction", 1.04) - 1.0) * tube_span + 0.08,
            "column_x": tube_center_x,
            "column_z": tube_center_z,
            "column_bottom": y_min - 0.12 * tube_span,
            "tube_axis": (
                (tube_center_x, tube_min_y, tube_center_z),
                (tube_center_x, tube_max_y, tube_center_z),
            ),
        },
        "bounds": (plate_min_x, plate_max_x, plate_min_y, plate_max_y),
        "height": plate_max_y - plate_min_y,
        "liquid_name": entry["liquid_object"],
    }


def _blank_print(plate) -> None:
    image = _white_image()
    for material in plate.data.materials:
        if material is None or not material.use_nodes:
            continue
        for node in material.node_tree.nodes:
            if node.type == "TEX_IMAGE":
                node.image = image


def _white_image():
    image = bpy.data.images.get(WHITE_PRINT_IMAGE)
    if image is not None:
        return image
    image = bpy.data.images.new(WHITE_PRINT_IMAGE, width=8, height=8, alpha=False)
    image.pixels.foreach_set([1.0] * (8 * 8 * 4))
    return image


def _soften_glass(glass) -> None:
    for material in glass.data.materials:
        if material is None or not material.use_nodes:
            continue
        for node in material.node_tree.nodes:
            if node.type != "BSDF_PRINCIPLED":
                continue
            alpha = node.inputs.get("Alpha")
            roughness = node.inputs.get("Roughness")
            if alpha is not None:
                alpha.default_value = 0.14
            if roughness is not None:
                roughness.default_value = 0.22


def _object_by_name(objects: list, name: str):
    for obj in objects:
        if obj.get("asset_object_name") == name:
            return obj
    for obj in objects:
        if obj.name == name or obj.name.endswith(f"_{name}"):
            return obj
    raise ValueError(f"object not found in asset: {name}")


def _world_vertices(objects: list) -> list[Vector]:
    points = []
    for obj in objects:
        if obj.type != "MESH":
            continue
        matrix = obj.matrix_world
        points.extend(matrix @ vertex.co for vertex in obj.data.vertices)
    return points


def _bounds(points: list[Vector]):
    if not points:
        raise ValueError("cannot measure an empty object")
    return (
        min(point.x for point in points),
        max(point.x for point in points),
        min(point.y for point in points),
        max(point.y for point in points),
        min(point.z for point in points),
        max(point.z for point in points),
    )
