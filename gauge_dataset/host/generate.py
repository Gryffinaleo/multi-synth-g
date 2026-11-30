"""Host-side orchestration for the public dataset-generation commands."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from gauge_dataset.host.blender_backend import BackendPaths, build_blender_command
from gauge_dataset.host.degrade import degrade_dataset
from gauge_dataset.host.lfs import ensure_lfs_assets
from gauge_dataset.host.render import run_render
from gauge_dataset.synth import validate

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BASE_SCENE = ROOT / "assets" / "generated" / "gauge" / "template.blend"
BLENDER_ENTRY = ROOT / "gauge_dataset" / "synth" / "_blender_entry.py"


@dataclass(frozen=True)
class GenerationMode:
    internal_mode: str
    template: str | None
    config: str
    output: str


MODES = {
    "round_hygro": GenerationMode(
        "thermo_hygrometer", "round_hygro", "configs/generation.json", "data/high-quality/round_hygro"
    ),
    "circular_hygro": GenerationMode(
        "thermo_hygrometer", "circular_hygro", "configs/generation.json", "data/high-quality/circular_hygro"
    ),
    "digital_indicator": GenerationMode(
        "digital_indicator", "digital_indicator", "configs/generation.json", "data/high-quality/digital_indicator"
    ),
    "digital_holdout": GenerationMode(
        "digital_indicator", "digital_holdout", "configs/generation.json", "data/high-quality/digital_holdout"
    ),
    "gauge": GenerationMode("gauge", None, "configs/generation.json", "data/high-quality/gauge"),
    "digital": GenerationMode("digital", None, "configs/generation.json", "data/high-quality/digital"),
    "thermo": GenerationMode("thermometer", None, "configs/generation.json", "data/high-quality/thermo"),
    "multi": GenerationMode("multi", None, "configs/generation.json", "data/high-quality/multi"),
}
MODES["thermometer"] = MODES["thermo"]


def add_parsers(sub: argparse._SubParsersAction) -> None:
    single = sub.add_parser("export-single", help="Generate one instrument phenotype through Blender")
    single_modes = tuple(name for name in MODES if name != "multi")
    single.add_argument("--mode", required=True, choices=single_modes, help="public phenotype; thermometer aliases thermo")
    _add_generation_arguments(single)
    single.set_defaults(func=run_single)

    multi = sub.add_parser("export-multi", help="Generate the configured multi-instrument composition")
    _add_generation_arguments(multi)
    multi.set_defaults(func=run_multi)


def _add_generation_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--count", type=int, default=None, help="number of scenes (default: selected config)")
    parser.add_argument("--start", type=int, default=None, help="first seed (default: selected config)")
    parser.add_argument("--out", default=None, help="output directory (default: phenotype-specific production path)")
    parser.add_argument("--config", default=None, help="unified generation JSON (default: configs/generation.json)")
    parser.add_argument(
        "--blender",
        default=None,
        help="Blender executable on the host or inside the container (default: auto-detect or 'blender')",
    )
    parser.add_argument(
        "--blender-backend",
        choices=("local", "docker", "wsl"),
        default="local",
        help="Blender runtime: local executable, Docker container, or WSL Containers (wslc)",
    )
    parser.add_argument("--container-image", default=None, help="Blender image required by docker and wsl backends")
    parser.add_argument(
        "--container-arg",
        action="append",
        default=[],
        help="extra container-run argument; repeat or use forms such as --container-arg=--gpus=all",
    )
    parser.add_argument(
        "--device",
        type=str.lower,
        choices=("auto", "cpu", "cuda", "optix", "oneapi"),
        default=None,
        help="Cycles render device (oneAPI uses the name oneapi)",
    )
    parser.add_argument("--variant", choices=("main", "decimal"), default="main", help="pressure-dial variant")
    parser.add_argument("--no-validate", action="store_true", help="skip production annotation validation")


def run_single(args: argparse.Namespace) -> None:
    run_generation(args.mode, args)


def run_multi(args: argparse.Namespace) -> None:
    run_generation("multi", args)


def run_generation(public_mode: str, args: argparse.Namespace) -> None:
    mode = MODES[public_mode]
    profile = "thermo" if public_mode == "thermometer" else public_mode
    config = _resolve(args.config or mode.config)
    output = _resolve(args.out or mode.output)
    overlay = _read_config(config, profile)
    count = args.count if args.count is not None else int(overlay.get("count", 200))
    start = args.start if args.start is not None else int(overlay.get("start_seed", 0))
    if count <= 0:
        raise ValueError(f"count must be positive, got {count}")
    backend = args.blender_backend
    blender = find_blender(args.blender) if backend == "local" else (args.blender or "blender")
    base_scene = _resolve(str(overlay.get("base_scene", DEFAULT_BASE_SCENE)))
    for path in (config, base_scene, BLENDER_ENTRY):
        if not path.is_file():
            raise FileNotFoundError(path)
    asset_paths = [base_scene]
    asset_paths.extend(path for path in (ROOT / "assets").rglob("*") if path.is_file())
    ensure_lfs_assets(asset_paths)

    generation_args = [
        "--variant", args.variant,
        "--git-commit", "unknown", "--mode", mode.internal_mode, "--profile", profile,
        "--count", str(count), "--start", str(start),
    ]
    if mode.template:
        generation_args.extend(["--template", mode.template])
    if args.device:
        generation_args.extend(["--device", args.device])
    command = build_blender_command(
        backend,
        str(blender),
        BackendPaths(ROOT, config, base_scene, BLENDER_ENTRY, output),
        generation_args,
        container_image=args.container_image,
        container_args=args.container_arg,
    )
    output.mkdir(parents=True, exist_ok=True)

    print(f"[main] mode={public_mode} profile={profile} internal_mode={mode.internal_mode} template={mode.template or 'auto'}")
    print(f"[main] config={config} output={output} count={count} start={start}")
    print(f"[main] blender-backend={backend} blender={blender} base_scene={base_scene}")
    if backend != "local":
        print(f"[main] container-image={args.container_image}")

    log_path = output / "render.log"
    progress_path = output / "progress.json"
    progress_path.unlink(missing_ok=True)
    print(f"[main] rendering; log={log_path}")
    result = run_render(command, ROOT, log_path, progress_path, count)
    if result:
        _print_log_tail(log_path)
        raise RuntimeError(f"Blender render failed with exit code {result}; see {log_path}")
    _check_generated(output, start, count)

    print("[main] applying photometric processing")
    changed = degrade_dataset(output, config)
    print(f"[main] photometric processing complete; changed={changed}")
    if not args.no_validate:
        report = output / "validation_report.json"
        print(f"[main] validating; report={report}")
        code = validate.main(["--dataset", str(output), "--report", str(report)])
        if code:
            raise RuntimeError(f"dataset validation failed with exit code {code}; see {report}")
    print(f"[main] done; images={output / 'images'} annotations={output / 'annotations'}")


def find_blender(explicit: str | None = None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    elif os.environ.get("SYNTH_BLENDER"):
        candidates.append(Path(os.environ["SYNTH_BLENDER"]))
    else:
        discovered = shutil.which("blender") or shutil.which("blender.exe")
        if discovered:
            candidates.append(Path(discovered))
        for drive in ("D:/", "C:/"):
            candidates.append(Path(drive) / "Program Files" / "Blender Foundation" / "Blender 4.5" / "blender.exe")
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(variable)
            if base:
                root = Path(base) / "Blender Foundation"
                candidates.extend(sorted(root.glob("*/blender.exe"), reverse=True))
        candidates.extend((Path("/usr/bin/blender"), Path("/usr/local/bin/blender")))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError("Blender not found; pass --blender or set SYNTH_BLENDER")


def _check_generated(output: Path, start: int, count: int) -> None:
    missing = []
    for seed in range(start, start + count):
        suffix = f"{seed:06d}"
        if not list((output / "images").glob(f"*_{suffix}.jpg")):
            missing.append(f"image seed {seed}")
        if not list((output / "annotations").glob(f"*_{suffix}.json")):
            missing.append(f"annotation seed {seed}")
    if missing:
        _print_log_tail(output / "render.log")
        raise RuntimeError(f"render exited without complete outputs: {', '.join(missing)}")


def _print_log_tail(path: Path, lines: int = 30) -> None:
    if path.is_file():
        print(f"[main] last {lines} lines of {path}:", file=sys.stderr)
        print("\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]), file=sys.stderr)


def _read_config(path: Path, profile: str) -> dict:
    document = json.loads(path.read_text(encoding="utf-8"))
    profiles = document.get("profiles") or {}
    if not profiles:
        return document
    selected = profiles.get(profile)
    if selected is None:
        raise ValueError(f"unknown generation profile {profile!r} in {path}")
    return {**document, **selected}


def _resolve(path: str | Path) -> Path:
    candidate = Path(path)
    return candidate.resolve() if candidate.is_absolute() else (ROOT / candidate).resolve()
