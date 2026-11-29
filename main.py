"""Unified CLI for dataset generation, validation, and label export."""
from __future__ import annotations

import argparse

from gauge_dataset import export
from gauge_dataset.host import cli as host_cli
from gauge_dataset.host import generation
from gauge_dataset.synth import validate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python main.py",
        description="Generate, validate, and export multi-instrument synthetic datasets",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    generation.add_parsers(sub)
    check = sub.add_parser("validate", help="Validate canonical synthetic annotations")
    check.add_argument("--dataset", default="data/raw/synth")
    check.add_argument("--annotations", default=None)
    check.add_argument("--report", default=None)
    check.set_defaults(func=_run_validation)
    export.add_parsers(sub)
    host_cli.add_parsers(sub)
    return parser


def _run_validation(args) -> None:
    argv = ["--dataset", args.dataset]
    if args.annotations:
        argv.extend(["--annotations", args.annotations])
    if args.report:
        argv.extend(["--report", args.report])
    code = validate.main(argv)
    if code:
        raise SystemExit(code)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = args.func(args)
    return int(result or 0)


if __name__ == "__main__":
    raise SystemExit(main())
