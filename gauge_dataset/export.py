"""LabelMe conversion and synthetic-label export."""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
from pathlib import Path

LABEL_TO_CLS = {
    "clock": ("detect", 0),
    "scale": ("obb", 0),
    "center": ("obb", 1),
    "pointor": ("obb", 2),
    "pointer": ("obb", 2),
}
DETECT_NAMES = ["clock"]
OBB_NAMES = ["scale", "center", "pointer"]

KEYPOINT_ORDER = (
    "center",
    "pointer_tip",
    "pointer_tail",
    "arc_start",
    "arc_end",
    "dial_top",
    "dial_right",
)
from gauge_dataset.core import ROUTER_NAMES
from gauge_dataset.schema import (
    indicator_for_channel,
    primary_channel,
    region_for_channel,
    scale_for_channel,
)

YOLO_TASKS = ("detect", "pose", "obb", "text", "router", "screen", "thermo_pose")
ROUTER_CLASS = {name: index for index, name in enumerate(ROUTER_NAMES)}
TASK_NAMES = {
    "detect": ["gauge"],
    "pose": ["gauge"],
    "obb": OBB_NAMES,
    "text": ["text"],
    "router": ROUTER_NAMES,
    "screen": ["display"],
    "thermo_pose": ["thermometer"],
}
KPT_SHAPES = {
    "pose": ([7, 3], [0, 1, 2, 3, 4, 5, 6]),
    "screen": ([4, 3], [0, 1, 2, 3]),
    "thermo_pose": ([3, 3], [0, 1, 2]),
}
EXPORT_FORMATS = YOLO_TASKS + ("crnn",)
CLS_TASKS = ("unit", "range")
EXPORT_ROOT = Path("dataset/export")
LEGACY_CRNN_CHARSET = "0123456789.-MPakbr"
_EXTRA_CRNN_CHARS = "C°F%Rpsigfcm²/hHVuΩμn"
CRNN_CHARSET = LEGACY_CRNN_CHARSET + "".join(
    dict.fromkeys(char for char in _EXTRA_CRNN_CHARS if char not in LEGACY_CRNN_CHARSET)
)
NUMERIC_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def add_parsers(sub: argparse._SubParsersAction) -> None:
    prepare_parser = sub.add_parser("prepare", help="Convert LabelMe JSON into YOLO detect/obb datasets")
    prepare_parser.add_argument(
        "--dataset",
        default="dataset/raw",
        help="LabelMe dataset root containing full/clock and crops/clock",
    )
    prepare_parser.add_argument("--output", default="dataset/export/labelme", help="converted dataset root")
    prepare_parser.set_defaults(func=run_prepare)

    add_export_labels_parser(sub)
    add_merge_router_parser(sub)
    add_export_classify_parser(sub)


def add_export_labels_parser(sub: argparse._SubParsersAction) -> None:
    export_parser = sub.add_parser(
        "export-labels", help="Export every synthetic-label format (YOLO and CRNN)"
    )
    export_parser.add_argument("--source", default="dataset/raw/synth", help="generated dataset directory")
    export_parser.add_argument(
        "--output",
        default=str(EXPORT_ROOT),
        help="export root; use dataset/export/<dataset> for a single mode",
    )
    export_parser.add_argument(
        "--negative-dirs",
        nargs="*",
        default=None,
        help="extra dataset roots added as empty-label detect negatives",
    )
    export_parser.set_defaults(func=run_export_labels)


def add_merge_router_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser(
        "merge-router", help="Merge per-dataset router labels into one training set"
    )
    parser.add_argument(
        "--source",
        action="append",
        default=None,
        help="router dataset directory; repeat for gauge/digital/thermometer/multi",
    )
    parser.add_argument("--output", default="dataset/export/router-all", help="merged output root")
    parser.add_argument("--overwrite", action="store_true", help="replace a non-empty output")
    parser.set_defaults(func=run_merge_router)


def add_export_classify_parser(sub: argparse._SubParsersAction) -> None:
    parser = sub.add_parser(
        "export-classify", help="Export unit/range crop classification datasets"
    )
    parser.add_argument("--task", required=True, choices=CLS_TASKS)
    parser.add_argument("--source", required=True, help="generated dataset root")
    parser.add_argument("--output", required=True, help="classification output root")
    parser.add_argument("--margin", type=float, default=0.6, help="bbox margin ratio")
    parser.set_defaults(func=run_export_classify)


def _rectangle_to_yolo(points, img_w: int, img_h: int) -> str:
    (x1, y1), (x2, y2) = points[0], points[1]
    return (f"0 {(x1 + x2) / 2 / img_w:.6f} {(y1 + y2) / 2 / img_h:.6f} "
            f"{abs(x2 - x1) / img_w:.6f} {abs(y2 - y1) / img_h:.6f}")


def _rotation_to_yolo(points, img_w: int, img_h: int, cls_id: int) -> str:
    coords = []
    for x, y in points[:4]:
        coords += [x / img_w, y / img_h]
    return str(cls_id) + " " + " ".join(f"{c:.6f}" for c in coords)


def _convert_json(json_path: Path, task: str) -> tuple[str, tuple[int, int]] | None:
    from gauge_dataset.imageio import imread_unicode

    data = json.loads(json_path.read_text(encoding="utf-8"))
    img = imread_unicode(json_path.with_suffix(".jpg"))
    if img is None:
        print(f"warning: Failed to read image {json_path.with_suffix('.jpg')}")
        return None
    img_h, img_w = img.shape[:2]
    lines = []
    for shape in data.get("shapes", []):
        mapped = LABEL_TO_CLS.get(str(shape["label"]).strip().lower())
        if mapped is None or mapped[0] != task:
            continue
        _, cls_id = mapped
        stype = shape.get("shape_type")
        if task == "detect" and stype == "rectangle":
            lines.append(_rectangle_to_yolo(shape["points"], img_w, img_h))
        elif task == "obb" and stype == "rotation":
            lines.append(_rotation_to_yolo(shape["points"], img_w, img_h, cls_id))
    return ("\n".join(lines) + "\n", (img_w, img_h)) if lines else None


def _prepare_task(task: str, img_dir: Path, out_root: Path, val_ratio: float, seed: int) -> None:
    src_imgs = sorted(img_dir.glob("*.jpg"))
    if not src_imgs:
        raise FileNotFoundError(f"No images found in {img_dir}")

    labels: dict[Path, str] = {}
    for img_path in src_imgs:
        json_path = img_path.with_suffix(".json")
        if json_path.exists():
            converted = _convert_json(json_path, task)
            if converted is not None:
                labels[img_path] = converted[0]
                continue
        legacy = img_dir.parent / "labels" / (img_path.stem + ".txt")
        if legacy.exists():
            labels[img_path] = legacy.read_text(encoding="utf-8")
        else:
            print(f"warning: {img_path.name} has no available {task} annotations, skipping")
    src_imgs = [p for p in src_imgs if p in labels]

    random.seed(seed)
    random.shuffle(src_imgs)
    n_val = max(1, int(len(src_imgs) * val_ratio))
    splits = {"train": src_imgs[n_val:], "val": src_imgs[:n_val]}

    for split, files in splits.items():
        out_img = out_root / task / "images" / split
        out_lbl = out_root / task / "labels" / split
        out_img.mkdir(parents=True, exist_ok=True)
        out_lbl.mkdir(parents=True, exist_ok=True)
        for img in files:
            shutil.copy2(img, out_img / img.name)
            (out_lbl / (img.stem + ".txt")).write_text(labels[img], encoding="utf-8")

    names = DETECT_NAMES if task == "detect" else OBB_NAMES
    yaml_path = out_root / f"{task}.yaml"
    yaml_path.write_text(
        f"# {task} dataset (converted from LabelMe JSON)\n"
        f"path: {yaml_path.parent.resolve().as_posix()}\n"
        f"train: {task}/images/train\n"
        f"val: {task}/images/val\n"
        f"nc: {len(names)}\n"
        f"names: {names}\n",
        encoding="utf-8",
    )
    print(f"{task}: {{'train': {len(splits['train'])}, 'val': {len(splits['val'])}}} classes={names} -> {yaml_path}")


def run_prepare(args: argparse.Namespace) -> None:
    dataset_root = Path(args.dataset)
    out_root = Path(args.output)
    _prepare_task("detect", dataset_root / "full" / "clock", out_root, val_ratio=0.2, seed=42)
    _prepare_task("obb", dataset_root / "crops" / "clock", out_root, val_ratio=0.2, seed=42)


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def _detect_line(x: float, y: float, w: float, h: float, img_w: int, img_h: int, cls: int = 0) -> str | None:
    if w <= 1 or h <= 1:
        return None
    return (f"{cls} {_clamp((x + w / 2) / img_w):.6f} {_clamp((y + h / 2) / img_h):.6f} "
            f"{_clamp(w / img_w):.6f} {_clamp(h / img_h):.6f}")


def _obb_line(obb8: list[float], img_w: int, img_h: int, cls: int) -> str:
    coords = []
    for i in range(0, 8, 2):
        coords += [f"{_clamp(obb8[i] / img_w):.6f}", f"{_clamp(obb8[i + 1] / img_h):.6f}"]
    return f"{cls} " + " ".join(coords)


def _primary_scale(instrument: dict) -> dict | None:
    channel = primary_channel(instrument)
    if channel is None:
        return None
    scale_id = channel.get("scale_id")
    return next((scale for scale in instrument.get("scales") or [] if scale.get("scale_id") == scale_id), None)


def _export_channels(instrument: dict) -> list[dict]:
    selected = {}
    for channel in instrument.get("channels") or []:
        region_id = channel.get("region_id")
        if region_id not in selected or channel.get("is_primary"):
            selected[region_id] = channel
    return list(selected.values())


def _liquid_indicator(instrument: dict) -> dict | None:
    return next((item for item in instrument.get("indicators") or [] if item.get("kind") == "liquid_column"), None)


def _unit_texts(instrument: dict) -> list[dict]:
    return [channel["unit_text"] for channel in instrument.get("channels") or []
            if isinstance(channel.get("unit_text"), dict)]


def _keypoints(instrument: dict, channel: dict | None = None) -> dict:
    channel = channel or primary_channel(instrument)
    if channel is None:
        raise ValueError("analog instrument needs a channel")
    region = region_for_channel(instrument, channel) or {}
    geometry = region.get("geometry") or {}
    scale = scale_for_channel(instrument, channel)
    pointer = indicator_for_channel(instrument, channel)
    if scale is None or pointer is None:
        raise ValueError("analog channel needs a scale and pointer")
    return {
        "center": geometry["center"],
        "pointer_tip": pointer["tip_kp"],
        "pointer_tail": pointer["tail_kp"],
        "arc_start": scale["start_kp"],
        "arc_end": scale["end_kp"],
        "dial_top": geometry["dial_top"],
        "dial_right": geometry["dial_right"],
        "visibility": [1] * 7,
    }


def _detect_labels(annotation: dict) -> list[str]:
    img_w, img_h = annotation["width"], annotation["height"]
    lines = []
    for gauge in annotation["instruments"]:
        x, y, w, h = gauge["bbox_2d"]
        line = _detect_line(x, y, w, h, img_w, img_h)
        if line:
            lines.append(line)
    return lines


def _router_labels(annotation: dict) -> list[str]:
    """Multi-class boxes used to train the gauge-type router."""
    img_w, img_h = annotation["width"], annotation["height"]
    lines = []
    for gauge in annotation["instruments"]:
        cls = ROUTER_CLASS.get(gauge.get("reading_method"))
        if cls is None:
            continue
        x, y, w, h = gauge["bbox_2d"]
        line = _detect_line(x, y, w, h, img_w, img_h, cls)
        if line:
            lines.append(line)
    return lines


def _screen_pose_labels(annotation: dict) -> list[str]:
    """Four screen corners for each digital display in full-frame coordinates."""
    img_w, img_h = annotation["width"], annotation["height"]
    lines = []
    for instrument in annotation["instruments"]:
        if instrument.get("reading_method") != "digital_display":
            continue
        for channel in instrument.get("channels") or []:
            indicator = indicator_for_channel(instrument, channel)
            quad = (indicator or {}).get("display_quad") or []
            if len(quad) != 4:
                continue
            region = region_for_channel(instrument, channel) or {}
            bbox = instrument["bbox_2d"]
            if len(instrument.get("regions") or []) > 1:
                bbox = region.get("bbox_2d") or bbox
            head = _detect_line(*bbox, img_w, img_h)
            if head is None:
                continue
            parts = [head]
            for px, py in quad:
                parts.append(f"{_clamp(float(px) / img_w):.6f} {_clamp(float(py) / img_h):.6f} 1")
            lines.append(" ".join(parts))
    return lines

def _thermo_pose_labels(annotation: dict) -> list[str]:
    """Column top and linear-scale endpoints in full-frame coordinates."""
    img_w, img_h = annotation["width"], annotation["height"]
    lines = []
    for instrument in annotation["instruments"]:
        if instrument.get("reading_method") != "liquid_column":
            continue
        indicator = _liquid_indicator(instrument)
        scale = _primary_scale(instrument) or {}
        points = [(indicator or {}).get("column_top"), scale.get("scale_min_pt"), scale.get("scale_max_pt")]
        if any(not point for point in points):
            continue
        head = _detect_line(*instrument["bbox_2d"], img_w, img_h)
        if head is None:
            continue
        parts = [head]
        for px, py in points:
            parts.append(f"{_clamp(float(px) / img_w):.6f} {_clamp(float(py) / img_h):.6f} 1")
        lines.append(" ".join(parts))
    return lines

def _is_analog(gauge: dict) -> bool:
    return gauge.get("reading_method") == "analog_pointer"


def _progress(items, **kwargs):
    from tqdm import tqdm

    return tqdm(items, **kwargs)


def _pose_labels(annotation: dict) -> list[str]:
    img_w, img_h = annotation["width"], annotation["height"]
    lines = []
    for gauge in annotation["instruments"]:
        if not _is_analog(gauge):
            continue
        for channel in _export_channels(gauge):
            region = region_for_channel(gauge, channel) or {}
            x, y, w, h = region.get("bbox_2d") or gauge["bbox_2d"]
            head = _detect_line(x, y, w, h, img_w, img_h)
            if head is None:
                continue
            keypoints = _keypoints(gauge, channel)
            visibility = keypoints.get("visibility", [1] * len(KEYPOINT_ORDER))
            parts = [head]
            for index, name in enumerate(KEYPOINT_ORDER):
                kx, ky = keypoints[name]
                parts.append(f"{_clamp(kx / img_w):.6f} {_clamp(ky / img_h):.6f} {int(visibility[index])}")
            lines.append(" ".join(parts))
    return lines


def _text_labels(annotation: dict) -> list[str]:
    img_w, img_h = annotation["width"], annotation["height"]
    lines = []
    for instrument in annotation["instruments"]:
        if not _is_analog(instrument):
            continue
        for scale in instrument["scales"]:
            for label in scale["labels"]:
                x1, y1, x2, y2 = label["bbox"]
                line = _detect_line(x1, y1, x2 - x1, y2 - y1, img_w, img_h)
                if line:
                    lines.append(line)
        for unit in _unit_texts(instrument):
            x1, y1, x2, y2 = unit["bbox"]
            line = _detect_line(x1, y1, x2 - x1, y2 - y1, img_w, img_h)
            if line:
                lines.append(line)
    return lines

def _obb_labels(annotation: dict) -> list[str]:
    img_w, img_h = annotation["width"], annotation["height"]
    lines = []
    for gauge in annotation["instruments"]:
        if not _is_analog(gauge):
            continue
        for channel in _export_channels(gauge):
            lines.extend(_gauge_obb_labels(gauge, 0.0, 0.0, img_w, img_h, channel))
    return lines


def _shift_obb(obb8: list[float], offset_x: float, offset_y: float) -> list[float]:
    return [value - offset_x if index % 2 == 0 else value - offset_y
            for index, value in enumerate(obb8)]


def _center_obb(gauge: dict, offset_x: float, offset_y: float, channel: dict | None = None) -> list[float]:
    channel = channel or primary_channel(gauge)
    region = region_for_channel(gauge, channel) or {}
    geometry = region.get("geometry") or {}
    cx, cy = geometry["center"]
    radius = max(4.0, geometry["radius"] * 0.05)
    cx, cy = cx - offset_x, cy - offset_y
    return [cx - radius, cy - radius, cx + radius, cy - radius,
            cx + radius, cy + radius, cx - radius, cy + radius]

def _point_inside(x: float, y: float, width: float, height: float, margin: float = 4.0) -> bool:
    return -margin <= x <= width + margin and -margin <= y <= height + margin


def _gauge_obb_labels(gauge: dict, offset_x: float, offset_y: float,
                     width: float, height: float, channel: dict | None = None) -> list[str]:
    lines = []
    channel = channel or primary_channel(gauge)
    scale = scale_for_channel(gauge, channel) if channel is not None else None
    for tick in (scale or {}).get("ticks") or []:
        obb8 = _shift_obb(tick["obb8"], offset_x, offset_y)
        cx = sum(obb8[0::2]) / 4.0
        cy = sum(obb8[1::2]) / 4.0
        if _point_inside(cx, cy, width, height):
            lines.append(_obb_line(obb8, width, height, 0))
    pointer = indicator_for_channel(gauge, channel) if channel is not None else None
    if pointer is not None:
        obb8 = _shift_obb(pointer["obb8"], offset_x, offset_y)
        cx = sum(obb8[0::2]) / 4.0
        cy = sum(obb8[1::2]) / 4.0
        if _point_inside(cx, cy, width, height):
            lines.append(_obb_line(obb8, width, height, 2))
    lines.append(_obb_line(_center_obb(gauge, offset_x, offset_y, channel), width, height, 1))
    return lines

def _gauge_pose_line(gauge: dict, offset_x: float, offset_y: float,
                     width: float, height: float, channel: dict | None = None) -> str | None:
    channel = channel or primary_channel(gauge)
    region = region_for_channel(gauge, channel) or {}
    x, y, w, h = region.get("bbox_2d") or gauge["bbox_2d"]
    head = _detect_line(x - offset_x, y - offset_y, w, h, width, height)
    if head is None:
        return None
    keypoints = _keypoints(gauge, channel)
    visibility = keypoints.get("visibility", [1] * len(KEYPOINT_ORDER))
    parts = [head]
    for index, name in enumerate(KEYPOINT_ORDER):
        kx, ky = keypoints[name]
        parts.append(f"{_clamp((kx - offset_x) / width):.6f} "
                     f"{_clamp((ky - offset_y) / height):.6f} {int(visibility[index])}")
    return " ".join(parts)


def _gauge_text_labels(gauge: dict, offset_x: float, offset_y: float,
                      width: float, height: float, channel: dict | None = None) -> list[str]:
    channel = channel or primary_channel(gauge)
    if len(gauge.get("regions") or []) <= 1:
        boxes = []
        for scale in gauge["scales"]:
            boxes.extend(label["bbox"] for label in scale["labels"])
        boxes.extend(unit["bbox"] for unit in _unit_texts(gauge))
    else:
        scale = scale_for_channel(gauge, channel) if channel is not None else None
        boxes = [label["bbox"] for label in (scale or {}).get("labels") or []]
        unit_text = (channel or {}).get("unit_text")
        if isinstance(unit_text, dict):
            boxes.append(unit_text["bbox"])
    lines = []
    for x1, y1, x2, y2 in boxes:
        cx, cy = (x1 + x2) / 2.0 - offset_x, (y1 + y2) / 2.0 - offset_y
        if not _point_inside(cx, cy, width, height):
            continue
        line = _detect_line(x1 - offset_x, y1 - offset_y, x2 - x1, y2 - y1, width, height)
        if line:
            lines.append(line)
    return lines

def _crop_rect(annotation: dict, gauge: dict, margin: float,
               bbox: list[float] | None = None) -> tuple[int, int, int, int] | None:
    img_w, img_h = annotation["width"], annotation["height"]
    x, y, w, h = bbox or gauge["bbox_2d"]
    pad_x, pad_y = w * margin, h * margin
    x0 = max(0, int(round(x - pad_x)))
    y0 = max(0, int(round(y - pad_y)))
    x1 = min(int(img_w), int(round(x + w + pad_x)))
    y1 = min(int(img_h), int(round(y + h + pad_y)))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return x0, y0, x1 - x0, y1 - y0


LABEL_BUILDERS = {
    "detect": _detect_labels,
    "pose": _pose_labels,
    "obb": _obb_labels,
    "text": _text_labels,
    "router": _router_labels,
    "screen": _screen_pose_labels,
    "thermo_pose": _thermo_pose_labels,
}


def _scene_roots(source: Path) -> list[Path]:
    if not source.is_dir():
        raise FileNotFoundError(f"dataset root not found: {source}")
    roots = []
    if (source / "annotations").is_dir():
        roots.append(source)
    roots.extend(sorted(path for path in source.iterdir() if (path / "annotations").is_dir()))
    if not roots:
        raise FileNotFoundError(f"annotations directory not found under: {source}")
    return roots


def _load_scenes(source: Path, limit: int | None) -> list[dict]:
    scenes = []
    for root in _scene_roots(source):
        for path in sorted((root / "annotations").glob("*.json")):
            annotation = json.loads(path.read_text(encoding="utf-8"))
            image = root / "images" / annotation["file_name"]
            if not image.is_file():
                raise FileNotFoundError(f"image not found: {image}")
            scenes.append({"annotation": annotation, "image": image, "split": annotation["split"]})
            if limit is not None and len(scenes) >= limit:
                return scenes
    return scenes


def _write_data_yaml(
    path: Path,
    task_dir: Path,
    names: list[str],
    kpt_shape: list[int] | None = None,
    flip_idx: list[int] | None = None,
) -> None:
    lines = [
        f"path: {task_dir.resolve().as_posix()}",
        "train: images/train",
        "val: images/val",
    ]
    if kpt_shape:
        lines.append(f"kpt_shape: {kpt_shape}")
        if flip_idx:
            lines.append(f"flip_idx: {flip_idx}")
    lines.append("names:")
    lines += [f"  {index}: {name}" for index, name in enumerate(names)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _export_yolo(scenes: list[dict], out_root: Path, task: str, *,
                 crop_margin: float = 0.02, full_frame: bool = False,
                 negative_dirs: tuple[Path, ...] = ()) -> dict:
    task_dir = out_root / task
    splits = {scene["split"] for scene in scenes} | {"train", "val"}
    for split in splits:
        (task_dir / "images" / split).mkdir(parents=True, exist_ok=True)
        (task_dir / "labels" / split).mkdir(parents=True, exist_ok=True)
    crop_domain = task in ("obb", "pose", "text") and not full_frame
    counts = {split: 0 for split in splits}
    objects = 0
    bar = _progress(scenes, desc=task, unit="scene")
    for scene in bar:
        annotation = scene["annotation"]
        split = scene["split"]
        gauges = annotation.get("instruments") or []
        if crop_domain:
            from gauge_dataset.imageio import imread_unicode, imwrite_unicode

            if not gauges:
                continue
            image = imread_unicode(scene["image"])
            if image is None:
                raise FileNotFoundError(f"failed to read image: {scene['image']}")
            for gauge in gauges:
                if not _is_analog(gauge):
                    continue
                for channel in _export_channels(gauge):
                    region = region_for_channel(gauge, channel) or {}
                    rect = _crop_rect(annotation, gauge, crop_margin, region.get("bbox_2d"))
                    if rect is None:
                        continue
                    x0, y0, width, height = rect
                    crop = image[y0:y0 + height, x0:x0 + width]
                    if crop.size == 0:
                        continue
                    stem = f"{scene['annotation']['scene_id']}_g{gauge['instrument_id']}"
                    if len(gauge.get("regions") or []) > 1:
                        region_slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(channel["region_id"]))
                        stem = f"{stem}_{region_slug}"
                    imwrite_unicode(task_dir / "images" / split / f"{stem}.jpg", crop)
                    if task == "obb":
                        lines = _gauge_obb_labels(gauge, x0, y0, width, height, channel)
                    elif task == "pose":
                        line = _gauge_pose_line(gauge, x0, y0, width, height, channel)
                        lines = [line] if line else []
                    else:
                        lines = _gauge_text_labels(gauge, x0, y0, width, height, channel)
                    (task_dir / "labels" / split / f"{stem}.txt").write_text(
                        ("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
                    counts[split] += 1
                    objects += len(lines)
            bar.set_postfix(objects=objects)
            continue

        stem = scene["image"].stem
        image = task_dir / "images" / split / scene["image"].name
        if not image.exists():
            os.link(scene["image"], image)
        lines = LABEL_BUILDERS[task](annotation)
        (task_dir / "labels" / split / f"{stem}.txt").write_text(
            ("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
        counts[split] += 1
        objects += len(lines)
        bar.set_postfix(objects=objects)
    kpt_shape, flip_idx = KPT_SHAPES.get(task, (None, None))
    _write_data_yaml(
        out_root / f"{task}.yaml", task_dir, TASK_NAMES[task],
        kpt_shape=kpt_shape, flip_idx=flip_idx,
    )
    if task == "detect" and negative_dirs:
        for source in negative_dirs:
            source = Path(source)
            if not (source / "annotations").is_dir():
                print(f"[warn] negative source has no annotations: {source}")
                continue
            prefix = source.name
            for scene in _load_scenes(source, None):
                split = scene["split"]
                image = scene["image"]
                if not image.is_file():
                    continue
                dest = task_dir / "images" / split / f"{prefix}_{image.name}"
                if not dest.exists():
                    try:
                        os.link(image, dest)
                    except OSError:
                        shutil.copy2(image, dest)
                (task_dir / "labels" / split / f"{prefix}_{image.stem}.txt").write_text(
                    "", encoding="utf-8")
                counts[split] = counts.get(split, 0) + 1
        print(f"detect negatives: {len(negative_dirs)} source dir(s)")
    print(f"{task}: domain={'crop' if crop_domain else 'full'} "
          f"scenes={counts.get('train', 0)}/{counts.get('val', 0)}/{counts.get('ood', 0)} "
          f"objects={objects}")
    return counts


def _crnn_samples(annotation: dict) -> list[tuple[list[float], str]]:
    """Return text strips for analog scales/units and digital display values."""
    samples = []
    for instrument in annotation.get("instruments") or []:
        method = instrument.get("reading_method")
        if method == "digital_display":
            for channel in instrument.get("channels") or []:
                indicator = indicator_for_channel(instrument, channel) or {}
                text = str(indicator.get("display_text", "")).replace(" ", "")
                quad = indicator.get("display_quad") or []
                if NUMERIC_RE.match(text) and len(quad) == 4:
                    xs = [float(point[0]) for point in quad]
                    ys = [float(point[1]) for point in quad]
                    samples.append(([min(xs), min(ys), max(xs), max(ys)], text))
                unit_text = channel.get("unit_text")
                if isinstance(unit_text, dict) and unit_text.get("content"):
                    samples.append((unit_text["bbox"], str(unit_text["content"])))
            continue
        if not _is_analog(instrument):
            continue
        for scale in instrument.get("scales") or []:
            for label in scale.get("labels") or []:
                content = str(label.get("content", "")).strip()
                if content and NUMERIC_RE.match(content):
                    samples.append((label["bbox"], content))
        for unit in _unit_texts(instrument):
            content = str(unit.get("content", "")).strip()
            if content:
                samples.append((unit["bbox"], content))
    return samples

def _export_crnn(scenes: list[dict], out: Path, height: int, width: int) -> dict:
    import cv2
    from tqdm import tqdm

    from gauge_dataset.imageio import fit_strip, imread_unicode, imwrite_unicode

    splits = {scene["split"] for scene in scenes} | {"train", "val"}
    for split in splits:
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / f"{split}.txt").parent.mkdir(parents=True, exist_ok=True)
    rows = {split: [] for split in splits}
    counts = {split: 0 for split in splits}
    bar = tqdm(scenes, desc="crnn", unit="scene")
    for scene in bar:
        annotation = scene["annotation"]
        split = scene["split"]
        image = imread_unicode(scene["image"])
        if image is None:
            raise FileNotFoundError(f"failed to read image: {scene['image']}")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        img_h, img_w = gray.shape[:2]
        for sample_index, (bbox, content) in enumerate(_crnn_samples(annotation)):
            x1, y1, x2, y2 = bbox
            pad = max(1, int(round((y2 - y1) * 0.12)))
            x1, y1 = max(0, int(x1) - pad), max(0, int(y1) - pad)
            x2, y2 = min(img_w, int(x2) + pad), min(img_h, int(y2) + pad)
            if x2 - x1 < 3 or y2 - y1 < 3:
                continue
            strip = fit_strip(gray[y1:y2, x1:x2], height, width)
            name = f"{annotation['scene_id']}_s{sample_index}.png"
            imwrite_unicode(out / "images" / split / name, strip)
            rows[split].append(f"images/{split}/{name}\t{content}")
            counts[split] += 1
        bar.set_postfix(strips=sum(counts.values()))
    for split, items in rows.items():
        if items:
            (out / "labels" / f"{split}.txt").write_text("\n".join(items) + "\n", encoding="utf-8")
    (out / "charset.txt").write_text(CRNN_CHARSET + "\n", encoding="utf-8")
    (out / "meta.json").write_text(
        json.dumps({"strips": counts, "charset": CRNN_CHARSET,
                    "height": height, "width": width,
                    "roles": ["value", "unit"]}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"crnn: strips={counts.get('train', 0)}/{counts.get('val', 0)}/{counts.get('ood', 0)}")
    return counts


def export_labels(source: str | Path = "dataset/raw/synth",
                  out_root: str | Path = EXPORT_ROOT, crop_margin: float = 0.02,
                  full_frame: bool = False, limit: int | None = None,
                  crnn_height: int = 32, crnn_width: int = 128,
                  negative_dirs: tuple[str, ...] | list[str] | None = None) -> None:
    """Export every supported label format from the synthetic dataset."""
    out_root = Path(out_root)
    scenes = _load_scenes(Path(source), limit)
    negative_paths = tuple(Path(item) for item in (negative_dirs or ()))
    print(f"scenes={len(scenes)} source={source} out_root={out_root}")
    for fmt in EXPORT_FORMATS:
        target = out_root / fmt
        if target.exists():
            shutil.rmtree(target)
        if fmt == "crnn":
            _export_crnn(scenes, target, crnn_height, crnn_width)
        else:
            _export_yolo(scenes, out_root, fmt,
                         crop_margin=crop_margin, full_frame=full_frame,
                         negative_dirs=negative_paths)
    print(f"datasets -> {out_root.resolve()}")


def run_export_labels(args: argparse.Namespace) -> None:
    export_labels(args.source, out_root=args.output,
                  crop_margin=0.02, full_frame=False, limit=None,
                  crnn_height=32, crnn_width=128, negative_dirs=args.negative_dirs)


def _link_or_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"duplicate merged file: {target}")
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def merge_router(sources: list[str | Path], out_root: str | Path = "dataset/export/router-all",
                 overwrite: bool = False) -> Path:
    """Merge per-dataset router exports into one three-class YOLO dataset."""
    out = Path(out_root)
    if out.exists() and any(out.iterdir()):
        if not overwrite:
            raise FileExistsError(f"output is not empty: {out}; pass --overwrite")
        shutil.rmtree(out)
    paths = [Path(source) for source in sources]
    if not paths:
        raise ValueError("merge_router requires at least one source")
    for split in ("train", "val", "ood"):
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)
    for source in paths:
        if not (source / "images").is_dir() or not (source / "labels").is_dir():
            raise FileNotFoundError(f"not a router dataset: {source}")
        for split in ("train", "val", "ood"):
            image_dir = source / "images" / split
            label_dir = source / "labels" / split
            if not image_dir.is_dir():
                continue
            for image in sorted(image_dir.iterdir()):
                if not image.is_file():
                    continue
                label = label_dir / f"{image.stem}.txt"
                if not label.is_file():
                    raise FileNotFoundError(f"missing router label: {label}")
                for line in label.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    class_id = int(line.split()[0])
                    if class_id not in ROUTER_CLASS.values():
                        raise ValueError(f"invalid router class {class_id} in {label}")
                _link_or_copy(image, out / "images" / split / image.name)
                _link_or_copy(label, out / "labels" / split / label.name)
    _write_data_yaml(out / "router.yaml", out, ROUTER_NAMES)
    print(f"router: {len(paths)} source(s) -> {out.resolve()}")
    return out / "router.yaml"


def run_merge_router(args: argparse.Namespace) -> None:
    sources = args.source
    if not sources:
        sources = [
            f"dataset/export/{name}/router"
            for name in ("gauge", "digital", "thermometer", "multi")
        ]
    merge_router(sources, out_root=args.output, overwrite=args.overwrite)


_UNIT_SLUGS = {
    "μV": "uV", "μA": "uA", "μΩ": "uOhm", "μH": "uH", "μF": "uF",
    "Ω": "Ohm", "mΩ": "mOhm", "°C": "degC", "°F": "degF",
}


def _class_slug(text: str) -> str:
    text = str(text)
    if text in _UNIT_SLUGS:
        return _UNIT_SLUGS[text]
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "unknown"


def _range_key(gauge: dict) -> tuple[str, dict]:
    scale = _primary_scale(gauge) or {}
    value_range = scale.get("range") or {"min": scale.get("value_start"), "max": scale.get("value_end")}
    vmin = float(value_range["min"])
    vmax = float(value_range["max"])
    slug = f"range_{vmin:g}_{vmax:g}".replace("-", "m").replace(".", "p")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", slug)
    channel = primary_channel(gauge) or {}
    return slug, {"min": vmin, "max": vmax, "unit": channel.get("unit") or "°C"}

def _expand_bbox(bbox, width: int, height: int, margin: float) -> tuple[int, int, int, int] | None:
    x1, y1, x2, y2 = (float(value) for value in bbox)
    pad = max(x2 - x1, y2 - y1) * float(margin)
    x1, y1 = max(0, int(round(x1 - pad))), max(0, int(round(y1 - pad)))
    x2, y2 = min(width, int(round(x2 + pad))), min(height, int(round(y2 + pad)))
    if x2 - x1 < 8 or y2 - y1 < 8:
        return None
    return x1, y1, x2, y2


def _classification_bbox(instrument: dict, task: str) -> list[float] | None:
    """Both unit and range classifiers train on the same whole-instrument domain used at inference."""
    if task not in CLS_TASKS:
        raise ValueError(f"unknown classification task: {task}")
    return instrument.get("bbox_2d")


def export_classify(task: str, source: str | Path, out_root: str | Path,
                    margin: float = 0.6) -> dict:
    if task not in CLS_TASKS:
        raise ValueError(f"unknown classification task: {task}")
    from gauge_dataset.imageio import imread_unicode, imwrite_unicode

    out = Path(out_root)
    if out.exists():
        shutil.rmtree(out)
    scenes = _load_scenes(Path(source), None)
    classes = {}
    counts = {}
    for scene in scenes:
        annotation = scene["annotation"]
        split = scene["split"]
        image = imread_unicode(scene["image"])
        if image is None:
            raise FileNotFoundError(f"failed to read image: {scene['image']}")
        height, width = image.shape[:2]
        for instrument in annotation.get("instruments") or []:
            method = instrument.get("reading_method")
            channel = primary_channel(instrument) or {}
            if task == "unit":
                if method != "digital_display" or not channel.get("unit"):
                    continue
                slug = _class_slug(channel["unit"])
                classes[slug] = {"unit": channel["unit"]}
            else:
                if method != "liquid_column":
                    continue
                slug, metadata = _range_key(instrument)
                classes[slug] = metadata
            bbox = _classification_bbox(instrument, task)
            if not bbox:
                continue
            x, y, w, h = (float(value) for value in bbox)
            rect = _expand_bbox([x, y, x + w, y + h], width, height, margin)
            if rect is None:
                continue
            x1, y1, x2, y2 = rect
            crop = image[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            target = out / split / slug / f"{annotation['scene_id']}_g{instrument['instrument_id']}.jpg"
            target.parent.mkdir(parents=True, exist_ok=True)
            imwrite_unicode(target, crop)
            counts[slug] = counts.get(slug, 0) + 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "classes.json").write_text(
        json.dumps({"task": task, "classes": classes, "counts": counts}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"{task}: classes={len(classes)} counts={counts} -> {out.resolve()}")
    return {"classes": classes, "counts": counts}

def run_export_classify(args: argparse.Namespace) -> None:
    export_classify(args.task, args.source, args.output, margin=args.margin)
