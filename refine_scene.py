import bpy
from mathutils import Vector, Matrix
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
scene = bpy.context.scene

# Anti-reflective mineral glass: retain transmission, suppress softbox glare.
glass = bpy.data.materials["Lens | clear domed mineral glass"]
p = next(n for n in glass.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
p.inputs["Roughness"].default_value = 0.022
p.inputs["Specular IOR Level"].default_value = 0.075
p.inputs["IOR"].default_value = 1.46

front_light = bpy.data.objects["Light | frontal dial lift"]
front_light.visible_glossy = False
front_light.data.energy = 150
bpy.data.objects["Light | cool soft fill"].data.energy = 620
scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.26

# Keep world Y upright in the product photograph instead of rolling the dial.
def aim_y_up(obj, target, up=Vector((0, 1, 0))):
    direction = (Vector(target) - obj.location).normalized()
    right = direction.cross(up).normalized()
    true_up = (-direction).cross(right).normalized()
    back = -direction
    obj.rotation_euler = Matrix((
        (right.x, true_up.x, back.x),
        (right.y, true_up.y, back.y),
        (right.z, true_up.z, back.z),
    )).to_euler()

hero = bpy.data.objects["Camera | three quarter product view"]
aim_y_up(hero, (0, 0.10, 0.05))
front = bpy.data.objects["Camera | orthographic dial inspection"]
aim_y_up(front, (0, 0, 0))
scene.camera = hero

# Save production settings before making a faster review render.
scene.render.resolution_x = 1500
scene.render.resolution_y = 1500
scene.cycles.samples = 112
scene.render.filepath = str(OUT / "round_thermo_hygrometer_hero.png")
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "round_thermo_hygrometer.blend"))

scene.render.resolution_x = 1000
scene.render.resolution_y = 1000
scene.cycles.samples = 48
scene.render.filepath = str(OUT / "refined_preview.png")
bpy.ops.render.render(write_still=True)
print("REFINED_PREVIEW_COMPLETE", scene.render.filepath)
