"""Render mode-specific gauge scenes with editable asset bodies.

The mode controls composition only: ``gauge`` uses the procedural pressure
meter, ``digital`` and ``thermometer`` use their original asset bodies, and
phase-two modes select an explicit generated template. Camera, annotation and
degradation are shared across modes.
"""
from __future__ import annotations

import json
import math
import os
import random
import time
from dataclasses import replace
from pathlib import Path

import bpy

from gauge_dataset.schema import make_scene_record
from gauge_dataset.synth import annotate as annotate_module
from gauge_dataset.synth.camera import log, sample_view_angle, scene_extent, solve_camera
from gauge_dataset.synth.checkpoint import load_manifest, load_scene, load_stats, write_stats
from gauge_dataset.synth.config import assign_split, resolve
from gauge_dataset.synth.dial import build_font_pool
from gauge_dataset.synth.gauge_types import (
    ANALOG,
    DIGITAL,
    MERCURY,
    sample_digital,
    sample_mercury,
)
from gauge_dataset.synth.instances import build_pointer_cache, instance_view_angle
from gauge_dataset.synth.procedural import report_progress, spawn_gauge
from gauge_dataset.synth.scene import (
    add_wall,
    hide_default_objects,
    hide_sources,
    purge_generated,
    render_scene,
    scene_setup,
    setup_world,
)
from gauge_dataset.synth.spec import parse_catalog
from gauge_dataset.synth.assets.assetlib import load_templates, purge_asset_data
from gauge_dataset.synth.assets.composition import (
    asset_groups,
    composition_matches,
    sample_mode_composition,
)
from gauge_dataset.synth.assets.instances import create_asset_digital, create_asset_mercury

MAX_ATTEMPTS = 4


def _review_case(cfg: dict, seed: int) -> dict:
    return dict((cfg.get("review_cases") or {}).get(str(seed)) or {})


def _scene_name(cfg: dict, seed: int) -> str:
    review = _review_case(cfg, seed)
    if cfg.get("template") and review.get("name"):
        return f"{cfg['template']}_{review['name']}_{seed:06d}"
    return f"{cfg['mode']}_{seed:06d}"


def _clear_failure(stats: dict, seed: int) -> None:
    stats["failures"] = [failure for failure in stats["failures"] if failure.get("seed") != seed]


def _restore_checkpoint(cfg: dict, out_dir: Path, composition_version: int) -> tuple[dict, dict[str, dict]]:
    mode = cfg["mode"]
    stats = {
        "count": 0,
        "mode": mode,
        "composition_version": composition_version,
        "by_type": {},
        "by_source": {},
        "by_split": {},
        "by_n_instruments": {},
        "failures": [],
    }
    previous_stats = load_stats(out_dir / "stats.json") or {}
    if previous_stats.get("composition_version", 1) == composition_version:
        failures = previous_stats.get("failures")
        if isinstance(failures, list):
            stats["failures"] = [item for item in failures if isinstance(item, dict)]

    recovered = _recover_rows(cfg, out_dir, composition_version)
    for row in recovered.values():
        _clear_failure(stats, row["seed"])
        _update_stats(stats, row)
    manifest_path = out_dir / "manifest.jsonl"
    manifest_path.write_text(
        "".join(
            json.dumps(_manifest_row(row, mode, composition_version), ensure_ascii=False) + "\n"
            for row in recovered.values()
        ),
        encoding="utf-8",
    )
    write_stats(out_dir / "stats.json", stats)
    return stats, recovered


def generate(cfg: dict) -> Path:
    """Render ``count`` scenes and return the manifest path."""
    mode = cfg["mode"]
    out_dir = resolve(cfg["output"])
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    (out_dir / "annotations").mkdir(parents=True, exist_ok=True)
    asset_root = resolve(cfg["asset_root"])
    catalog = parse_catalog(cfg["catalog"])
    device = scene_setup(cfg)
    log(
        f"device requested={cfg.get('device', 'auto')} selected={device} "
        f"cycles={bpy.context.scene.cycles.device}"
    )
    build_pointer_cache()
    font_pool = build_font_pool(asset_root, random.Random(0), int(cfg.get("font_pool", 8)))
    unit_font = _load_unit_font(asset_root, cfg)
    templates = load_templates(cfg, groups=asset_groups(mode))
    log(f"mode={mode} output={out_dir} templates={ {kind: sorted(items) for kind, items in templates.items()} }")
    start = int(cfg["start_seed"])
    count = int(cfg["count"])
    composition_version = int(cfg.get("composition_version", 1))
    stats, recovered = _restore_checkpoint(cfg, out_dir, composition_version)
    manifest_path = out_dir / "manifest.jsonl"
    stats_path = out_dir / "stats.json"
    started = time.time()
    report_progress(out_dir, 0, count, started, start, status="starting")
    done = 0
    with manifest_path.open("a", encoding="utf-8") as manifest:
        for seed in range(start, start + count):
            scene_id = _scene_name(cfg, seed)
            if scene_id in recovered:
                done += 1
                report_progress(
                    out_dir, done, count, started, seed,
                    status="done" if done == count else "resuming",
                    failures=len(stats["failures"]),
                )
                continue
            try:
                row = run_image(
                    cfg, catalog, asset_root, templates, font_pool, unit_font, seed, out_dir
                )
            except Exception as error:  # one failed seed must not stop a batch
                log("seed", seed, "FAILED", repr(error))
                _clear_failure(stats, seed)
                stats["failures"].append({"seed": seed, "error": repr(error)})
                write_stats(stats_path, stats)
                report_progress(
                    out_dir, done, count, started, seed,
                    status="rendering (last seed failed)", failures=len(stats["failures"]),
                )
                continue
            _clear_failure(stats, seed)
            _update_stats(stats, row)
            manifest.write(
                json.dumps(_manifest_row(row, mode, composition_version), ensure_ascii=False) + "\n"
            )
            write_stats(stats_path, stats)
            done += 1
            report_progress(
                out_dir, done, count, started, seed,
                status="done" if done == count else "rendering",
                failures=len(stats["failures"]),
            )

    write_stats(stats_path, stats)
    log(f"done mode={mode} generated={stats['count']} processed={done} failures={len(stats['failures'])}")
    return manifest_path


def _manifest_row(row: dict, mode: str, composition_version: int) -> dict:
    return {
        "scene_id": row["scene_id"],
        "file": f"images/{row['scene_id']}.jpg",
        "annotation": f"annotations/{row['scene_id']}.json",
        "split": row["split"],
        "mode": mode,
        "template_id": row.get("template_id"),
        "review_case": row.get("review_case"),
        "composition_version": composition_version,
        "seed": row["seed"],
        "n_instruments": row["n_instruments"],
        "reading_methods": row["reading_methods"],
        "view_bucket": row.get("bucket"),
        "view_angle_deg": row.get("view_angle"),
    }


def _recover_rows(cfg: dict, out_dir: Path, composition_version: int) -> dict[str, dict]:
    previous = load_manifest(out_dir / "manifest.jsonl")
    rows = {}
    for annotation_path in sorted((out_dir / "annotations").glob("*.json")):
        try:
            seed = int(annotation_path.stem.rsplit("_", 1)[1])
        except (IndexError, ValueError):
            continue
        image_path = out_dir / "images" / f"{annotation_path.stem}.jpg"
        record = load_scene(image_path, annotation_path, composition_version, seed)
        if record is not None:
            rows[record["scene_id"]] = _row_from_record(record, cfg, previous.get(record["scene_id"]))
    return rows


def _row_from_record(record: dict, cfg: dict, previous: dict | None) -> dict:
    previous = previous or {}
    camera = record["camera"]
    template_id = cfg.get("template") or ("thermo" if cfg["mode"] == "thermometer" else None)
    return {
        "scene_id": record["scene_id"],
        "split": record["split"],
        "seed": record["seed"],
        "n_instruments": len(record["instruments"]),
        "reading_methods": sorted({item["reading_method"] for item in record["instruments"]}),
        "sources": _record_sources(record, cfg),
        "template_id": previous.get("template_id", template_id),
        "review_case": previous.get("review_case", _review_case(cfg, record["seed"]).get("name")),
        "bucket": camera.get("view_bucket") or previous.get("view_bucket"),
        "view_angle": round(float(camera["view_angle_deg"]), 2),
    }


def _record_sources(record: dict, cfg: dict) -> list[str]:
    stored = record.get("source_models")
    if isinstance(stored, list) and stored and all(isinstance(item, str) for item in stored):
        return sorted(set(stored))
    if cfg.get("template"):
        return [cfg["template"]]
    source_mix = cfg.get("source_mix") or {}
    sources = set()
    for instrument in record["instruments"]:
        candidates = source_mix.get(instrument["reading_method"]) or {}
        template_id = instrument.get("template_id")
        if template_id in candidates:
            sources.add(template_id)
        elif len(candidates) == 1:
            sources.add(next(iter(candidates)))
        elif "procedural" in candidates:
            sources.add("procedural")
        elif template_id:
            sources.add(str(template_id))
    return sorted(sources)


def _sample_attempt_view(
    cfg: dict, rng, review: dict, bucket: str, view_angle: float, ood: bool
) -> float:
    if review or bucket == "frontal":
        return view_angle
    attempt_view = rng.uniform(*cfg["view_angle"][f"{bucket}_range"])
    if not ood:
        return attempt_view
    boost = float((cfg.get("ood") or {}).get("view_angle_boost", 0.0))
    maximum = float(cfg["view_angle"].get("large_range", [20.0, 45.0])[1])
    return min(attempt_view + boost, maximum)


def _solve_scene_camera(
    cfg: dict, instances: list, camera, rng, review: dict,
    seed: int, bucket: str, attempt_view: float,
) -> dict | None:
    extent = scene_extent(instances)
    info = solve_camera(
        cfg,
        instances,
        camera,
        rng,
        view_angle=attempt_view,
        bucket=bucket,
        extent=extent,
        azimuth=review.get("azimuth_deg"),
        cam_roll=review.get("camera_roll_deg"),
    )
    recovery_view = float(cfg["view_angle"].get("large_range", [25.0, 45.0])[0])
    if info is not None or review or bucket != "large" or attempt_view <= recovery_view:
        return info
    log(f"seed={seed} large-view camera constraints failed; retrying at {recovery_view:.2f}")
    return solve_camera(
        cfg, instances, camera, rng,
        view_angle=recovery_view, bucket=bucket, extent=extent,
    )


def run_image(cfg: dict, catalog: list, asset_root: Path, templates: dict,
              font_pool: list, unit_font, seed: int, out_dir: Path) -> dict:
    image_started = time.perf_counter()
    rng = random.Random(seed)
    review = _review_case(cfg, seed)
    split = review.get("split") or assign_split(seed, cfg)
    if cfg.get("template", "").endswith("_holdout"):
        split = "ood" if review.get("name") == "alternate_material" else "val"
    ood = split == "ood"
    purge_generated()
    hide_sources(True)
    hide_default_objects()
    setup_world(asset_root, rng)
    camera = bpy.data.objects["Camera"]
    fov_low, fov_high = cfg.get("camera_fov_deg", [35.0, 55.0])
    camera.data.angle = math.radians(rng.uniform(float(fov_low), float(fov_high)))

    if review:
        bucket = review.get("view_bucket", "frontal")
        view_angle = float(review.get("view_angle_deg", 0.0))
    else:
        bucket, view_angle = sample_view_angle(cfg, rng)
    if ood and not review:
        bucket = "large"

    for _attempt in range(MAX_ATTEMPTS):
        composition = sample_mode_composition(cfg, rng)
        instances = _create_scene_instances(
            composition, cfg, catalog, asset_root, templates, font_pool, unit_font, rng, review
        )
        bpy.context.view_layer.update()
        if rng.random() < float(cfg.get("wall_prob", 0.5)):
            add_wall(rng, asset_root, cfg)
        attempt_view = _sample_attempt_view(cfg, rng, review, bucket, view_angle, ood)
        info = _solve_scene_camera(cfg, instances, camera, rng, review, seed, bucket, attempt_view)
        if info is None:
            _discard_scene()
            continue
        bpy.context.view_layer.update()
        if max(instance_view_angle(instance) for instance in instances) > float(
            cfg.get("max_instance_view_angle", 50.0)
        ):
            _discard_scene()
            continue
        camera_info = {
            "view_angle": info["view_angle"],
            "bucket": info["bucket"],
            "azimuth": info["azimuth"],
            "roll": info["roll"],
            "distance": info["distance"],
        }
        instruments = [
            annotate_module.annotate_gauge(instance, metric, cfg, camera_info)
            for instance, metric in zip(instances, info["metrics"])
        ]
        present = sorted({gauge["reading_method"] for gauge in instruments})
        if not composition_matches(cfg["mode"], present):
            _discard_scene()
            continue
        name = _scene_name(cfg, seed)
        image_path = out_dir / "images" / f"{name}.jpg"
        bpy.context.scene.render.filepath = str(image_path)
        render_started = time.perf_counter()
        log(f"timing seed={seed} prepare_s={render_started - image_started:.3f}")
        render_scene()
        log(f"timing seed={seed} render_s={time.perf_counter() - render_started:.3f}")
        record = make_scene_record(
            scene_id=name, file_name=f"{name}.jpg", width=cfg["width"], height=cfg["height"],
            split=split, source="synth" if cfg["mode"] == "gauge" else "synth-asset",
            variant=cfg["mode"], composition_version=int(cfg.get("composition_version", 1)), seed=seed,
            git_commit=str(os.environ.get("SYNTH_GIT_COMMIT", "unknown")),
            camera={
                "location": [round(float(value), 4) for value in camera.location],
                "view_angle_deg": round(info["view_angle"], 3),
                "view_bucket": info["bucket"],
                "azimuth_deg": round(info["azimuth"], 3),
                "roll_deg": round(info["roll"], 3),
                "fov_deg": round(math.degrees(float(camera.data.angle)), 3),
                "distance": round(info["distance"], 4),
            },
            instruments=instruments,
        )
        sources = {getattr(instance, "source", "procedural") for instance in instances}
        record["source_models"] = sorted(sources)
        (out_dir / "annotations" / f"{name}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        _discard_scene()
        return {
            "scene_id": name,
            "split": split,
            "seed": seed,
            "n_instruments": len(instruments),
            "reading_methods": present,
            "sources": sorted(sources),
            "template_id": cfg.get("template") or ("thermo" if cfg["mode"] == "thermometer" else None),
            "review_case": review.get("name"),
            "bucket": info["bucket"],
            "view_angle": round(float(info["view_angle"]), 2),
        }
    _discard_scene()
    raise RuntimeError(f"failed to satisfy camera constraints for seed {seed}")


def _create_scene_instances(composition, cfg: dict, catalog: list, asset_root: Path,
                      templates: dict, font_pool: list, unit_font, rng, review: dict) -> list:
    instances = []
    for idx, (kind, xy, roll) in enumerate(composition):
        source = _choose_source(cfg, kind, rng)
        palette = review.get("material", "ivory")
        if source == "procedural":
            instance = spawn_gauge(
                kind, idx, xy, roll, cfg, catalog, asset_root, font_pool, rng
            )
            instance.source = "procedural"
        elif kind == ANALOG and source in (templates.get("thermo_hygrometer") or {}):
            from gauge_dataset.modeling.thermo_hygrometer import ThermoHygrometerInstance

            template = templates["thermo_hygrometer"][source]
            readings = review.get("readings") or _sample_hygro_readings(
                rng, cfg, template.meta.get("channels") or []
            )
            instance = ThermoHygrometerInstance(template, idx, xy, roll, readings, palette)
            instance.source = source
        elif kind == DIGITAL and source in (templates.get("digital_indicator") or {}):
            from gauge_dataset.modeling.digital_indicator import create_indicator

            spec = _sample_indicator_spec(rng, cfg, source, review)
            instance = create_indicator(
                templates["digital_indicator"][source], idx, xy, roll, spec,
                cfg["screen_px"], unit_font=unit_font, palette=palette,
            )
            instance.source = source
        elif kind == DIGITAL:
            instance = create_asset_digital(
                templates["digital"][source],
                idx,
                xy,
                roll,
                _sample_digital_spec(rng, cfg),
                rng,
                cfg["screen_px"],
                unit_font=unit_font,
            )
            instance.source = source
        elif kind == MERCURY:
            instance = create_asset_mercury(
                templates["mercury"][source],
                idx,
                xy,
                roll,
                sample_mercury(rng, cfg.get("mercury") or {}),
                rng,
                font_pool,
            )
            instance.source = source
        else:
            raise ValueError(f"unknown gauge type: {kind}")
        instances.append(instance)
    return instances


def _choose_source(cfg: dict, kind: str, rng) -> str:
    if cfg.get("template"):
        return cfg["template"]
    weights = cfg["source_mix"][kind]
    names = list(weights)
    return rng.choices(names, weights=[float(weights[name]) for name in names], k=1)[0]


def _sample_digital_spec(rng, cfg: dict):
    spec = sample_digital(rng, cfg.get("digital") or {})
    allowed = tuple(cfg.get("digital", {}).get("allowed_units", ("V", "mV")))
    unit = spec.unit if spec.unit in allowed else allowed[0]
    return replace(spec, unit=unit, mode="lcd")


def _sample_indicator_spec(rng, cfg: dict, template_id: str, review: dict):
    from gauge_dataset.modeling.digital_indicator import TEMPLATE_SPECS, make_indicator_spec

    meta = TEMPLATE_SPECS[template_id]
    if review:
        return make_indicator_spec(
            template_id,
            float(review.get("value_mm", 0.0)),
            review.get("unit", "mm"),
            review.get("status", "normal"),
        )
    ind_cfg = cfg.get("indicator") or {}
    blank_prob = float(ind_cfg.get("blank_prob", 0.0))
    overload_prob = float(ind_cfg.get("overload_prob", 0.0))
    roll = rng.random()
    if roll < blank_prob:
        return make_indicator_spec(template_id, 0.0, "mm", "blank")
    if roll < blank_prob + overload_prob:
        return make_indicator_spec(template_id, 0.0, "mm", "overload")
    unit_probs = ind_cfg.get("unit_probs") or {"mm": 1.0}
    units = list(unit_probs)
    unit = rng.choices(units, weights=[float(unit_probs[name]) for name in units], k=1)[0]
    range_mm = float(meta["range_mm"])
    resolution = float(meta["resolution_mm"])
    value_mm = rng.uniform(-range_mm, range_mm)
    if rng.random() < float(ind_cfg.get("nice_prob", 0.5)):
        step = resolution * (10 ** rng.randint(0, 2))
        value_mm = round(value_mm / step) * step
    value_mm = max(-range_mm, min(range_mm, round(value_mm, 6)))
    return make_indicator_spec(template_id, value_mm, unit, "normal")


def _sample_hygro_readings(rng, cfg: dict, channels: list) -> dict:
    hygro_cfg = cfg.get("hygrometer") or {}
    ranges = hygro_cfg.get("ranges") or {}
    quantize_prob = float(hygro_cfg.get("quantize_prob", 0.0))
    readings = {}
    for channel in channels:
        channel_id = channel["channel_id"]
        start = float(channel["value_start"])
        end = float(channel["value_end"])
        lo, hi = ranges.get(channel_id, (start, end))
        lo = max(float(lo), start)
        hi = min(float(hi), end)
        value = rng.uniform(lo, hi)
        if rng.random() < quantize_prob:
            value = float(round(value))
        readings[channel_id] = round(value, 4)
    return readings


def _load_unit_font(asset_root: Path, cfg: dict):
    """Load a font with Greek/Ohm glyphs for the editable unit label."""
    name = str((cfg.get("digital") or {}).get("unit_font") or "").strip()
    if not name:
        return None
    path = asset_root / "font_files" / name
    if not path.is_file():
        log(f"unit font not found: {path}; falling back to font pool")
        return None
    try:
        return bpy.data.fonts.load(str(path))
    except RuntimeError:
        log(f"unit font failed to load: {path}; falling back to font pool")
        return None


def _discard_scene() -> None:
    purge_generated()
    purge_asset_data()


def _update_stats(stats: dict, row: dict) -> None:
    stats["count"] += 1
    stats["by_split"][row["split"]] = stats["by_split"].get(row["split"], 0) + 1
    stats["by_n_instruments"][str(row["n_instruments"])] = (
        stats["by_n_instruments"].get(str(row["n_instruments"]), 0) + 1
    )
    for kind in row["reading_methods"]:
        stats["by_type"][kind] = stats["by_type"].get(kind, 0) + 1
    for source in row["sources"]:
        stats["by_source"][source] = stats["by_source"].get(source, 0) + 1
