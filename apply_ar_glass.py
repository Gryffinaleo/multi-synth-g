import bpy
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
scene = bpy.context.scene

mat = bpy.data.materials["Lens | clear domed mineral glass"]
nodes = mat.node_tree.nodes
links = mat.node_tree.links
p = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
out = next(n for n in nodes if n.type == "OUTPUT_MATERIAL")
transparent = nodes.new("ShaderNodeBsdfTransparent")
transparent.inputs["Color"].default_value = (1, 1, 1, 1)
mix = nodes.new("ShaderNodeMixShader")
mix.label = "Anti-reflective coated mineral glass"
mix.inputs[0].default_value = 0.12
links.new(transparent.outputs[0], mix.inputs[1])
links.new(p.outputs[0], mix.inputs[2])
links.new(mix.outputs[0], out.inputs["Surface"])

boss = bpy.data.objects["Hub | turned brass boss"]
boss.scale.x = 0.80
boss.scale.y = 0.80
boss.data.materials.clear()
boss.data.materials.append(bpy.data.materials["Brass | fine directional brushing"])
cap = bpy.data.objects["Hub | blued pivot screw"]
cap.scale.x = 0.82
cap.scale.y = 0.82
bpy.data.objects["Hub | machined screw slot"].scale.x = 0.82

scene.camera = bpy.data.objects["Camera | three quarter product view"]
scene.render.resolution_x = 1500
scene.render.resolution_y = 1500
scene.cycles.samples = 128
scene.render.filepath = str(OUT / "round_thermo_hygrometer_hero.png")
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "round_thermo_hygrometer.blend"))

scene.camera = bpy.data.objects["Camera | orthographic dial inspection"]
scene.render.resolution_x = 1000
scene.render.resolution_y = 1000
scene.cycles.samples = 48
scene.render.filepath = str(OUT / "ar_front_preview.png")
bpy.ops.render.render(write_still=True)
print("AR_FRONT_PREVIEW_COMPLETE", scene.render.filepath)
