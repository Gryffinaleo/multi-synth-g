from pathlib import Path
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "assets"
OUT.mkdir(exist_ok=True)
S = 4096
C = S / 2
R = 1900.0


def font(size, bold=False):
    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for p in candidates:
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def polar(value, radius):
    angle = math.radians(225.0 - 270.0 * value)
    return C + radius * math.cos(angle), C - radius * math.sin(angle)


def arc(draw, v0, v1, radius, color, width, steps=180):
    pts = [polar(v0 + (v1 - v0) * i / steps, radius) for i in range(steps + 1)]
    draw.line(pts, fill=color, width=width, joint="curve")


def centered(draw, xy, text, fnt, fill):
    draw.text(xy, text, font=fnt, fill=fill, anchor="mm")


# Warm coated dial stock with extremely subtle print/paper variation.
rng = np.random.default_rng(726)
yy, xx = np.mgrid[0:S, 0:S]
d = np.sqrt((xx - C) ** 2 + (yy - C) ** 2) / R
base = np.zeros((S, S, 3), dtype=np.float32)
base[:] = (241.0, 238.0, 226.0)
vignette = np.clip(d - 0.65, 0, 0.35)[..., None] * np.array([10.0, 9.0, 7.0])
noise = rng.normal(0, 0.65, (S, S, 1))
base = np.clip(base - vignette + noise, 0, 255).astype(np.uint8)
img = Image.fromarray(base, "RGB")
d = ImageDraw.Draw(img)

ink = (27, 31, 31)
soft_ink = (66, 70, 66)
red = (142, 43, 34)
green = (73, 116, 91)
amber = (180, 116, 54)

# Fine printed borders and comfort bands.
arc(d, 0.0, 1.0, R * 0.985, (85, 83, 73), 5, 420)
arc(d, 0.0, 1.0, R * 0.755, (151, 145, 127), 3, 420)
arc(d, 0.40, 0.60, R * 0.875, green, 22, 100)
arc(d, (18 + 20) / 70, (24 + 20) / 70, R * 0.650, amber, 18, 60)

# Outer humidity scale: 0-100 %RH, 2% subdivisions.
for value in range(0, 101, 2):
    major = value % 10 == 0
    mid = value % 10 == 5
    outer = R * 0.970
    inner = R * (0.895 if major else (0.920 if mid else 0.940))
    p0 = polar(value / 100.0, inner)
    p1 = polar(value / 100.0, outer)
    d.line([p0, p1], fill=ink if major else soft_ink, width=10 if major else 4)

for value in range(0, 101, 10):
    centered(d, polar(value / 100.0, R * 0.805), str(value), font(142, True), ink)

# Inner temperature scale: -20 to 50 °C, 1 °C subdivisions.
for temp in range(-20, 51):
    v = (temp + 20) / 70.0
    major = temp % 10 == 0
    mid = temp % 5 == 0
    outer = R * 0.735
    inner = R * (0.665 if major else (0.687 if mid else 0.705))
    d.line([polar(v, inner), polar(v, outer)], fill=red if major else (117, 83, 72), width=8 if major else 3)

for temp in range(-20, 51, 10):
    v = (temp + 20) / 70.0
    centered(d, polar(v, R * 0.575), str(temp), font(108, False), red)

# Typography in the lower clear sector.
centered(d, (C, C + R * 0.265), "PRECISION", font(118, True), ink)
centered(d, (C, C + R * 0.390), "THERMO  •  HYGROMETER", font(57, False), soft_ink)
centered(d, (C - R * 0.280, C + R * 0.105), "%RH", font(142, True), soft_ink)
centered(d, (C + R * 0.280, C + R * 0.105), "°C", font(142, True), red)
centered(d, (C, C + R * 0.555), "SYNTHETIC HAIR  /  BIMETAL", font(38, False), (105, 104, 93))
centered(d, (C, C + R * 0.660), "No. 0726   ·   INDOOR INSTRUMENT", font(31, False), (126, 122, 108))

# Small calibration marks around the hub.
d.ellipse((C - 18, C - 18, C + 18, C + 18), outline=(112, 105, 85), width=3)

path = OUT / "dial_face.png"
img.save(path, optimize=True)
print(path)
