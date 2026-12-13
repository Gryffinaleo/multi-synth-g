from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from gauge_dataset.imageio import imread_unicode, imwrite_unicode


def add_parser(subparsers) -> None:
    parser = subparsers.add_parser("review-overlay", help="Render annotation overlays and a contact sheet")
    parser.add_argument("--dataset", required=True, help="directory containing images/ and annotations/")
    parser.set_defaults(func=run)


def run(args) -> int:
    result = render_review(Path(args.dataset))
    print(f"review overlays: {result['count']} -> {result['overlays']}")
    return 0


def _points(values) -> np.ndarray:
    return np.rint(np.asarray(values, dtype=float)).astype(np.int32).reshape(-1, 2)


def _color(region_id: str) -> tuple[int, int, int]:
    if "temperature" in region_id:
        return (65, 65, 225)
    if "humidity" in region_id:
        return (220, 135, 45)
    return (75, 200, 90)


def _label(image, text: str, x: int, y: int, color) -> None:
    y = max(22, y)
    (width, height), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.52, 1)
    cv2.rectangle(image, (x, y - height - 5), (x + width + 6, y + baseline + 3), (245, 245, 245), -1)
    cv2.putText(image, text, (x + 3, y), cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, 1, cv2.LINE_AA)


def _draw_instrument(image, instrument: dict) -> None:
    regions = {region["region_id"]: region for region in instrument.get("regions") or []}
    for region in regions.values():
        color = _color(region["region_id"])
        polygon = region.get("polygon") or []
        if len(polygon) >= 3:
            cv2.polylines(image, [_points(polygon)], True, color, 2, cv2.LINE_AA)
    for channel in instrument.get("channels") or []:
        region = regions.get(channel.get("region_id"), {})
        color = _color(str(channel.get("region_id")))
        x, y, _w, _h = region.get("bbox_2d") or instrument["bbox_2d"]
        value = channel.get("value")
        value_text = "null" if value is None else f"{value:g}"
        unit = {"°C": "degC", "°F": "degF"}.get(channel.get("unit"), channel.get("unit"))
        _label(image, f"{channel['channel_id']}={value_text} {unit}", int(x), int(y) - 5, color)
        unit_text = channel.get("unit_text")
        if isinstance(unit_text, dict) and unit_text.get("bbox"):
            x1, y1, x2, y2 = _points(unit_text["bbox"]).ravel()
            cv2.rectangle(image, (int(x1), int(y1)), (int(x2), int(y2)), (180, 60, 180), 1)
    for indicator in instrument.get("indicators") or []:
        color = _color(str(indicator.get("region_id")))
        if indicator.get("kind") == "pointer":
            tip = tuple(_points(indicator["tip_kp"])[0])
            tail = tuple(_points(indicator["tail_kp"])[0])
            cv2.arrowedLine(image, tail, tip, color, 2, cv2.LINE_AA, tipLength=0.12)
            cv2.circle(image, tip, 5, (0, 0, 255), 2)
            cv2.circle(image, tail, 5, (0, 200, 220), 2)
            if indicator.get("obb8"):
                cv2.polylines(image, [_points(np.asarray(indicator["obb8"]).reshape(4, 2))], True, color, 1)
        elif indicator.get("kind") == "digital_display":
            quad = indicator.get("display_quad") or []
            if len(quad) == 4:
                cv2.polylines(image, [_points(quad)], True, color, 2, cv2.LINE_AA)
            for cell in indicator.get("char_boxes") or []:
                x1, y1, x2, y2 = _points(cell["bbox"]).ravel()
                cv2.rectangle(image, (int(x1), int(y1)), (int(x2), int(y2)), color, 1)


def _contact_sheet(overlays: list[tuple[str, np.ndarray]], output: Path) -> None:
    tiles = []
    for scene_id, image in overlays:
        tile = cv2.resize(image, (512, 512), interpolation=cv2.INTER_AREA)
        canvas = np.full((548, 512, 3), 245, dtype=np.uint8)
        canvas[36:] = tile
        cv2.putText(canvas, scene_id, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (25, 25, 25), 1, cv2.LINE_AA)
        tiles.append(canvas)
    if not tiles:
        raise ValueError("no overlays for contact sheet")
    imwrite_unicode(output, np.concatenate(tiles, axis=1), 94)


def render_review(dataset: Path) -> dict:
    annotation_dir = dataset / "annotations"
    image_dir = dataset / "images"
    overlay_dir = dataset / "overlays"
    overlay_dir.mkdir(parents=True, exist_ok=True)
    overlays = []
    for annotation_path in sorted(annotation_dir.glob("*.json")):
        record = json.loads(annotation_path.read_text(encoding="utf-8"))
        image = imread_unicode(image_dir / record["file_name"])
        if image is None:
            raise FileNotFoundError(f"cannot read review image: {image_dir / record['file_name']}")
        for instrument in record.get("instruments") or []:
            _draw_instrument(image, instrument)
        output = overlay_dir / f"{record['scene_id']}.jpg"
        imwrite_unicode(output, image, 95)
        overlays.append((record["scene_id"], image))
    contact = dataset / "contact_sheet.jpg"
    _contact_sheet(overlays, contact)
    return {"count": len(overlays), "overlays": str(overlay_dir), "contact_sheet": str(contact)}
