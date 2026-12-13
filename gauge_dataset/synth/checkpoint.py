"""Validate completed scenes and restore file-backed generation checkpoints."""
from __future__ import annotations

import json
from pathlib import Path

from gauge_dataset.schema import SCHEMA_VERSION
from gauge_dataset.synth.validate import validate_annotation


def load_scene(
    image_path: Path,
    annotation_path: Path,
    composition_version: int | None = None,
    seed: int | None = None,
) -> dict | None:
    if not image_path.is_file() or image_path.stat().st_size == 0:
        return None
    try:
        record = json.loads(annotation_path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            return None
        if record.get("scene_id") != annotation_path.stem or record.get("file_name") != image_path.name:
            return None
        if record.get("schema_version") != SCHEMA_VERSION or not isinstance(record.get("instruments"), list):
            return None
        if not isinstance(record.get("seed"), int) or isinstance(record.get("seed"), bool):
            return None
        camera = record.get("camera")
        if not isinstance(camera, dict) or not isinstance(camera.get("view_angle_deg"), (int, float)):
            return None
        if seed is not None and record["seed"] != seed:
            return None
        if composition_version is not None:
            if int(record.get("composition_version", 1)) != int(composition_version):
                return None
        if validate_annotation(record, image_path):
            return None
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return None
    return record


def scene_complete(
    image_path: Path,
    annotation_path: Path,
    composition_version: int | None = None,
    seed: int | None = None,
) -> bool:
    return load_scene(image_path, annotation_path, composition_version, seed) is not None


def load_manifest(path: Path) -> dict[str, dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    rows = {}
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("scene_id"), str):
            rows[row["scene_id"]] = row
    return rows


def load_stats(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        stats = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return stats if isinstance(stats, dict) else None


def write_stats(path: Path, stats: dict) -> None:
    path.write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
