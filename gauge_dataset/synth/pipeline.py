"""Generation loop: scene sampling, rendering, manifest and progress reporting.

A scene must contain at least one gauge of each supported type
(``analog_pointer``, ``digital_display``, ``liquid_column``); the composition
and slot layout are config driven. All annotations are analytic —derived from
the gauge model, never read back from rendered pixels.
"""
from __future__ import annotations

import json
import math
import os
import random
import time
import traceback
from pathlib import Path

import bpy
from mathutils import Vector

from gauge_dataset.schema import make_scene_record
from gauge_dataset.synth import annotate as annotate_mod
from gauge_dataset.synth.camera import log, place_camera, sample_view_angle, solve_camera
from gauge_dataset.synth.checkpoint import load_stats, scene_complete, write_stats
from gauge_dataset.synth.config import assign_split, resolve
from gauge_dataset.synth.dial import build_dial, build_font_pool
from gauge_dataset.synth.gauges import create_digital, create_mercury
from gauge_dataset.synth.instances import (
    build_pointer_cache,
    randomize_glass,
    spawn_instance,
)
from gauge_dataset.synth.scene import (
    add_industrial_props,
    add_wall,
    hide_default_objects,
    hide_sources,
    purge_generated,
    scene_setup,
    setup_world,
)
from gauge_dataset.synth.spec import format_value, parse_catalog, sample_spec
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

MAX_ATTEMPTS = 16


def format_seconds(value: float) -> str:
    value = max(0.0, float(value))
    hours = int(value // 3600)
    minutes = int(value % 3600 // 60)
    seconds = int(value % 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def report_progress(out_dir: Path, done: int, total: int, started: float, seed: int,
                    status: str = "rendering", failures: int = 0,
                    extra: Path | None = None) -> None:
    """Print a one-line progress bar and persist it for the host build watcher."""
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


def run_image(cfg: dict, catalog: list, asset_root: Path, font_pool: list, seed: int,
              out_dir: Path) -> dict:
    rng = random.Random(seed)
    split = assign_split(seed, cfg)
    ood = split == "ood"
    purge_generated()
    hide_sources(True)
    hide_default_objects()
    setup_world(asset_root, rng)
    cam = bpy.data.objects["Camera"]
    fov_lo, fov_hi = cfg.get("camera_fov_deg", [35.0, 55.0])
    cam.data.angle = math.radians(rng.uniform(float(fov_lo), float(fov_hi)))
    if not ood and rng.random() < float(cfg.get("negative_prob", 0.0)):
        return run_negative(cfg, asset_root, seed, out_dir, split)
    # fix the bucket once per image, but resample the angle inside the bucket on retries
    bucket, _ = sample_view_angle(cfg, rng)
    if ood:
        bucket = "large"

    for _attempt in range(MAX_ATTEMPTS):
        composition = sample_composition(cfg, rng)
        instances = [
            spawn_gauge(kind, idx, xy, roll, cfg, catalog, asset_root, font_pool, rng)
            for idx, (kind, xy, roll) in enumerate(composition)
        ]

        if rng.random() < float(cfg.get("wall_prob", 0.5)):
            add_wall(rng, asset_root, cfg)
        add_industrial_props(rng, cfg)

        if bucket == "frontal":
            view_angle = 0.0
        else:
            view_angle = rng.uniform(*cfg["view_angle"][f"{bucket}_range"])
            if ood:
                view_angle += float((cfg.get("ood") or {}).get("view_angle_boost", 0.0))
                view_angle = min(view_angle, float(cfg["view_angle"].get("large_range", [20.0, 45.0])[1]))

        info = solve_camera(cfg, instances, cam, rng, view_angle=view_angle, bucket=bucket)
        if info is None:
            purge_generated()
            continue

        bpy.context.view_layer.update()
        angles = [_instance_view_angle(inst) for inst in instances]
        if max(angles) > float(cfg.get("max_instance_view_angle", 45.0)):
            purge_generated()
            continue
        camera_info = {
            "view_angle": info["view_angle"],
            "bucket": info["bucket"],
            "azimuth": info["azimuth"],
            "roll": info["roll"],
            "distance": info["distance"],
        }
        instruments = []
        for inst, metric in zip(instances, info["metrics"]):
            instruments.append(annotate_mod.annotate_gauge(inst, metric, cfg, camera_info))
        present = sorted({gauge["reading_method"] for gauge in instruments})
        missing = set(GAUGE_TYPES) - set(present)
        if cfg.get("require_all_types") and missing:
            purge_generated()
            continue

        variant = str(cfg.get("variant", "main"))
        name = f"{variant}_{seed:06d}"
        image_path = out_dir / "images" / f"{name}.jpg"
        bpy.context.scene.render.filepath = str(image_path)
        bpy.ops.render.render(write_still=True)

        record = make_scene_record(
            scene_id=name, file_name=f"{name}.jpg", width=cfg["width"], height=cfg["height"],
            split=split, source="synth", variant=variant, seed=seed,
            git_commit=str(os.environ.get("SYNTH_GIT_COMMIT", "unknown")),
            camera={
                "location": [round(float(v), 4) for v in cam.location],
                "view_angle_deg": round(info["view_angle"], 3),
                "azimuth_deg": round(info["azimuth"], 3),
                "roll_deg": round(info["roll"], 3),
                "fov_deg": round(math.degrees(float(cam.data.angle)), 3),
                "distance": round(info["distance"], 4),
            },
            instruments=instruments,
        )
        (out_dir / "annotations" / f"{name}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        purge_generated()
        return {
            "seed": seed,
            "scene_id": name,
            "split": split,
            "n_instruments": len(instruments),
            "reading_methods": present,
            "bucket": info["bucket"],
            "view_angle": round(info["view_angle"], 2),
            "instruments": instruments,
        }

    raise RuntimeError(f"failed to satisfy constraints for seed {seed}")


def run_negative(cfg: dict, asset_root: Path, seed: int, out_dir: Path, split: str) -> dict:
    """Render a gauge-free background scene used as a hard negative for S0."""
    rng = random.Random(seed)
    purge_generated()
    hide_sources(True)
    hide_default_objects()
    setup_world(asset_root, rng)
    add_wall(rng, asset_root, cfg)
    add_industrial_props(rng, cfg)
    cam = bpy.data.objects["Camera"]
    fov_lo, fov_hi = cfg.get("camera_fov_deg", [35.0, 55.0])
    cam.data.angle = math.radians(rng.uniform(float(fov_lo), float(fov_hi)))
    place_camera(
        cam,
        distance=rng.uniform(6.0, 12.0),
        view_angle=rng.uniform(0.0, 10.0),
        azimuth=rng.uniform(0.0, 360.0),
        roll=rng.uniform(*cfg.get("camera_roll_deg", [-20.0, 20.0])),
        target=Vector((0.0, 0.0, 0.0)),
    )
    bpy.context.view_layer.update()
    variant = str(cfg.get("variant", "main"))
    name = f"{variant}_{seed:06d}"
    image_path = out_dir / "images" / f"{name}.jpg"
    bpy.context.scene.render.filepath = str(image_path)
    bpy.ops.render.render(write_still=True)
    record = make_scene_record(
        scene_id=name, file_name=f"{name}.jpg", width=cfg["width"], height=cfg["height"],
        split=split, source="synth-negative", variant=variant, seed=seed,
        git_commit=str(os.environ.get("SYNTH_GIT_COMMIT", "unknown")), camera={}, instruments=[],
    )
    (out_dir / "annotations" / f"{name}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    purge_generated()
    return {
        "seed": seed,
        "scene_id": name,
        "split": split,
        "n_instruments": 0,
        "reading_methods": [],
        "bucket": "negative",
        "view_angle": 0.0,
        "instruments": [],
    }


def _instance_view_angle(inst) -> float:
    from gauge_dataset.synth.instances import instance_view_angle

    return instance_view_angle(inst)


def generate(cfg: dict) -> Path:
    """Render ``cfg['count']`` scenes into ``cfg['output']`` and return the manifest path."""
    out_dir = resolve(cfg["output"])
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    (out_dir / "annotations").mkdir(parents=True, exist_ok=True)
    asset_root = resolve(cfg["asset_root"])
    catalog = parse_catalog(cfg["catalog"])
    log(f"catalog entries={len(catalog)} asset_root={asset_root} variant={cfg.get('variant')}")
    log(f"composition types={cfg.get('types')} require_all={cfg.get('require_all_types')}")

    device = scene_setup(cfg)
    log(f"device={device}")
    build_pointer_cache()
    font_pool = build_font_pool(asset_root, random.Random(0), int(cfg.get("font_pool", 8)))
    start = int(cfg["start_seed"])
    count = int(cfg["count"])

    default_stats = {
        "count": 0,
        "by_bucket": {},
        "by_type": {},
        "by_n_instruments": {},
        "by_span": {},
        "by_divisions": {},
        "by_split": {},
        "failures": [],
    }
    stats = load_stats(out_dir / "stats.json") or default_stats
    for key, value in default_stats.items():
        stats.setdefault(key, value)
    stats.setdefault("failures", [])
    variant = str(cfg.get("variant", "main"))
    manifest_path = out_dir / "manifest.jsonl"
    stats_path = out_dir / "stats.json"
    started = time.time()
    progress_path = Path(cfg["progress_path"]) if cfg.get("progress_path") else None
    report_progress(out_dir, 0, count, started, start, status="starting", extra=progress_path)
    done = 0
    with manifest_path.open("a", encoding="utf-8") as manifest:
        for seed in range(start, start + count):
            scene_id = f"{variant}_{seed:06d}"
            image_path = out_dir / "images" / f"{scene_id}.jpg"
            annotation_path = out_dir / "annotations" / f"{scene_id}.json"
            if scene_complete(image_path, annotation_path):
                done += 1
                report_progress(out_dir, done, count, started, seed, status="resuming",
                                failures=len(stats["failures"]), extra=progress_path)
                continue
            try:
                row = run_image(cfg, catalog, asset_root, font_pool, seed, out_dir)
            except Exception as exc:  # keep going; record the failure
                log("seed", seed, "FAILED", repr(exc))
                stats["failures"].append({"seed": seed, "error": repr(exc)})
                traceback.print_exc()
                write_stats(stats_path, stats)
                report_progress(out_dir, done, count, started, seed,
                                status="rendering (last seed failed)",
                                failures=len(stats["failures"]), extra=progress_path)
                continue
            stats["count"] += 1
            stats["by_bucket"][row["bucket"]] = stats["by_bucket"].get(row["bucket"], 0) + 1
            key = str(row["n_instruments"])
            stats["by_n_instruments"][key] = stats["by_n_instruments"].get(key, 0) + 1
            stats["by_split"][row["split"]] = stats["by_split"].get(row["split"], 0) + 1
            for kind in row["reading_methods"]:
                stats["by_type"][kind] = stats["by_type"].get(kind, 0) + 1
            for gauge in row["instruments"]:
                if gauge.get("reading_method") != ANALOG:
                    continue
                span_key = str(int(round(gauge["scales"][0]["span_deg"])))
                stats["by_span"][span_key] = stats["by_span"].get(span_key, 0) + 1
                div_key = str(gauge["scales"][0]["divisions"])
                stats["by_divisions"][div_key] = stats["by_divisions"].get(div_key, 0) + 1
            manifest.write(
                json.dumps(
                    {
                        "scene_id": row["scene_id"],
                        "file": f"images/{row['scene_id']}.jpg",
                        "annotation": f"annotations/{row['scene_id']}.json",
                        "split": row["split"],
                        "seed": row["seed"],
                        "n_instruments": row["n_instruments"],
                        "reading_methods": row["reading_methods"],
                        "view_bucket": row["bucket"],
                        "view_angle_deg": row["view_angle"],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            write_stats(stats_path, stats)
            done += 1
            report_progress(out_dir, done, count, started, seed,
                            status="done" if done == count else "rendering",
                            failures=len(stats["failures"]), extra=progress_path)

    write_stats(stats_path, stats)
    log(f"done generated={stats['count']} processed={done} failures={len(stats['failures'])} -> {out_dir}")
    return manifest_path
