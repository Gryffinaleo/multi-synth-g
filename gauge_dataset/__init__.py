"""Synthetic gauge generation, canonical annotations, and training exports.

Only dependency-light contracts are exported here. Blender pipelines and host
image tools remain in their respective subpackages and are imported on demand.
"""
from gauge_dataset.schema import SCHEMA_VERSION, make_scene_record, validate_instrument

__version__ = "0.3.0"

__all__ = ["SCHEMA_VERSION", "__version__", "make_scene_record", "validate_instrument"]
