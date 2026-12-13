"""Shared machined details for the editable high-quality instrument templates."""
from __future__ import annotations

import math
import bmesh
import bpy

from gauge_dataset.synth import meshkit
from gauge_dataset.synth.scene import link


def bevel(obj, width=0.025, segments=3, apply_scale=False):
    if apply_scale:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.select_set(False)
    mod = obj.modifiers.new("Manufactured edge radii", "BEVEL")
    mod.width = float(width)
    mod.segments = int(segments)
    mod.limit_method = "ANGLE"
    normal = obj.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
    normal.keep_sharp = True
    return obj


def rounded_box(name, size, location, mat, radius=0.025, role=None):
    obj = meshkit.add_box(name, size, location, material=mat)
    bevel(obj, radius, 4, apply_scale=True)
    if role:
        obj["style_role"] = role
    return obj


def lathe(name, profile, mat, segments=160):
    vertices = []
    for radius, z in profile:
        for index in range(segments):
            angle = 2.0 * math.pi * index / segments
            vertices.append((radius * math.cos(angle), radius * math.sin(angle), z))
    faces = []
    rows = len(profile)
    for row in range(rows):
        next_row = (row + 1) % rows
        for index in range(segments):
            nxt = (index + 1) % segments
            faces.append((row * segments + index, row * segments + nxt, next_row * segments + nxt, next_row * segments + index))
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
    mesh.materials.append(mat)
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    return obj


def torus(name, radius, tube, location, mat, segments=144, sides=16):
    vertices = []
    for index in range(segments):
        a = 2.0 * math.pi * index / segments
        for side in range(sides):
            b = 2.0 * math.pi * side / sides
            r = radius + tube * math.cos(b)
            vertices.append((r * math.cos(a), r * math.sin(a), tube * math.sin(b)))
    faces = []
    for index in range(segments):
        nxt = (index + 1) % segments
        for side in range(sides):
            next_side = (side + 1) % sides
            faces.append((index * sides + side, nxt * sides + side, nxt * sides + next_side, index * sides + next_side))
    mesh = bpy.data.meshes.new(f"{name}_mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    link(obj)
    obj.location = location
    mesh.materials.append(mat)
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    return obj


def antireflective_glass(name, roughness=0.025, glass_fraction=0.12):
    mat = meshkit.principled_material(
        name,
        color=(0.97, 0.99, 1.0, 1.0),
        roughness=roughness,
        transmission=1.0,
        ior=1.46,
    )
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    output = next(node for node in nodes if node.type == "OUTPUT_MATERIAL")
    transparent = nodes.new("ShaderNodeBsdfTransparent")
    transparent.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    mix = nodes.new("ShaderNodeMixShader")
    mix.label = "Anti-reflective optical coating"
    mix.inputs[0].default_value = float(glass_fraction)
    links.new(transparent.outputs[0], mix.inputs[1])
    links.new(bsdf.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], output.inputs["Surface"])
    return mat


def screw(name, location, radius, metal, dark):
    head = meshkit.add_cylinder(name, radius, radius * 0.35, location, material=metal, segments=48)
    bevel(head, radius * 0.12, 3)
    slot = meshkit.add_box(
        f"{name}_SLOT",
        (radius * 1.25, radius * 0.18, radius * 0.06),
        (location[0], location[1], location[2] + radius * 0.20),
        material=dark,
    )
    bevel(slot, radius * 0.04, 2, apply_scale=True)
    return head
