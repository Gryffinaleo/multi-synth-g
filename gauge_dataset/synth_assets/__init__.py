"""Mode-specific scenes built from editable instrument asset bodies.

Six modes cover procedural pressure gauges, multimeters, thermometers, mixed
scenes, thermo-hygrometers, and digital indicators. Camera, annotation, and
checkpoint contracts are shared with :mod:`gauge_dataset.synth`.
"""
from gauge_dataset.synth_assets.config import MODES, load_config

__all__ = ["MODES", "load_config"]
