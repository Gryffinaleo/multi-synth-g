"""Internal Blender CLI; public generation goes through ``main.py``."""
from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gauge_dataset.synth",
        description="Render mode-specific gauge scenes with procedural or editable asset bodies",
        allow_abbrev=False,
    )
    parser.add_argument("--config", default="configs/generation.json")
    parser.add_argument("--profile", default=None, help="profile inside a unified generation config")
    parser.add_argument("--output", default=None)
    parser.add_argument("--count", type=int, default=None)
    parser.add_argument("--start", type=int, default=None)
    parser.add_argument(
        "--mode",
        default=None,
        choices=("gauge", "digital", "thermometer", "multi", "thermo_hygrometer", "digital_indicator"),
        help="scene composition: pressure gauges, digital meters, thermometers, or all three",
    )
    parser.add_argument(
        "--variant",
        default=None,
        choices=("main", "decimal"),
        help="pressure dial variant for gauge and multi modes",
    )
    parser.add_argument(
        "--device",
        type=str.lower,
        default=None,
        choices=("auto", "cpu", "cuda", "optix", "oneapi"),
        help="Cycles render device (oneAPI uses the name oneapi)",
    )
    parser.add_argument("--template", default=None, help="explicit phase-two template id")
    parser.add_argument("--git-commit", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--" in arguments:
        arguments = arguments[arguments.index("--") + 1:]
    args = build_parser().parse_args(arguments)
    if args.git_commit:
        import os

        os.environ["SYNTH_GIT_COMMIT"] = args.git_commit
    try:
        import bpy  # noqa: F401
    except ImportError:
        print(
            "[synth] bpy is required; run Blender with -P gauge_dataset/synth/_blender_entry.py",
            file=sys.stderr,
        )
        return 2
    from gauge_dataset.synth.config import load_config
    from gauge_dataset.synth.pipeline import generate

    cfg = load_config(
        args.config,
        out=args.output,
        count=args.count,
        start=args.start,
        device=args.device,
        mode=args.mode,
        variant=args.variant,
        template=args.template,
        profile=args.profile,
    )
    generate(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
