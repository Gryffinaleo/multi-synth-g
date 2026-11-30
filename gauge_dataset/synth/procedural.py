"""Procedural gauge construction and progress reporting for scene generation."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from gauge_dataset.synth.dial import build_dial
from gauge_dataset.synth.gauges import create_digital, create_mercury
from gauge_dataset.synth.instances import randomize_glass, spawn_instance
from gauge_dataset.synth.spec import format_value, sample_spec
from gauge_dataset.synth.style import (
    apply_pointer_style,
    configure_pressure_scales,
    render_color_bands,
    sample_style,
)
from gauge_dataset.synth.gauge_types import (
    ANALOG,
    DIGITAL,
    GAUGE_TYPES,
    MERCURY,
    sample_digital,
    sample_mercury,
)


def format_seconds(value: float) -> str:
    value = max(0.0, float(value))
    hours = int(value // 3600)
    minutes = int(value % 3600 // 60)
    seconds = int(value % 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def report_progress(out_dir: Path, done: int, total: int, started: float, seed: int,
                    status: str = "rendering", failures: int = 0,
                    extra: Path | None = None) -> None:
    """Print a one-line progress bar and persist it for the shell watcher."""
    elapsed = max(1e-6, time.time() - started)
    rate = elapsed / done if done else 0.0
    eta = rate * max(0, total - done)
    percent = 100.0 * done / total if total else 0.0
    width = 28
    filled = int(width * percent / 100.0)
    bar = "#" * filled + "-" * (width - filled)
    line = (
        f"[{bar}] {done}/{total} {percent:5.1f}% "
        f"elapsed {format_seconds(elapsed)} eta {format_seconds(eta)} {status}"
    )
    print("\r" + line if sys_atty() else line, end="" if sys_atty() else "\n", flush=True)
    payload = {
        "done": done,
        "total": total,
        "percent": round(percent, 2),
        "elapsed_s": round(elapsed, 1),
        "eta_s": round(eta, 1),
        "rate_s_per_image": round(rate, 2),
        "last_seed": seed,
        "failures": failures,
        "status": status,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        text = json.dumps(payload, ensure_ascii=False, indent=1)
        (out_dir / "progress.json").write_text(text, encoding="utf-8")
        if extra is not None:
            Path(extra).parent.mkdir(parents=True, exist_ok=True)
            Path(extra).write_text(text, encoding="utf-8")
    except OSError:
        pass


def sys_atty() -> bool:
    import sys

    return bool(sys.stdout.isatty())


def sample_unit(cfg: dict, rng) -> str:
    units = list(cfg.get("units", {"MPa": 1.0}).items())
    return rng.choices([name for name, _ in units], weights=[float(w) for _, w in units], k=1)[0]


def sample_spec_for_variant(cfg: dict, catalog: list, rng):
    """``decimal`` keeps only dials whose printed labels actually contain a decimal point."""
    spec = sample_spec(catalog, rng)
    if cfg.get("variant") != "decimal":
        return spec
    for _ in range(30):
        texts = _label_texts(spec)
        if any("." in text for text in texts):
            return spec
        spec = sample_spec(catalog, rng)
    return spec


def _label_texts(spec) -> list[str]:
    return [format_value(spec.value_at_division(i), spec.decimals) for i in spec.label_indices]


def sample_composition(cfg: dict, rng) -> list[tuple[str, tuple[float, float], float]]:
    """Return ``(kind, xy, roll)`` for every gauge that must appear in the scene."""
    layouts = cfg.get("layouts") or {}
    wanted: list[str] = []
    for kind, count in (cfg.get("types") or {}).items():
        if kind not in GAUGE_TYPES:
            raise ValueError(f"unknown gauge type {kind!r}; supported: {', '.join(GAUGE_TYPES)}")
        wanted.extend([kind] * int(count))
    if not wanted:
        raise ValueError("generation config 'types' is empty")
    if cfg.get("require_all_types") and not set(GAUGE_TYPES).issubset(set(wanted)):
        raise ValueError(
            "require_all_types is set but 'types' does not contain every gauge type "
            f"({', '.join(GAUGE_TYPES)})"
        )
    out: list[tuple[str, tuple[float, float], float]] = []
    for kind in wanted:
        slot = layouts.get(kind)
        if slot is None:
            raise ValueError(f"generation config is missing layouts.{kind}")
        jitter = float(slot.get("jitter", 0.08))
        x = float(slot["xy"][0]) + rng.uniform(-jitter, jitter)
        y = float(slot["xy"][1]) + rng.uniform(-jitter, jitter)
        roll = rng.uniform(*slot.get("roll", [-6.0, 6.0]))
        out.append((kind, (x, y), roll))
    return out


def spawn_gauge(kind: str, idx: int, xy, roll: float, cfg: dict, catalog: list,
                asset_root: Path, font_pool: list, rng):
    """Create one gauge of ``kind`` and return its instance object."""
    if kind == ANALOG:
        inst = spawn_instance(idx, xy, roll, asset_root, rng, font_pool)
        sampled = sample_spec_for_variant(cfg, catalog, rng)
        unit = sample_unit(cfg, rng)
        analog_cfg = cfg.get("analog") or {}
        specs = configure_pressure_scales(sampled, unit, analog_cfg, rng)
        inst.spec = specs[0]
        inst.specs = specs
        inst.unit = specs[0].unit
        inst.read_frac = rng.uniform(0.03, 0.97)
        style = sample_style(rng, analog_cfg)
        apply_pointer_style(inst, style)
        if rng.random() < float(analog_cfg.get("color_band_prob", 0.0)):
            render_color_bands(inst, specs[0], style, analog_cfg)
        randomize_glass(inst, rng)
        rotate_deg = inst.read_frac * specs[0].span_deg
        pointer_rot = 180.0 - rotate_deg - (180.0 - specs[0].span_deg) / 2.0
        inst.pointer.rotation_euler = (0.0, 0.0, math.radians(pointer_rot))
        build_dial(inst, font_pool, rng, cfg, asset_root)
        return inst
    if kind == DIGITAL:
        spec = sample_digital(rng, cfg.get("digital") or {})
        return create_digital(idx, xy, roll, spec, rng, font_pool, asset_root)
    if kind == MERCURY:
        spec = sample_mercury(rng, cfg.get("mercury") or {})
        return create_mercury(idx, xy, roll, spec, rng, font_pool, asset_root)
    raise ValueError(f"unknown gauge type {kind!r}")
