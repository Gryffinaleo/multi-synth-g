"""Standalone synthetic dataset generation, degradation, validation and label export."""
from __future__ import annotations

import argparse

from gauge_dataset import export
from gauge_dataset.host import degrade, generate, review
from gauge_dataset.synth import validate


class _ArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="gauge-dataset")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_ArgumentParser)
    export.add_parsers(sub)
    generate.add_parsers(sub)
    degrade.add_parser(sub)
    review.add_parser(sub)
    check = sub.add_parser("validate", help="Validate canonical synthetic annotations")
    check.add_argument("--dataset", default="dataset/raw/synth")
    check.add_argument("--annotations", default=None)
    check.add_argument("--report", default=None)
    check.set_defaults(func=_run_validation)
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
