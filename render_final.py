import bpy
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
scene = bpy.context.scene

scene.camera = bpy.data.objects["Camera | three quarter product view"]
scene.render.resolution_x = 1500
scene.render.resolution_y = 1500
scene.cycles.samples = 128
scene.render.filepath = str(OUT / "round_thermo_hygrometer_hero.png")
bpy.ops.render.render(write_still=True)
print("FINAL_HERO_COMPLETE", scene.render.filepath)

scene.camera = bpy.data.objects["Camera | orthographic dial inspection"]
scene.render.resolution_x = 1400
scene.render.resolution_y = 1400
scene.cycles.samples = 112
scene.render.filepath = str(OUT / "round_thermo_hygrometer_front.png")
bpy.ops.render.render(write_still=True)
print("FINAL_FRONT_COMPLETE", scene.render.filepath)
