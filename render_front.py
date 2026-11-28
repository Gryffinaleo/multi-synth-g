import bpy
from pathlib import Path

ROOT = Path(__file__).resolve().parent
scene = bpy.context.scene
scene.camera = bpy.data.objects["Camera | orthographic dial inspection"]
scene.render.resolution_x = 1400
scene.render.resolution_y = 1400
scene.render.resolution_percentage = 100
scene.cycles.samples = 96
scene.render.filepath = str(ROOT / "output" / "round_thermo_hygrometer_front.png")
bpy.ops.render.render(write_still=True)
print("RENDER_COMPLETE", scene.render.filepath)
