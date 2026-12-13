"""Canonical annotation schema, channel lookup and physical unit conversion.

This is the only annotation structure emitted by the project.  It intentionally
replaces the former gauge/arcs/pointers layout instead of maintaining a second
compatibility writer.
"""
from __future__ import annotations

import math
from typing import Any

from gauge_dataset.core import ANALOG, DIGITAL, GAUGE_TYPES, MERCURY

SCHEMA_VERSION = 2
ANALOG_POINTER = ANALOG
DIGITAL_DISPLAY = DIGITAL
LIQUID_COLUMN = MERCURY
READING_METHODS = GAUGE_TYPES
INSTRUMENT_CLASSES = {
    ANALOG_POINTER: "pressure_gauge",
    DIGITAL_DISPLAY: "digital_multimeter",
    LIQUID_COLUMN: "liquid_thermometer",
}
THERMO_HYGROMETER = "thermo_hygrometer"
DIGITAL_INDICATOR = "digital_indicator"
MM_PER_INCH = 25.4

PRESSURE_PA = {
    "MPa": 1_000_000.0,
    "kPa": 1_000.0,
    "bar": 100_000.0,
    "psi": 6894.757293168,
    "kgf/cm²": 98066.5,
}


def make_scene_record(*, scene_id: str, file_name: str, width: int, height: int,
                      split: str, source: str, variant: str, seed: int, git_commit: str,
                      camera: dict, instruments: list[dict],
                      composition_version: int | None = None) -> dict:
    """Build the canonical scene envelope shared by both rendering pipelines."""
    record = {
        "schema_version": SCHEMA_VERSION,
        "scene_id": scene_id,
        "file_name": file_name,
        "width": int(width),
        "height": int(height),
        "split": split,
        "source": source,
        "variant": variant,
        "seed": int(seed),
        "git_commit": git_commit,
        "reading_methods": sorted({instrument["reading_method"] for instrument in instruments}),
        "camera": camera,
        "instruments": instruments,
    }
    if composition_version is not None:
        record["composition_version"] = int(composition_version)
    return record


def convert_pressure(value: float, source: str, target: str) -> float:
    """Convert a pressure through SI pascals without intermediate rounding."""
    if source not in PRESSURE_PA or target not in PRESSURE_PA:
        raise ValueError(f"unsupported pressure conversion: {source} -> {target}")
    return float(value) * PRESSURE_PA[source] / PRESSURE_PA[target]


def convert_displacement(value: float, source: str, target: str) -> float:
    factors = {"mm": 1.0, "inch": MM_PER_INCH, "in": MM_PER_INCH}
    if source not in factors or target not in factors:
        raise ValueError(f"unsupported displacement conversion: {source} -> {target}")
    return float(value) * factors[source] / factors[target]


def quantity_for_unit(unit: str) -> str:
    if unit in PRESSURE_PA:
        return "pressure"
    if unit in {"°C", "°F"}:
        return "temperature"
    if unit in {"%RH", "%"}:
        return "humidity"
    if unit in {"mm", "inch", "in"}:
        return "displacement"
    if unit in {"kV", "V", "mV", "μV"}:
        return "voltage"
    if unit in {"A", "mA", "μA"}:
        return "current"
    if unit in {"Ω", "mΩ", "μΩ"}:
        return "resistance"
    if unit in {"H", "mH", "μH", "nH"}:
        return "inductance"
    if unit in {"F", "mF", "μF", "nF"}:
        return "capacitance"
    return "unknown"


def primary_channel(instrument: dict) -> dict | None:
    channels = instrument.get("channels") or []
    return next((channel for channel in channels if channel.get("is_primary")), channels[0] if channels else None)


def channel_for_scale(instrument: dict, scale_id: str) -> dict | None:
    return next((channel for channel in instrument.get("channels") or []
                 if channel.get("scale_id") == scale_id), None)


def scale_for_channel(instrument: dict, channel: dict) -> dict | None:
    scale_id = channel.get("scale_id")
    return next((scale for scale in instrument.get("scales") or []
                 if scale.get("scale_id") == scale_id), None)


def indicator_for_channel(instrument: dict, channel: dict) -> dict | None:
    indicator_id = channel.get("indicator_id")
    return next((indicator for indicator in instrument.get("indicators") or []
                 if indicator.get("indicator_id") == indicator_id), None)


def region_for_channel(instrument: dict, channel: dict) -> dict | None:
    region_id = channel.get("region_id")
    return next((region for region in instrument.get("regions") or []
                 if region.get("region_id") == region_id), None)


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _point(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(_number(item) for item in value)


def _unit_text(channel: dict, errors: list[str]) -> None:
    text = channel.get("unit_text")
    if text is None:
        return
    if not isinstance(text, dict):
        errors.append(f"{channel.get('channel_id')}.unit_text must be an object")
        return
    if text.get("content") != channel.get("unit"):
        errors.append(f"{channel.get('channel_id')}.unit_text content differs from canonical unit")
    if text.get("role") != "unit":
        errors.append(f"{channel.get('channel_id')}.unit_text role must be unit")


def _digital_indicator_fields(channel: dict, indicator: dict, errors: list[str]) -> None:
    channel_id = channel.get("channel_id")
    resolution_mm = indicator.get("resolution_mm")
    decimals = channel.get("decimals")
    if not (_number(resolution_mm) and float(resolution_mm) > 0):
        errors.append(f"{channel_id} indicator resolution_mm must be positive")
    if not isinstance(decimals, int) or isinstance(decimals, bool) or decimals < 0:
        errors.append(f"{channel_id}.decimals must be a non-negative integer")
    if channel.get("unit") not in {"mm", "inch", "in"}:
        errors.append(f"{channel_id} digital indicator unit must be mm or inch")
    value = channel.get("value")
    value_mm = channel.get("value_mm")
    if value is None:
        if value_mm is not None:
            errors.append(f"{channel_id}.value_mm must be null for blank/overload")
        return
    if not (_number(value_mm) and _number(value) and _number(resolution_mm)):
        errors.append(f"{channel_id} normal display needs numeric value and value_mm")
        return
    expected = convert_displacement(float(value_mm), "mm", channel.get("unit"))
    resolution = convert_displacement(float(resolution_mm), "mm", channel.get("unit"))
    if abs(expected - float(value)) > max(0.500001 * resolution, 1e-9):
        errors.append(f"{channel_id} value and value_mm disagree after display rounding")


def validate_instrument(instrument: dict) -> list[str]:
    """Validate semantic references and readout consistency for one instrument."""
    errors: list[str] = []
    if not isinstance(instrument, dict):
        return ["instrument must be an object"]
    method = instrument.get("reading_method")
    if method not in READING_METHODS:
        return [f"unknown reading_method: {method!r}"]
    if not instrument.get("instrument_class"):
        errors.append("instrument_class is required")
    if "instrument_id" not in instrument:
        errors.append("instrument_id is required")
    if not instrument.get("template_id"):
        errors.append("template_id is required")
    if not isinstance(instrument.get("template_version"), int) or instrument["template_version"] < 1:
        errors.append("template_version must be a positive integer")
    bbox = instrument.get("bbox_2d")
    if not (isinstance(bbox, list) and len(bbox) == 4 and all(_number(v) for v in bbox)
            and bbox[2] > 0 and bbox[3] > 0):
        errors.append("bbox_2d must be [x, y, w, h] with positive size")

    scales = instrument.get("scales")
    indicators = instrument.get("indicators")
    channels = instrument.get("channels")
    regions = instrument.get("regions")
    if (not isinstance(scales, list) or not isinstance(indicators, list)
            or not isinstance(channels, list) or not isinstance(regions, list)):
        return errors + ["regions, scales, indicators and channels must be lists"]
    if not channels:
        errors.append("channels must be non-empty")
    if not regions:
        errors.append("regions must be non-empty")
    if sum(bool(channel.get("is_primary")) for channel in channels) != 1:
        errors.append("exactly one channel must be primary")

    region_ids = [region.get("region_id") for region in regions]
    scale_ids = [scale.get("scale_id") for scale in scales]
    indicator_ids = [indicator.get("indicator_id") for indicator in indicators]
    channel_ids = [channel.get("channel_id") for channel in channels]
    for field, values in (("region_id", region_ids), ("scale_id", scale_ids),
                          ("indicator_id", indicator_ids), ("channel_id", channel_ids)):
        if len(set(values)) != len(values) or any(not value for value in values):
            errors.append(f"{field} values must be unique and non-empty")
    region_map = {region.get("region_id"): region for region in regions}
    scale_map = {scale.get("scale_id"): scale for scale in scales}
    indicator_map = {indicator.get("indicator_id"): indicator for indicator in indicators}

    if method == ANALOG_POINTER and not scales:
        errors.append("analog_pointer requires at least one scale")
    if method == DIGITAL_DISPLAY and scales:
        errors.append("digital_display must not define analog scales")
    if method == LIQUID_COLUMN and len(scales) != 1:
        errors.append("liquid_column requires exactly one linear scale")

    for scale in scales:
        scale_id = scale.get("scale_id")
        if scale.get("region_id") not in region_map:
            errors.append(f"{scale_id} references unknown region_id {scale.get('region_id')!r}")
        vmin, vmax = scale.get("value_start"), scale.get("value_end")
        if not (_number(vmin) and _number(vmax) and float(vmax) > float(vmin)):
            errors.append(f"{scale_id} needs value_end > value_start")
        division = scale.get("division")
        if not (_number(division) and float(division) > 0):
            errors.append(f"{scale_id}.division must be positive")
        if scale.get("quantity") != quantity_for_unit(scale.get("unit")):
            errors.append(f"{scale_id} quantity and unit disagree")
        for tick in scale.get("ticks") or []:
            if not _number(tick.get("value")):
                errors.append(f"{scale_id}.ticks[{tick.get('index')}] needs an analytic value")
            if not tick.get("tick_level") or not isinstance(tick.get("has_label"), bool):
                errors.append(f"{scale_id}.ticks[{tick.get('index')}] needs tick_level and has_label")

    for indicator in indicators:
        indicator_id = indicator.get("indicator_id")
        if indicator.get("region_id") not in region_map:
            errors.append(f"{indicator_id} references unknown region_id {indicator.get('region_id')!r}")
        for scale_id in indicator.get("scale_ids") or []:
            if scale_id not in scale_map:
                errors.append(f"{indicator_id} references unknown scale_id {scale_id!r}")
        kind = indicator.get("kind")
        expected = {ANALOG_POINTER: "pointer", DIGITAL_DISPLAY: "digital_display",
                    LIQUID_COLUMN: "liquid_column"}[method]
        if kind != expected:
            errors.append(f"{indicator_id}.kind must be {expected}")

    for channel in channels:
        channel_id = channel.get("channel_id")
        if not channel_id:
            errors.append("channel_id is required")
            continue
        region_id = channel.get("region_id")
        scale_id = channel.get("scale_id")
        indicator_id = channel.get("indicator_id")
        scale = scale_map.get(scale_id) if scale_id is not None else None
        indicator = indicator_map.get(indicator_id)
        if region_id not in region_map:
            errors.append(f"{channel_id} references unknown region_id {region_id!r}")
        if scale_id is not None and scale is None:
            errors.append(f"{channel_id} references unknown scale_id {scale_id!r}")
        if method == ANALOG_POINTER and scale is None:
            errors.append(f"{channel_id} analog channel requires a valid scale_id")
        if method == DIGITAL_DISPLAY and scale_id is not None:
            errors.append(f"{channel_id} digital channel scale_id must be null")
        if indicator is None:
            errors.append(f"{channel_id} references unknown indicator_id {indicator_id!r}")
        for owner, label in ((scale, "scale"), (indicator, "indicator")):
            if owner is not None and owner.get("region_id") != region_id:
                errors.append(f"{channel_id} and its {label} belong to different regions")
        if channel.get("quantity") != quantity_for_unit(channel.get("unit")):
            errors.append(f"{channel_id} quantity and unit disagree")
        _unit_text(channel, errors)
        value = channel.get("value")
        if method == DIGITAL_DISPLAY:
            if indicator is not None:
                text = str(indicator.get("display_text") or "")
                status = indicator.get("status") or ("overload" if indicator.get("overload") else "normal")
                blank = not text.strip() or status == "blank"
                overload = bool(indicator.get("overload")) or status == "overload"
                if blank or overload:
                    if value is not None:
                        errors.append(f"{channel_id}.value must be null for blank/overload")
                elif not _number(value):
                    errors.append(f"{channel_id}.value must be numeric")
                else:
                    try:
                        parsed = float(text.replace(" ", ""))
                    except ValueError:
                        errors.append(f"{channel_id} display_text is not numeric")
                    else:
                        if abs(parsed - float(value)) > 1e-6 * max(1.0, abs(float(value))):
                            errors.append(f"{channel_id} value disagrees with display_text")
                if instrument.get("instrument_class") == DIGITAL_INDICATOR:
                    _digital_indicator_fields(channel, indicator, errors)
            continue
        if not _number(value):
            errors.append(f"{channel_id}.value must be numeric")
            continue
        if scale is not None:
            lo, hi = float(scale["value_start"]), float(scale["value_end"])
            margin = 0.02 * (hi - lo)
            if not lo - margin <= float(value) <= hi + margin:
                errors.append(f"{channel_id} value outside range of {scale_id}")
            fraction = channel.get("frac")
            if _number(fraction):
                expected = lo + float(fraction) * (hi - lo)
                if abs(expected - float(value)) > 1e-5 * max(1.0, hi - lo):
                    errors.append(f"{channel_id} value disagrees with frac on {scale_id}")
    return errors
