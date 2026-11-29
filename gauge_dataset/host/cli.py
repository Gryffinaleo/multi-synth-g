"""Dependency-light registration for host maintenance commands.

Image-processing modules are imported only after their command is selected, so
``--help`` and dataset validation do not require OpenCV or NumPy.
"""
from __future__ import annotations

import argparse


def _prepare_assets(args: argparse.Namespace) -> None:
    from gauge_dataset.host.assets import run_asset_preparation

    run_asset_preparation(args)


def _degrade(args: argparse.Namespace) -> None:
    from gauge_dataset.host.degrade import run_degradation

    run_degradation(args)


def _review(args: argparse.Namespace) -> int:
    from gauge_dataset.host.review import run

    return run(args)


def add_parsers(subparsers: argparse._SubParsersAction) -> None:
    assets = subparsers.add_parser("synth-assets", help="Prepare derived synthetic-dataset assets")
    assets.set_defaults(func=_prepare_assets)

    degrade = subparsers.add_parser("degrade-synth", help="Apply photometric degradation to rendered images")
    degrade.add_argument("--dataset", default="data/raw/synth", help="generated dataset root")
    degrade.add_argument("--config", default="configs/synth.json", help="generation config")
    degrade.set_defaults(func=_degrade)

    review = subparsers.add_parser("review-overlay", help="Render annotation overlays and a contact sheet")
    review.add_argument("--dataset", required=True, help="directory containing images/ and annotations/")
    review.set_defaults(func=_review)
