"""Procedural Blender generation with analytic annotations and checkpoints.

Package exports stay import-light. Scene and pipeline modules require Blender;
configuration, checkpoint, schema, and validation modules run in host Python.
The recommended external entry point is ``python main.py generate``.
"""
from gauge_dataset.synth.checkpoint import scene_complete
from gauge_dataset.synth.config import load_config

__all__ = ["load_config", "scene_complete"]
