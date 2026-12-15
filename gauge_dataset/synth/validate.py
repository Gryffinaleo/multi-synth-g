"""Validate canonical synthetic annotations without importing Blender.

Run with the host Python::

    python main.py validate --dataset dataset/raw/synth
"""
from __future__ import annotations

import argparse
import json
import math
import re
import struct
from pathlib import Path

from tqdm import tqdm

from gauge_dataset.schema import SCHEMA_VERSION, validate_instrument

NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _point(value) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(_number(item) for item in value)


def _obb8(value) -> bool:
    return isinstance(value, list) and len(value) == 8 and all(_number(item) for item in value)


def _bbox(value) -> bool:
    return (isinstance(value, list) and len(value) == 4 and all(_number(item) for item in value)
            and value[2] > value[0] and value[3] > value[1])


def jpeg_size(path: Path) -> tuple[int, int] | None:
    data = path.read_bytes()
    if data[:2] != b"\xff\xd8":
        return None
    offset = 2
    while offset + 9 < len(data):
        if data[offset] != 0xFF:
            offset += 1
            continue
        marker = data[offset + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            offset += 2
            continue
        segment_length = int.from_bytes(data[offset + 2:offset + 4], "big")
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            height, width = struct.unpack(">HH", data[offset + 5:offset + 9])
            return int(width), int(height)
        offset += 2 + segment_length
    return None


def _validate_regions(instrument: dict, errors: list[str]) -> None:
    for region in instrument.get("regions") or []:
        region_id = region.get("region_id")
        bbox = region.get("bbox_2d")
        if not (isinstance(bbox, list) and len(bbox) == 4 and all(_number(value) for value in bbox)
                and bbox[2] > 0 and bbox[3] > 0):
            errors.append(f"{region_id}.bbox_2d must be [x, y, w, h] with positive size")
        polygon = region.get("polygon")
        if not (isinstance(polygon, list) and len(polygon) >= 3 and all(_point(point) for point in polygon)):
            errors.append(f"{region_id}.polygon must contain at least three points")
        homo = region.get("homo_region")
        valid = (isinstance(homo, list) and len(homo) == 3
                 and all(isinstance(row, list) and len(row) == 3 and all(_number(v) for v in row) for row in homo))
        if not valid:
            errors.append(f"{region_id}.homo_region must be a 3x3 numeric matrix")
            continue
        determinant = (
            homo[0][0] * (homo[1][1] * homo[2][2] - homo[1][2] * homo[2][1])
            - homo[0][1] * (homo[1][0] * homo[2][2] - homo[1][2] * homo[2][0])
            + homo[0][2] * (homo[1][0] * homo[2][1] - homo[1][1] * homo[2][0])
        )
        if abs(determinant) <= 1e-12:
            errors.append(f"{region_id}.homo_region must be invertible")


def _validate_geometry(instrument: dict, errors: list[str]) -> None:
    for region in instrument.get("regions") or []:
        geometry = region.get("geometry") or {}
        region_id = region.get("region_id")
        if not _point(geometry.get("center")):
            errors.append(f"{region_id}.geometry.center must be [x, y]")
        if not (_number(geometry.get("radius")) and geometry["radius"] > 0):
            errors.append(f"{region_id}.geometry.radius must be positive")
        ellipse = geometry.get("ellipse") or {}
        if not (_number(ellipse.get("a")) and _number(ellipse.get("b"))
                and ellipse["a"] >= ellipse["b"] > 0 and _number(ellipse.get("theta_deg"))):
            errors.append(f"{region_id}.geometry.ellipse needs a >= b > 0 and numeric theta_deg")
    for scale in instrument.get("scales") or []:
        scale_id = scale.get("scale_id")
        span = scale.get("span_deg")
        if not (_number(span) and 60.0 <= float(span) <= 360.0):
            errors.append(f"{scale_id}.span_deg out of range")
        if not _point(scale.get("start_kp")) or not _point(scale.get("end_kp")):
            errors.append(f"{scale_id} needs start_kp/end_kp")
        for tick in scale.get("ticks") or []:
            if not _obb8(tick.get("obb8")) or not _point(tick.get("kp")):
                errors.append(f"{scale_id}.ticks[{tick.get('index')}] has invalid geometry")
        for label in scale.get("labels") or []:
            if not NUMBER_RE.match(str(label.get("content", ""))):
                errors.append(f"{scale_id} label content must be numeric")
            if not _bbox(label.get("bbox")):
                errors.append(f"{scale_id} label bbox is invalid")
            if not _number(label.get("value")):
                errors.append(f"{scale_id} label value must be numeric")
    for indicator in instrument.get("indicators") or []:
        if not _obb8(indicator.get("obb8")):
            errors.append(f"{indicator.get('indicator_id')}.obb8 is invalid")
        if not _point(indicator.get("tip_kp")) or not _point(indicator.get("tail_kp")):
            errors.append(f"{indicator.get('indicator_id')} needs tip_kp/tail_kp")


def _validate_digital(instrument: dict, errors: list[str]) -> None:
    for indicator in instrument.get("indicators") or []:
        quad = indicator.get("display_quad")
        if not (isinstance(quad, list) and len(quad) == 4 and all(_point(point) for point in quad)):
            errors.append(f"{indicator.get('indicator_id')}.display_quad must contain four points")
        if indicator.get("screen_mode") not in {"lcd", "led"}:
            errors.append(f"{indicator.get('indicator_id')}.screen_mode must be lcd or led")
        text = indicator.get("display_text")
        if not isinstance(text, str) or not 0 < len(text) <= 10:
            errors.append(f"{indicator.get('indicator_id')}.display_text must contain 1..10 characters")
        status = indicator.get("status")
        if status not in {"normal", "overload", "blank"}:
            errors.append(f"{indicator.get('indicator_id')}.status must be normal, overload or blank")
        elif status == "normal" and (not str(text).strip() or indicator.get("overload")):
            errors.append(f"{indicator.get('indicator_id')} normal display has inconsistent status")
        elif status == "overload" and not indicator.get("overload"):
            errors.append(f"{indicator.get('indicator_id')} overload status requires overload=true")
        elif status == "blank" and str(text).strip():
            errors.append(f"{indicator.get('indicator_id')} blank status requires blank display_text")
        boxes = indicator.get("char_boxes")
        if not isinstance(boxes, list):
            errors.append(f"{indicator.get('indicator_id')}.char_boxes must be a list")
            continue
        if any(not _bbox(item.get("bbox")) for item in boxes):
            errors.append(f"{indicator.get('indicator_id')}.char_boxes contains an invalid bbox")
        joined = "".join(str(item.get("ch", "")) for item in boxes)
        if text and joined != text.replace(" ", ""):
            errors.append(f"{indicator.get('indicator_id')}.char_boxes do not spell display_text")


def _validate_liquid(instrument: dict, errors: list[str]) -> None:
    for scale in instrument.get("scales") or []:
        if scale.get("geometry_type") != "line":
            errors.append("liquid scale geometry_type must be line")
        if not _point(scale.get("scale_min_pt")) or not _point(scale.get("scale_max_pt")):
            errors.append("liquid scale needs scale_min_pt/scale_max_pt")
    for indicator in instrument.get("indicators") or []:
        if not _point(indicator.get("column_top")):
            errors.append("liquid indicator needs column_top")
        axis = indicator.get("tube_axis")
        if not (isinstance(axis, list) and len(axis) == 2 and all(_point(point) for point in axis)):
            errors.append("liquid indicator tube_axis must contain two points")


def validate_annotation(record: dict, image_path: Path) -> list[str]:
    errors: list[str] = []
    if record.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version must be {SCHEMA_VERSION}")
    for field in ("scene_id", "split", "source", "variant", "seed", "git_commit"):
        if field not in record:
            errors.append(f"missing scene field {field!r}")
    if record.get("split") not in {"train", "val", "ood"}:
        errors.append("split must be train|val|ood")
    width, height = record.get("width"), record.get("height")
    if not (_number(width) and _number(height) and width > 0 and height > 0):
        errors.append("width and height must be positive")
    instruments = record.get("instruments")
    if not isinstance(instruments, list):
        return errors + ["instruments must be a list"]
    if not instruments and record.get("source") != "synth-negative":
        errors.append("instruments must be non-empty except for synth-negative scenes")
    for index, instrument in enumerate(instruments):
        errors.extend(f"instruments[{index}].{error}" for error in validate_instrument(instrument))
        _validate_regions(instrument, errors)
        if instrument.get("reading_method") == "analog_pointer":
            _validate_geometry(instrument, errors)
        elif instrument.get("reading_method") == "digital_display":
            _validate_digital(instrument, errors)
        elif instrument.get("reading_method") == "liquid_column":
            _validate_liquid(instrument, errors)
    declared = record.get("reading_methods")
    actual = sorted({instrument.get("reading_method") for instrument in instruments})
    if declared is not None and sorted(declared) != actual:
        errors.append("reading_methods disagree with instruments")

    if not image_path.exists():
        errors.append(f"image missing: {image_path}")
    else:
        size = jpeg_size(image_path)
        if size is None:
            errors.append(f"image is not a readable JPEG: {image_path}")
        elif _number(width) and _number(height) and size != (int(width), int(height)):
            errors.append(f"image size {size} != annotation size {(int(width), int(height))}")
    return errors


def validate_dataset(dataset_dir: Path, *, report: Path | None = None) -> dict:
    annotations_dir = dataset_dir / "annotations"
    if not annotations_dir.is_dir():
        raise FileNotFoundError(f"annotations dir not found: {annotations_dir}")
    files = sorted(annotations_dir.glob("*.json"))
    if not files:
        raise FileNotFoundError(f"no annotation JSON under {annotations_dir}")
    failures = []
    total_instruments = 0
    progress = tqdm(files, desc="validate", unit="file", dynamic_ncols=True)
    for index, path in enumerate(progress, start=1):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            failures.append({"file": path.name, "errors": [f"invalid JSON: {exc!r}"]})
            progress.set_postfix(ok=index - len(failures), failed=len(failures))
            continue
        errors = validate_annotation(record, dataset_dir / "images" / record.get("file_name", f"{path.stem}.jpg"))
        total_instruments += len(record.get("instruments") or [])
        if errors:
            failures.append({"file": path.name, "errors": errors})
        progress.set_postfix(ok=index - len(failures), failed=len(failures))
    summary = {"dataset": str(dataset_dir), "files": len(files), "ok": len(files) - len(failures),
               "failed": len(failures), "instruments": total_instruments, "failures": failures}
    if report is not None:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a synthetic gauge dataset")
    parser.add_argument("--dataset", default="dataset/raw/synth")
    parser.add_argument("--annotations", default=None)
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)
    dataset_dir = Path(args.dataset)
    if args.annotations:
        dataset_dir = Path(args.annotations).parent
    report = Path(args.report) if args.report else dataset_dir / "validation_report.json"
    summary = validate_dataset(dataset_dir, report=report)
    print(f"files={summary['files']} ok={summary['ok']} failed={summary['failed']} instruments={summary['instruments']}")
    for failure in summary["failures"][:10]:
        print(f"  - {failure['file']}: {failure['errors'][0]}")
    return int(bool(summary["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
