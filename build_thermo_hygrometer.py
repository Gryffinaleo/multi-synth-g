import bpy
import bmesh
import math
from mathutils import Vector
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
for data in list(bpy.data.collections):
    if data.name != "Collection" and data.users == 0:
        bpy.data.collections.remove(data)
base_collection = bpy.data.collections.get("Collection")
if base_collection:
    bpy.data.collections.remove(base_collection)

scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 0.02

collections = {}
for name in ["01_CASE", "02_DIAL", "03_POINTERS", "04_GLASS", "05_STUDIO"]:
    col = bpy.data.collections.new(name)
    scene.collection.children.link(col)
    collections[name] = col


def move_to(obj, collection):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    collections[collection].objects.link(obj)
    return obj


def material(name, color, metallic=0.0, roughness=0.4):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Metallic"].default_value = metallic
    p.inputs["Roughness"].default_value = roughness
    return m, p


brass, p = material("Brass | fine directional brushing", (0.56, 0.335, 0.115), 1.0, 0.27)
if "Anisotropic IOR Level" in p.inputs:
    p.inputs["Anisotropic IOR Level"].default_value = 0.38
if "Coat Weight" in p.inputs:
    p.inputs["Coat Weight"].default_value = 0.12
nodes = brass.node_tree.nodes
links = brass.node_tree.links
tex = nodes.new("ShaderNodeTexNoise")
tex.inputs["Scale"].default_value = 185
tex.inputs["Detail"].default_value = 2
tex.inputs["Roughness"].default_value = 0.7
coord = nodes.new("ShaderNodeTexCoord")
mapping = nodes.new("ShaderNodeVectorMath")
mapping.operation = "MULTIPLY"
mapping.inputs[1].default_value = (1.0, 1.0, 16.0)
links.new(coord.outputs["Generated"], mapping.inputs[0])
links.new(mapping.outputs[0], tex.inputs["Vector"])
bump = nodes.new("ShaderNodeBump")
bump.inputs["Strength"].default_value = 0.14
bump.inputs["Distance"].default_value = 0.008
links.new(tex.outputs["Fac"], bump.inputs["Height"])
links.new(bump.outputs["Normal"], p.inputs["Normal"])
ramp = nodes.new("ShaderNodeMapRange")
ramp.inputs["From Min"].default_value = 0
ramp.inputs["From Max"].default_value = 1
ramp.inputs["To Min"].default_value = 0.22
ramp.inputs["To Max"].default_value = 0.32
links.new(tex.outputs["Fac"], ramp.inputs["Value"])
links.new(ramp.outputs["Result"], p.inputs["Roughness"])

polished, p = material("Brass | polished rolled edges", (0.67, 0.42, 0.16), 1.0, 0.16)
if "Coat Weight" in p.inputs:
    p.inputs["Coat Weight"].default_value = 0.2
rear_mat, _ = material("Brass | satin rear shell", (0.31, 0.205, 0.082), 1.0, 0.36)
black_metal, _ = material("Needle | blackened steel", (0.012, 0.016, 0.018), 0.75, 0.24)
red_enamel, p = material("Needle | oxblood enamel", (0.34, 0.018, 0.012), 0.38, 0.22)
if "Coat Weight" in p.inputs:
    p.inputs["Coat Weight"].default_value = 0.35
hub_dark, _ = material("Hub | blued steel", (0.035, 0.055, 0.065), 0.85, 0.22)
gasket, _ = material("Gasket | aged charcoal rubber", (0.015, 0.018, 0.015), 0.0, 0.72)
slot_mat, _ = material("Screw slot shadow", (0.004, 0.005, 0.004), 0.1, 0.5)

glass, p = material("Lens | clear domed mineral glass", (0.97, 0.995, 1.0), 0.0, 0.035)
p.inputs["Transmission Weight"].default_value = 1.0
p.inputs["IOR"].default_value = 1.46

face_mat, p = material("Dial | coated printed card", (0.9, 0.88, 0.8), 0.0, 0.68)
image = bpy.data.images.load(str(ROOT / "assets" / "dial_face.png"))
image.colorspace_settings.name = "sRGB"
image.pack()
tex = face_mat.node_tree.nodes.new("ShaderNodeTexImage")
tex.image = image
face_mat.node_tree.links.new(tex.outputs["Color"], p.inputs["Base Color"])

wall_mat, p = material("Studio | warm mineral plaster", (0.26, 0.285, 0.28), 0.0, 0.87)
n = wall_mat.node_tree.nodes.new("ShaderNodeTexNoise")
n.inputs["Scale"].default_value = 34
n.inputs["Detail"].default_value = 3
b = wall_mat.node_tree.nodes.new("ShaderNodeBump")
b.inputs["Strength"].default_value = 0.18
b.inputs["Distance"].default_value = 0.025
wall_mat.node_tree.links.new(n.outputs["Fac"], b.inputs["Height"])
wall_mat.node_tree.links.new(b.outputs["Normal"], p.inputs["Normal"])


def finish(obj, name, mat, collection, smooth=True):
    obj.name = name
    if mat:
        obj.data.materials.append(mat)
    move_to(obj, collection)
    if smooth and obj.type == "MESH":
        for poly in obj.data.polygons:
            poly.use_smooth = True
    return obj


def bevel(obj, width=0.03, segments=3):
    mod = obj.modifiers.new("Machined edge radii", "BEVEL")
    mod.width = width
    mod.segments = segments
    mod.limit_method = "ANGLE"
    mod = obj.modifiers.new("Weighted surface normals", "WEIGHTED_NORMAL")
    mod.keep_sharp = True


def cylinder(name, radius, depth, z, mat, collection, edge=0.02, vertices=192):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=(0, 0, z))
    obj = finish(bpy.context.object, name, mat, collection)
    if edge:
        bevel(obj, edge, 4)
    return obj


def lathe(name, profile, mat, collection, segments=256, closed=True):
    verts = []
    for r, z in profile:
        for i in range(segments):
            a = 2 * math.pi * i / segments
            verts.append((r * math.cos(a), r * math.sin(a), z))
    faces = []
    rows = len(profile)
    links = rows if closed else rows - 1
    for j in range(links):
        nj = (j + 1) % rows
        for i in range(segments):
            ni = (i + 1) % segments
            faces.append((j * segments + i, j * segments + ni, nj * segments + ni, nj * segments + i))
    mesh = bpy.data.meshes.new(name + " mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collections[collection].objects.link(obj)
    obj.data.materials.append(mat)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    for poly in mesh.polygons:
        poly.use_smooth = True
    return obj


def torus(name, radius, tube, loc, mat, collection):
    bpy.ops.mesh.primitive_torus_add(major_segments=192, minor_segments=24, location=loc, major_radius=radius, minor_radius=tube)
    return finish(bpy.context.object, name, mat, collection)


# Deep drawn shell, separate back cover, rolled bezel and concentric machining lines.
cylinder("Case | deep drawn brass shell", 2.94, 0.65, -0.035, rear_mat, "01_CASE", 0.095)
cylinder("Case | removable rear cover", 2.79, 0.065, -0.385, rear_mat, "01_CASE", 0.035)
torus("Case | rear cover seam", 2.79, 0.022, (0, 0, -0.365), black_metal, "01_CASE")

bezel_profile = [
    (2.53, 0.31), (2.53, 0.555), (2.56, 0.625), (2.61, 0.668),
    (2.70, 0.675), (2.78, 0.635), (2.94, 0.49), (3.02, 0.335),
    (3.03, 0.18), (2.98, 0.10), (2.90, 0.10), (2.88, 0.27), (2.64, 0.31),
]
lathe("Bezel | spun and rolled brass profile", bezel_profile, brass, "01_CASE")
torus("Bezel | polished inner lip", 2.588, 0.025, (0, 0, 0.655), polished, "01_CASE")
torus("Bezel | outer highlight", 2.995, 0.026, (0, 0, 0.305), polished, "01_CASE")
torus("Bezel | fine concentric groove A", 2.86, 0.010, (0, 0, 0.548), rear_mat, "01_CASE")
torus("Bezel | fine concentric groove B", 2.91, 0.009, (0, 0, 0.515), polished, "01_CASE")

# Fine axial knurling on the visible side wall.
for i in range(144):
    a = 2 * math.pi * i / 144
    bpy.ops.mesh.primitive_cube_add(size=1, location=(3.005 * math.cos(a), 3.005 * math.sin(a), 0.075))
    obj = finish(bpy.context.object, f"Case knurl {i+1:03d}", brass, "01_CASE", False)
    obj.dimensions = (0.022, 0.042, 0.18)
    obj.rotation_euler[2] = a
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bevel(obj, 0.008, 2)

# Hanging eye and its reinforced attachment.
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 2.96, -0.14))
loop_base = finish(bpy.context.object, "Hanger | reinforced tab", rear_mat, "01_CASE")
loop_base.dimensions = (0.34, 0.48, 0.18)
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
bevel(loop_base, 0.09, 5)
torus("Hanger | brass eye", 0.235, 0.045, (0, 3.25, -0.12), polished, "01_CASE")

# Dial card and its planar UVs.
cylinder("Dial | rigid card carrier", 2.525, 0.045, 0.335, face_mat, "02_DIAL", 0.012)
verts = [(0, 0, 0.360)]
for i in range(256):
    a = 2 * math.pi * i / 256
    verts.append((2.515 * math.cos(a), 2.515 * math.sin(a), 0.360))
faces = [(0, i + 1, ((i + 1) % 256) + 1) for i in range(256)]
mesh = bpy.data.meshes.new("Printed dial UV mesh")
mesh.from_pydata(verts, [], faces)
mesh.update()
obj = bpy.data.objects.new("Dial | high resolution printed face", mesh)
collections["02_DIAL"].objects.link(obj)
obj.data.materials.append(face_mat)
uv = mesh.uv_layers.new(name="Dial planar UV")
for poly in mesh.polygons:
    for li in poly.loop_indices:
        co = mesh.vertices[mesh.loops[li].vertex_index].co
        uv.data[li].uv = (co.x / 5.03 + 0.5, co.y / 5.03 + 0.5)

lathe("Lens seat | charcoal gasket", [
    (2.47, 0.51), (2.49, 0.595), (2.54, 0.610),
    (2.57, 0.555), (2.55, 0.495), (2.50, 0.490),
], gasket, "02_DIAL")


def pointer(name, length, width, tail, angle_deg, z, mat):
    outline = [
        (0, length), (width * 0.35, length * 0.86),
        (width * 0.55, 0.28), (width * 0.90, -0.08),
        (width * 0.52, -tail * 0.82), (0, -tail),
        (-width * 0.52, -tail * 0.82), (-width * 0.90, -0.08),
        (-width * 0.55, 0.28), (-width * 0.35, length * 0.86),
    ]
    n = len(outline)
    verts = [(x, y, z - 0.012) for x, y in outline] + [(x, y, z + 0.012) for x, y in outline]
    faces = [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
    mesh = bpy.data.meshes.new(name + " mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collections["03_POINTERS"].objects.link(obj)
    obj.data.materials.append(mat)
    obj.rotation_euler[2] = math.radians(angle_deg - 90)
    bevel(obj, 0.012, 3)
    return obj


# Readings: 42 %RH and 26 °C, deliberately separated for legibility.
rh_angle = 225 - 270 * 0.42
temp_angle = 225 - 270 * ((26 + 20) / 70)
pointer("Needle | humidity 42 percent RH", 2.19, 0.105, 0.47, rh_angle, 0.416, black_metal)
pointer("Needle | temperature 26 Celsius", 1.83, 0.082, 0.39, temp_angle, 0.457, red_enamel)
cylinder("Hub | turned brass boss", 0.205, 0.090, 0.487, polished, "03_POINTERS", 0.025)
cylinder("Hub | blued pivot screw", 0.112, 0.042, 0.555, hub_dark, "03_POINTERS", 0.014)
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0.580))
slot = finish(bpy.context.object, "Hub | machined screw slot", slot_mat, "03_POINTERS", False)
slot.dimensions = (0.145, 0.022, 0.008)
slot.rotation_euler[2] = math.radians(24)
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
bevel(slot, 0.005, 2)

# Closed, thin, shallow-domed lens with true transmission and edge thickness.
lens_profile = [
    (0.0, 0.692), (0.60, 0.690), (1.20, 0.680), (1.80, 0.665),
    (2.20, 0.645), (2.47, 0.620), (2.50, 0.600), (2.47, 0.593),
    (2.20, 0.618), (1.80, 0.638), (1.20, 0.653), (0.60, 0.663), (0.0, 0.665),
]
lathe("Lens | shallow domed mineral glass", lens_profile, glass, "04_GLASS", 256)

# Assembly root and dataset-friendly metadata.
root = bpy.data.objects.new("THERMO_HYGROMETER_ROOT", None)
collections["01_CASE"].objects.link(root)
root.empty_display_type = "CIRCLE"
root.empty_display_size = 3.1
root["asset_class"] = "round_dual_pointer_thermo_hygrometer"
root["temperature_c"] = 26.0
root["relative_humidity_percent"] = 42.0
root["diameter_mm"] = 120.0
root["construction"] = "brass shell; printed dial; independent needles; domed mineral lens"
for cname in ["01_CASE", "02_DIAL", "03_POINTERS", "04_GLASS"]:
    for obj in list(collections[cname].objects):
        if obj != root:
            obj.parent = root

# Studio wall, broad product lights and two useful inspection cameras.
bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, -0.62))
wall = finish(bpy.context.object, "Studio | plaster backdrop", wall_mat, "05_STUDIO", False)

world = bpy.data.worlds.new("Studio ambient")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.34, 0.39, 0.43, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.32


def aim(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def area(name, loc, power, size, color, target=(0, 0, 0)):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = power
    data.shape = "DISK"
    data.size = size
    data.color = color
    obj = bpy.data.objects.new(name, data)
    collections["05_STUDIO"].objects.link(obj)
    obj.location = loc
    aim(obj, target)
    return obj


area("Light | large warm key", (-4.5, 5.0, 8.0), 1050, 5.0, (1.0, 0.88, 0.72))
area("Light | cool soft fill", (5.0, -2.0, 6.0), 780, 4.0, (0.74, 0.85, 1.0))
area("Light | upper rim strip", (0.5, 5.0, 2.8), 560, 3.0, (1.0, 0.95, 0.83))
area("Light | frontal dial lift", (-1.0, -4.0, 8.0), 260, 3.5, (1.0, 1.0, 1.0))


def camera(name, loc, target, ortho):
    data = bpy.data.cameras.new(name)
    obj = bpy.data.objects.new(name, data)
    collections["05_STUDIO"].objects.link(obj)
    obj.location = loc
    aim(obj, target)
    data.type = "ORTHO"
    data.ortho_scale = ortho
    data.lens = 70
    return obj


hero = camera("Camera | three quarter product view", (5.4, -6.4, 20.5), (0, 0.10, 0.05), 8.15)
front = camera("Camera | orthographic dial inspection", (0, 0, 20), (0, 0, 0), 7.25)
scene.camera = hero

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 112
scene.cycles.use_denoising = True
scene.cycles.max_bounces = 12
scene.cycles.transmission_bounces = 8
scene.cycles.glossy_bounces = 6
scene.render.resolution_x = 1500
scene.render.resolution_y = 1500
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.film_transparent = False
scene.render.filepath = str(OUT / "round_thermo_hygrometer_hero.png")
scene.view_settings.view_transform = "AgX"
try:
    scene.view_settings.look = "AgX - Medium High Contrast"
except Exception:
    pass

# Keep the saved project convenient to open and inspect.
bpy.ops.object.select_all(action="DESELECT")
root.select_set(True)
bpy.context.view_layer.objects.active = root
for screen in bpy.data.screens:
    for area_ui in screen.areas:
        if area_ui.type == "VIEW_3D":
            area_ui.spaces.active.region_3d.view_perspective = "CAMERA"

bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "round_thermo_hygrometer.blend"))
print("STRUCTURED_REVIEW", {
    "mesh_objects": sum(o.type == "MESH" for o in bpy.data.objects),
    "materials": len(bpy.data.materials),
    "dial_texture_packed": bool(image.packed_file),
    "temperature_c": root["temperature_c"],
    "humidity_percent": root["relative_humidity_percent"],
    "active_camera": scene.camera.name,
})
bpy.ops.render.render(write_still=True)
print("RENDER_COMPLETE", scene.render.filepath)
