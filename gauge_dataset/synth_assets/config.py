"""Configuration loading for the purchased-asset generator.

The generator reads shared defaults and named profiles from
``configs/generation.json``. The selected mode controls which gauge types
are required; paths are resolved against the repository root, never the current
working directory.
"""
from __future__ import annotations

import json
from pathlib import Path

from gauge_dataset.core import deep_merge
from gauge_dataset.synth.config import validate_config
from gauge_dataset.synth.config import load_config as load_generation_config
from gauge_dataset.synth.config import resolve
from gauge_dataset.synth_assets.composition import (
    ANALOG_LAYOUTS,
    MODE_TYPES,
    asset_groups,
    expected_types,
    mode_requires_assets,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_CONFIG = REPO_ROOT / "configs" / "generation.json"
ASSET_CONFIG = BASE_CONFIG

MODES = ("gauge", "digital", "thermometer", "multi", "thermo_hygrometer", "digital_indicator")
MODE_TYPE_COUNTS = {mode: {kind: 1 for kind in MODE_TYPES[mode]} for mode in MODES}


def load_config(
    path: str | Path = ASSET_CONFIG,
    *,
    out: str | Path | None = None,
    count: int | None = None,
    start: int | None = None,
    device: str | None = None,
    mode: str | None = None,
    variant: str | None = None,
    template: str | None = None,
    profile: str | None = None,
) -> dict:
    """Load one flat config overlay or a named unified-config profile."""
    base = load_generation_config(BASE_CONFIG, device=device, variant=variant)
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    profiles = document.get("profiles") or {}
    if profiles:
        profile = profile or document.get("default_profile") or "multi"
        if profile not in profiles:
            raise ValueError(f"unknown generation profile {profile!r}; choose from {', '.join(sorted(profiles))}")
        overlay = profiles[profile]
    else:
        overlay = document
    cfg = deep_merge(base, overlay)
    selected_mode = _resolve_mode(mode, overlay)
    cfg["mode"] = selected_mode
    cfg["types"] = dict(MODE_TYPE_COUNTS[selected_mode])
    # ``multi`` now samples any non-empty subset of one to three types, so it
    # must not require every type in each scene.
    cfg["require_all_types"] = False
    cfg["asset_library"] = str(resolve(cfg["asset_library"]))
    cfg["count"] = int(count) if count is not None else int(cfg["count"])
    cfg["start_seed"] = int(start) if start is not None else int(cfg["start_seed"])
    profile_output = overlay.get("output") if profiles else None
    cfg["output"] = _resolve_output(cfg, selected_mode, out, profile_output)
    if template:
        cfg["template"] = template
    validate_config(cfg)
    _validate_mode_config(cfg)
    return cfg


def _resolve_mode(mode: str | None, overlay: dict) -> str:
    selected_mode = mode or overlay.get("mode") or "multi"
    if selected_mode not in MODES:
        raise ValueError(f"unknown generation mode {selected_mode!r}; choose from {', '.join(MODES)}")
    return selected_mode


def _resolve_output(
    cfg: dict, mode: str, out: str | Path | None, profile_output: str | Path | None = None
) -> str:
    if out is not None:
        return str(out)
    outputs = cfg.get("mode_outputs") or {}
    if outputs.get(mode):
        return str(outputs[mode])
    if profile_output is not None:
        return str(profile_output)
    return str(Path(cfg["output"]) / mode)


def _validate_mode_config(cfg: dict) -> None:
    mode = cfg["mode"]
    if int(cfg["count"]) <= 0:
        raise ValueError(f"count must be positive, got {cfg['count']}")
    if mode == "gauge":
        _validate_gauge_mode(cfg)
    if mode in ("digital", "thermometer", "thermo_hygrometer", "digital_indicator"):
        _validate_single_layout(cfg, mode)
    if mode == "multi":
        _validate_multi_weights(cfg)
    if mode_requires_assets(mode):
        _validate_asset_config(cfg, mode)
    if cfg.get("template"):
        if mode not in ("thermo_hygrometer", "digital_indicator"):
            raise ValueError("--template requires thermo_hygrometer or digital_indicator mode")
        if cfg["template"] not in (cfg.get("assets", {}).get(mode) or {}):
            raise ValueError(f"unknown template {cfg['template']!r} for mode {mode!r}")
    screen_px = cfg.get("screen_px") or []
    if mode_requires_assets(mode) and (
        len(screen_px) != 2 or min(int(value) for value in screen_px) < 64
    ):
        raise ValueError("screen_px must contain two integers >= 64")
    if mode in ("digital", "multi"):
        from gauge_dataset.synth.gauge_types import DIGITAL_CHANNELS

        allowed = cfg.get("digital", {}).get("allowed_units") or []
        if not allowed:
            raise ValueError("digital.allowed_units must not be empty")
        unknown = [unit for unit in allowed if unit not in DIGITAL_CHANNELS]
        if unknown:
            raise ValueError(f"digital.allowed_units contains unsupported units: {unknown}")
    for kind in expected_types(mode):
        if kind not in cfg["source_mix"]:
            raise ValueError(f"source_mix.{kind} is required for mode {mode!r}")
        weights = cfg["source_mix"][kind]
        if not weights or sum(float(value) for value in weights.values()) <= 0.0:
            raise ValueError(f"source_mix.{kind} must have positive weights")


def _validate_gauge_mode(cfg: dict) -> None:
    slots = cfg.get("mode_layouts", {}).get("gauge") or {}
    for field in ("xy", "roll", "jitter"):
        if field not in slots:
            raise ValueError(f"mode_layouts.gauge.{field} is required")
    weights = cfg.get("n_gauges") or {}
    unknown = {int(key) for key in weights} - set(ANALOG_LAYOUTS)
    if unknown:
        raise ValueError(f"n_gauges contains unsupported counts: {sorted(unknown)}")
    forced = cfg.get("force_n_gauges")
    if forced is not None and int(forced) not in ANALOG_LAYOUTS:
        raise ValueError(f"force_n_gauges must be one of {sorted(ANALOG_LAYOUTS)}")


def _validate_single_layout(cfg: dict, mode: str) -> None:
    slots = cfg.get("mode_layouts", {}).get(mode) or {}
    for field in ("xy", "roll", "jitter"):
        if field not in slots:
            raise ValueError(f"mode_layouts.{mode}.{field} is required")


def _validate_multi_weights(cfg: dict) -> None:
    weights = cfg.get("multi_n_gauges") or {}
    if not weights:
        raise ValueError("multi_n_gauges is required for mode 'multi'")
    unknown = {int(key) for key in weights} - {1, 2, 3}
    if unknown:
        raise ValueError(f"multi_n_gauges contains unsupported counts: {sorted(unknown)}")
    if min(float(value) for value in weights.values()) < 0.0:
        raise ValueError("multi_n_gauges weights must be non-negative")
    if sum(float(value) for value in weights.values()) <= 0.0:
        raise ValueError("multi_n_gauges weights must sum to a positive value")
    if not cfg.get("layouts"):
        raise ValueError("layouts is required for mode 'multi'")


def _validate_asset_config(cfg: dict, mode: str) -> None:
    library = Path(cfg["asset_library"])
    if not library.is_dir():
        raise ValueError(f"asset library not found: {library}")
    for group in asset_groups(mode):
        entries = cfg["assets"].get(group) or {}
        if not entries:
            raise ValueError(f"assets.{group} is required for mode {mode!r}")
        for asset_id, asset in entries.items():
            _validate_asset_entry(library, group, asset_id, asset)


def _validate_asset_entry(library: Path, kind: str, asset_id: str, asset: dict) -> None:
    blend = library / asset["blend"]
    if not blend.is_file():
        raise ValueError(f"asset blend not found: {blend}")
    if not asset.get("objects") and not asset.get("collection"):
        raise ValueError(f"asset {asset_id} needs an object list or collection")
    for field in ("front_axis", "up_axis"):
        value = asset.get(field) or []
        if len(value) != 3:
            raise ValueError(f"asset {asset_id}.{field} must have three components")
    target_axis = asset.get("target_axis")
    if target_axis not in ("width", "height"):
        raise ValueError(f"asset {asset_id}.target_axis must be width or height")
    if float(asset.get("target_size", 0.0)) <= 0.0:
        raise ValueError(f"asset {asset_id}.target_size must be positive")
    if kind in ("digital", "digital_indicator"):
        required = ("screen",)
    elif kind == "thermo_hygrometer":
        required = ()
    else:
        required = ("plate_object", "tube_object", "liquid_object")
    for field in required:
        if field not in asset:
            raise ValueError(f"asset {asset_id} is missing {field}")
