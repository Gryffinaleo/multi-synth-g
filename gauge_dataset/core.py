"""Shared configuration and reading-method vocabulary for dataset generation."""
from __future__ import annotations

ANALOG = "analog_pointer"
DIGITAL = "digital_display"
MERCURY = "liquid_column"
GAUGE_TYPES = (ANALOG, DIGITAL, MERCURY)
GAUGE_TYPE_IDS = {name: index for index, name in enumerate(GAUGE_TYPES)}
ROUTER_NAMES = list(GAUGE_TYPES)


def deep_merge(base: dict, override: dict) -> dict:
    """Merge ``override`` into ``base`` in place and return it."""
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base
