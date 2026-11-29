"""Editable pressure-gauge style sampling and dual-scale derivation.

Pure sampling functions are host-testable; Blender imports are confined to the
mesh/material creation functions.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

from gauge_dataset.schema import convert_pressure
from gauge_dataset.synth.spec import DialSpec


@dataclass(frozen=True)
class DialStyle:
    pointer_color: tuple[float, float, float, float]
    band_colors: tuple[tuple[float, float, float, float], ...]


def sample_style(rng, cfg: dict | None = None) -> DialStyle:
    cfg = cfg or {}
    pointer_colors = cfg.get("pointer_colors") or [
        [0.025, 0.025, 0.030, 1.0],
        [0.80, 0.035, 0.030, 1.0],
        [0.03, 0.16, 0.42, 1.0],
    ]
    band_colors = cfg.get("band_colors") or [
        [0.10, 0.62, 0.30, 1.0],
        [0.95, 0.68, 0.08, 1.0],
        [0.80, 0.06, 0.05, 1.0],
    ]
    return DialStyle(
        pointer_color=tuple(float(v) for v in rng.choice(pointer_colors)),
        band_colors=tuple(tuple(float(v) for v in rng.choice(band_colors)) for _ in range(3)),
    )


def build_secondary_spec(primary: DialSpec, unit: str, scale_id: str = "scale_secondary") -> DialSpec:
    """Derive a concentric scale with identical fractions and converted values."""
    factor = convert_pressure(1.0, primary.unit, unit)
    decimals = max(primary.decimals, 2 if unit in {"psi", "kgf/cm²"} else primary.decimals)
    return replace(
        primary,
        vmin=float(primary.vmin) * factor,
        vmax=float(primary.vmax) * factor,
        division=float(primary.division) * factor,
        label_step=float(primary.label_step) * factor,
        decimals=decimals,
        label_indices=list(primary.label_indices),
        scale_id=scale_id,
        unit=unit,
        label_radius=max(0.30, primary.label_radius - 0.20),
        radial_offset=primary.radial_offset - 0.20,
        bands=[],
    )


def convert_primary_spec(primary: DialSpec, unit: str) -> DialSpec:
    """Convert a catalogue MPa spec while retaining primary radial placement."""
    converted = build_secondary_spec(primary, unit, "scale_primary")
    converted.label_radius = primary.label_radius
    converted.radial_offset = primary.radial_offset
    return converted


def configure_pressure_scales(primary: DialSpec, unit: str, cfg: dict, rng) -> list[DialSpec]:
    """Convert the primary catalogue scale and optionally add one concentric scale."""
    primary = primary if unit == primary.unit else convert_primary_spec(primary, unit)
    primary.scale_id = "scale_primary"
    primary.unit = unit
    scales = [primary]
    probability = float(cfg.get("dual_scale_prob", 0.0))
    if rng.random() < probability:
        candidates = [item for item in cfg.get("secondary_units", ["bar", "psi"])
                      if item != primary.unit]
        if candidates:
            scales.append(build_secondary_spec(primary, rng.choice(candidates), "scale_secondary"))
    return scales


def make_color_bands(spec: DialSpec, style: DialStyle) -> list[dict]:
    """Split the full scale into contiguous, physically valued color bands."""
    count = len(style.band_colors)
    bands = []
    for index, color in enumerate(style.band_colors):
        start = index / count
        end = (index + 1) / count
        bands.append({
            "band_id": f"band_{index}",
            "start_frac": start,
            "end_frac": end,
            "value_start": spec.value_at_division(0) + start * spec.value_span,
            "value_end": spec.value_at_division(0) + end * spec.value_span,
            "color_rgba": list(color),
        })
    return bands


def apply_pointer_style(inst, style: DialStyle) -> None:
    """Copy the pointer material so per-instance edits never leak to templates."""
    pointer = inst.pointer
    if pointer.data is None:
        return
    if not pointer.data.materials:
        return
    material = pointer.data.materials[0]
    if material is None:
        return
    material = material.copy()
    material.name = f"GEN_{inst.name}_pointer_editable"
    pointer.data.materials[0] = material
    material.use_nodes = True
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            node.inputs["Base Color"].default_value = style.pointer_color
            node.inputs["Roughness"].default_value = 0.42


def render_color_bands(inst, spec: DialSpec, style: DialStyle, cfg: dict) -> None:
    """Create editable annular arc meshes immediately behind the tick marks."""
    bands = make_color_bands(spec, style)
    spec.bands = bands
    if not bands:
        return
    import bpy
    from gauge_dataset.synth.scene import link

    inner = float(cfg.get("band_inner_radius", 0.93))
    outer = float(cfg.get("band_outer_radius", 0.985))
    z = float(cfg.get("band_z", 0.0035))
    for band in bands:
        segments = max(4, int(math.ceil(spec.span_deg * (band["end_frac"] - band["start_frac"]) / 4.0)))
        vertices = []
        for step in range(segments + 1):
            fraction = band["start_frac"] + (band["end_frac"] - band["start_frac"]) * step / segments
            phi = math.radians(spec.start_deg - fraction * spec.span_deg)
            for radius in (inner, outer):
                vertices.append((radius * math.cos(phi), radius * math.sin(phi), z))
        faces = []
        for step in range(segments):
            base = step * 2
            faces.append((base, base + 1, base + 3, base + 2))
        mesh = bpy.data.meshes.new(f"GEN_{inst.name}_{spec.scale_id}_{band['band_id']}_mesh")
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        material = bpy.data.materials.new(f"GEN_{inst.name}_{spec.scale_id}_{band['band_id']}_material")
        material.use_nodes = True
        principled = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
        principled.inputs["Base Color"].default_value = tuple(band["color_rgba"])
        principled.inputs["Roughness"].default_value = 0.72
        mesh.materials.append(material)
        obj = bpy.data.objects.new(f"GEN_{inst.name}_{spec.scale_id}_{band['band_id']}", mesh)
        obj.parent = inst.empty
        link(obj)
