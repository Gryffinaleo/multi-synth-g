"""Generation-config loading and defaults for the synthetic dataset subsystem.

The generator reads ``configs/generation.json``, which embeds the gauge catalogue
and named profiles, so Blender only needs a single config. Paths are resolved
against the repository root, never the current working directory.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from gauge_dataset.core import deep_merge
from gauge_dataset.synth.assets.composition import (
    ANALOG_LAYOUTS,
    MODE_TYPES,
    asset_groups,
    expected_types,
    mode_requires_assets,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = REPO_ROOT / "configs" / "generation.json"

SUPPORTED_VARIANTS = ("main", "decimal")
SUPPORTED_DEVICES = ("auto", "cpu", "cuda", "optix", "oneapi")
MODES = ("gauge", "digital", "thermometer", "multi", "thermo_hygrometer", "digital_indicator")
MODE_TYPE_COUNTS = {mode: {kind: 1 for kind in MODE_TYPES[mode]} for mode in MODES}

DEFAULTS: dict = {
    "asset_root": "assets",
    "output": "dataset/raw/synth",
    "device": "auto",
    "width": 1280,
    "height": 720,
    "samples": 16,
    "denoise": True,
    "denoise_gpu": True,
    "persistent_data": True,
    "max_bounces": 2,
    "transmission_bounces": 2,
    "jpeg_quality": 92,
    "threads": 0,
    "view_angle": {
        "frontal": 0.20,
        "small": 0.25,
        "medium": 0.30,
        "large": 0.25,
        "small_range": [5.0, 12.0],
        "medium_range": [12.0, 28.0],
        "large_range": [25.0, 45.0],
    },
    "max_instance_view_angle": 50.0,
    "camera_roll_deg": [-35.0, 35.0],
    "camera_fov_deg": [35.0, 55.0],
    "instance_roll_deg": [-20.0, 20.0],
    "n_gauges": {"1": 0.60, "2": 0.30, "3": 0.10},
    "dial_ratio": [0.22, 0.55],
    "min_gauge_gap_px": 12.0,
    "wall_prob": 0.5,
    "wall_texture_prob": 0.5,
    "prop_prob": 0.35,
    "text_size": [0.10, 0.14],
    "font_pool": 16,
    "units": {"MPa": 0.45, "kPa": 0.15, "bar": 0.20, "psi": 0.10, "kgf/cm²": 0.10},
    "analog": {
        "dual_scale_prob": 0.35,
        "secondary_units": ["MPa", "kPa", "bar", "psi", "kgf/cm²"],
        "color_band_prob": 0.35,
        "label_tangent_prob": 0.20,
        "band_inner_radius": 0.93,
        "band_outer_radius": 0.985,
    },
    "unit_text_size": [0.06, 0.09],
    "clutter_prob": 0.5,
    "clutter_texts": ["压力表", "压力表", "精密压力表"],
    "clutter_font": "",
    "types": {"analog_pointer": 1, "digital_display": 1, "liquid_column": 1},
    "require_all_types": True,
    "layouts": {
        "analog_pointer": {"xy": [-1.35, 0.0], "roll": [-8.0, 8.0], "jitter": 0.08},
        "digital_display": {"xy": [0.45, 0.10], "roll": [-6.0, 6.0], "jitter": 0.06},
        "liquid_column": {"xy": [1.95, 0.0], "roll": [-4.0, 4.0], "jitter": 0.05},
    },
    "type_size_targets": {
        "analog_pointer": [0.18, 0.62],
        "digital_display": [0.10, 0.36],
        "liquid_column": [0.40, 0.98],
    },
    "type_min_px": {"analog_pointer": 180, "digital_display": 90, "liquid_column": 240},
    "digital": {
        "lcd_prob": 0.65,
        "digits4_prob": 0.62,
        "overload_prob": 0.03,
        "blank_prob": 0.02,
    },
    "mercury": {"label_step_target": 10.0},
    "degradation": {
        "blur": 0.25,
        "motion_blur": 0.15,
        "noise": 0.30,
        "jpeg": 0.50,
        "exposure": 0.35,
        "glare": 0.25,
        "shadow": 0.25,
        "color_cast": 0.20,
        "vignette": 0.20,
    },
    "jpeg_quality_range": [45, 90],
    "negative_prob": 0.05,
    "ood": {"degradation_boost": 1.5, "view_angle_boost": 10.0},
    "splits": {"train": 0.85, "val": 0.10, "ood": 0.05},
    "start_seed": 0,
    "count": 200,
}


def resolve(path: str | Path) -> Path:
    """Resolve a repo-relative path against the repository root."""
    candidate = Path(path)
    return candidate if candidate.is_absolute() else REPO_ROOT / candidate


def load_config(
    path: str | Path = DEFAULT_CONFIG_PATH,
    *,
    out: str | Path | None = None,
    count: int | None = None,
    start: int | None = None,
    variant: str | None = None,
    device: str | None = None,
    mode: str | None = None,
    template: str | None = None,
    profile: str | None = None,
) -> dict:
    """Load shared defaults, one optional profile, and command-line overrides."""
    base_document = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    base = deep_merge(copy.deepcopy(DEFAULTS), base_document)
    if "n_gauges" in base_document:
        base["n_gauges"] = copy.deepcopy(base_document["n_gauges"])
    if variant is not None:
        base["variant"] = variant
    if device is not None:
        base["device"] = str(device).lower()
    base.setdefault("variant", "main")
    validate_config(base)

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
    if "n_gauges" in overlay:
        cfg["n_gauges"] = copy.deepcopy(overlay["n_gauges"])
    selected_mode = _resolve_mode(mode, overlay)
    cfg["mode"] = selected_mode
    cfg["types"] = dict(MODE_TYPE_COUNTS[selected_mode])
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


def validate_config(cfg: dict) -> None:
    variant = cfg["variant"]
    if variant not in SUPPORTED_VARIANTS:
        raise ValueError(
            f"unsupported variant {variant!r}; supported: {', '.join(SUPPORTED_VARIANTS)}"
        )
    device = str(cfg.get("device", "auto")).lower()
    if device not in SUPPORTED_DEVICES:
        raise ValueError(f"unsupported device {device!r}; supported: {', '.join(SUPPORTED_DEVICES)}")
    if int(cfg["count"]) <= 0:
        raise ValueError(f"count must be positive, got {cfg['count']}")
    if int(cfg["width"]) <= 0 or int(cfg["height"]) <= 0:
        raise ValueError("width/height must be positive")
    catalog = cfg.get("catalog")
    if not isinstance(catalog, dict) or not catalog.get("blocks"):
        raise ValueError("generation config must contain a 'catalog' object with 'blocks'")
    splits = cfg.get("splits") or {}
    unknown_splits = set(splits) - {"train", "val", "ood"}
    if unknown_splits:
        raise ValueError(f"unknown splits: {sorted(unknown_splits)} (train/val/ood only)")
    total = float(sum(splits.values()))
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"splits must sum to 1.0, got {total}")
    for name, value in splits.items():
        if float(value) < 0:
            raise ValueError(f"split {name!r} must be non-negative")
    units = cfg.get("units") or {}
    if not isinstance(units, dict) or not units or min(float(v) for v in units.values()) < 0:
        raise ValueError("units must be a mapping of unit -> non-negative weight")
    if sum(float(v) for v in units.values()) <= 0:
        raise ValueError("units weights must sum to a positive value")
    degradation = cfg.get("degradation") or {}
    for name, value in degradation.items():
        if not 0.0 <= float(value) <= 1.0:
            raise ValueError(f"degradation.{name} must be in [0, 1], got {value}")
    ratio = cfg.get("dial_ratio") or []
    if not (isinstance(ratio, (list, tuple)) and len(ratio) == 2 and 0 < float(ratio[0]) < float(ratio[1]) <= 1.0):
        raise ValueError(f"dial_ratio must be [lo, hi] with 0 < lo < hi <= 1, got {ratio}")
    for name in ("prop_prob", "clutter_prob"):
        if not 0.0 <= float(cfg.get(name, 0.0)) <= 1.0:
            raise ValueError(f"{name} must be in [0, 1], got {cfg.get(name)}")
    quality = cfg.get("jpeg_quality_range") or [45, 90]
    if not (isinstance(quality, (list, tuple)) and len(quality) == 2
            and 0 < int(quality[0]) <= int(quality[1]) <= 100):
        raise ValueError(f"jpeg_quality_range must be [lo, hi] within 1..100, got {quality}")
    if int(cfg.get("font_pool", 8)) <= 0:
        raise ValueError("font_pool must be positive")
    texts = cfg.get("clutter_texts") or []
    if not isinstance(texts, (list, tuple)):
        raise ValueError("clutter_texts must be a list of strings")
    _validate_composition(cfg)


def _validate_composition(cfg: dict) -> None:
    from gauge_dataset.synth.gauge_types import GAUGE_TYPES

    types = cfg.get("types")
    if not isinstance(types, dict) or not types:
        raise ValueError("composition.types must be a non-empty mapping")
    unknown = set(types) - set(GAUGE_TYPES)
    if unknown:
        raise ValueError(f"unknown gauge types: {sorted(unknown)}; supported: {list(GAUGE_TYPES)}")
    for kind, count in types.items():
        if int(count) < 0:
            raise ValueError(f"types.{kind} must be non-negative")
    if cfg.get("require_all_types"):
        missing = [kind for kind in GAUGE_TYPES if int(types.get(kind, 0)) < 1]
        if missing:
            raise ValueError(
                "require_all_types is set but these types have no instance: " + ", ".join(missing)
            )
    layouts = cfg.get("layouts") or {}
    for kind, count in types.items():
        if int(count) > 0 and kind not in layouts:
            raise ValueError(f"layouts.{kind} is required when types.{kind} > 0")
    targets = cfg.get("type_size_targets") or {}
    for kind, pair in targets.items():
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and 0 < float(pair[0]) < float(pair[1])):
            raise ValueError(f"type_size_targets.{kind} must be [lo, hi] with 0 < lo < hi")
    min_px = cfg.get("type_min_px") or {}
    for kind, value in min_px.items():
        if float(value) <= 0:
            raise ValueError(f"type_min_px.{kind} must be positive")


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


def assign_split(seed: int, cfg: dict) -> str:
    """Deterministic split assignment independent of generation order.

    ``ood`` is a held-out, distribution-shifted split used only for evaluation;
    it is generated with stronger degradation and larger view angles.
    """
    splits = cfg["splits"]
    unit = ((int(seed) * 2654435761) % 1_000_000) / 1_000_000.0
    cumulative = 0.0
    for name in ("train", "val", "ood"):
        cumulative += float(splits.get(name, 0.0))
        if unit < cumulative:
            return name
    return "val"
