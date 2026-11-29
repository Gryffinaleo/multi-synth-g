"""Host-side orchestration for complete synthetic dataset builds.

The Blender pipelines own scene generation and per-seed checkpoints. This module
owns configuration defaults, backend execution, derived assets, photometric
degradation, and final validation, with heavy image imports deferred to stages.
"""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Callable

from gauge_dataset.host.backends import (
    BuildError,
    RenderBackend,
    RenderRequest,
    SUPPORTED_ENGINES,
    build_render_command,
    ensure_container_image,
    resolve_backend,
)
from gauge_dataset.synth.config import SUPPORTED_DEVICES, SUPPORTED_VARIANTS
from gauge_dataset.synth_assets.config import MODES

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path("configs/synth.json")
DEFAULT_ASSET_CONFIG = Path("configs/synth_assets.json")
BASE_SCENE = Path("assets/blender_project/pointer-gauge.blend")
LEGACY_ENTRY = Path("gauge_dataset/synth/_blender_entry.py")
ASSET_ENTRY = Path("gauge_dataset/synth_assets/_blender_entry.py")
ASSET_FREE_MODES = {"digital", "thermometer", "thermo_hygrometer", "digital_indicator"}


@dataclass(frozen=True)
class BuildOptions:
    """User-facing build options; ``None`` means read the generation config."""

    mode: str | None = None
    template: str | None = None
    config: Path | None = None
    count: int | None = None
    start: int | None = None
    out: Path | None = None
    engine: str = "auto"
    blender: str | None = None
    device: str | None = None
    variant: str = "main"
    no_validate: bool = False


@dataclass(frozen=True)
class ResolvedBuild:
    """A validated build with repository-absolute paths and config defaults."""

    repo_root: Path
    options: BuildOptions
    config: Path
    output: Path
    entry: Path
    scene: Path
    config_data: dict
    count: int
    start: int
    device: str
    commit: str

    def render_request(self) -> RenderRequest:
        return RenderRequest(
            repo_root=self.repo_root,
            config=self.config,
            output=self.output,
            entry=self.entry,
            scene=self.scene,
            variant=self.options.variant,
            commit=self.commit,
            mode=self.options.mode,
            template=self.options.template,
            count=self.count,
            start=self.start,
            device=self.device,
        )


def _repository_path(root: Path, path: str | Path) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else root / candidate


def _current_commit(repo_root: Path) -> str:
    configured = os.environ.get("SYNTH_GIT_COMMIT")
    if configured:
        return configured
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return result.stdout.strip() or "unknown"


def resolve_build(options: BuildOptions, *, repo_root: Path = REPO_ROOT) -> ResolvedBuild:
    """Resolve config and CLI overrides without selecting a render backend."""
    repo_root = Path(repo_root)
    if options.mode is not None and options.mode not in MODES:
        raise ValueError(f"unknown mode {options.mode!r}; choose from {', '.join(MODES)}")
    if options.template and options.mode not in {"thermo_hygrometer", "digital_indicator"}:
        raise ValueError("--template requires --mode thermo_hygrometer or --mode digital_indicator")
    if options.variant not in SUPPORTED_VARIANTS:
        raise ValueError(f"unknown variant {options.variant!r}; choose from {', '.join(SUPPORTED_VARIANTS)}")
    if options.device is not None and options.device not in SUPPORTED_DEVICES:
        raise ValueError(f"unknown device {options.device!r}; choose from {', '.join(SUPPORTED_DEVICES)}")

    config_option = options.config
    if config_option is None:
        config_option = DEFAULT_ASSET_CONFIG if options.mode else DEFAULT_CONFIG
    config = _repository_path(repo_root, config_option)
    try:
        config_data = json.loads(config.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"generation config not found: {config}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in generation config {config}: {exc}") from exc
    if not isinstance(config_data, dict):
        raise ValueError(f"generation config must contain a JSON object: {config}")

    count = int(options.count if options.count is not None else config_data.get("count", 200))
    start = int(options.start if options.start is not None else config_data.get("start_seed", 0))
    if count <= 0:
        raise ValueError(f"count must be positive, got {count}")
    if start < 0:
        raise ValueError(f"start must be non-negative, got {start}")

    if options.out is not None:
        output_option = options.out
    elif options.mode:
        outputs = config_data.get("mode_outputs") or {}
        output_option = outputs.get(options.mode) or Path(config_data.get("output", "data/raw/synth")) / options.mode
    else:
        output_option = config_data.get("output", "data/raw/synth")
    output = _repository_path(repo_root, output_option)
    device = options.device or str(config_data.get("device", "auto")).lower()
    if device not in SUPPORTED_DEVICES:
        raise ValueError(f"unknown configured device {device!r}; choose from {', '.join(SUPPORTED_DEVICES)}")
    entry = ASSET_ENTRY if options.mode else LEGACY_ENTRY
    return ResolvedBuild(
        repo_root=repo_root,
        options=options,
        config=config,
        output=output,
        entry=repo_root / entry,
        scene=repo_root / BASE_SCENE,
        config_data=config_data,
        count=count,
        start=start,
        device=device,
        commit=_current_commit(repo_root),
    )


def prepare_assets(resolved: ResolvedBuild) -> None:
    from gauge_dataset.host.assets import clean_dial_textures

    asset_root = _repository_path(resolved.repo_root, resolved.config_data.get("asset_root", "assets"))
    output = resolved.repo_root / "outputs" / "synth_assets"
    written = clean_dial_textures(asset_root, output)
    print(f"[build-dataset] prepared {len(written)} cleaned dial texture(s)", flush=True)


def degrade_images(resolved: ResolvedBuild) -> None:
    if not resolved.config_data.get("degradation"):
        print("[build-dataset] degradation skipped (empty config)", flush=True)
        return
    from gauge_dataset.host.degrade import degrade_dataset

    changed = degrade_dataset(resolved.output, resolved.config)
    print(f"[build-dataset] degraded {changed} image(s)", flush=True)


def validate_images(resolved: ResolvedBuild) -> None:
    from gauge_dataset.synth.validate import validate_dataset

    report = resolved.output / "validation_report.json"
    summary = validate_dataset(resolved.output, report=report)
    if summary["failed"]:
        raise BuildError(
            f"validation failed for {summary['failed']} of {summary['files']} scene(s); see {report}"
        )
    print(f"[build-dataset] validated {summary['ok']} scene(s)", flush=True)


def _progress_line(progress_path: Path) -> str | None:
    try:
        data = json.loads(progress_path.read_text(encoding="utf-8"))
        width = 28
        filled = int(width * float(data.get("percent", 0.0)) / 100.0)
        bar = "#" * filled + "-" * (width - filled)
        return (
            f"[{bar}] {data.get('done', 0)}/{data.get('total', 0)} "
            f"{float(data.get('percent', 0.0)):5.1f}% "
            f"elapsed {float(data.get('elapsed_s', 0.0)):7.1f}s "
            f"eta {float(data.get('eta_s', 0.0)):7.1f}s {data.get('status', 'rendering')}"
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def _log_tail(log_path: Path, lines: int = 30) -> str:
    try:
        with log_path.open(encoding="utf-8", errors="replace") as stream:
            return "".join(deque(stream, maxlen=lines)).rstrip()
    except OSError as exc:
        return f"could not read render log: {exc}"


def run_render_command(
    command: list[str],
    output_dir: Path,
    backend: RenderBackend,
    *,
    popen: Callable = subprocess.Popen,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Run Blender, mirror checkpoint progress, and include log context on failure."""
    log_path = output_dir / "render.log"
    progress_path = output_dir / "progress.json"
    last_line = None

    def show_progress() -> None:
        nonlocal last_line
        line = _progress_line(progress_path)
        if line and line != last_line:
            print(line, flush=True)
            last_line = line

    ensure_container_image(backend)
    with log_path.open("a", encoding="utf-8") as log:
        try:
            process = popen(command, stdout=log, stderr=subprocess.STDOUT, cwd=REPO_ROOT)
            while process.poll() is None:
                show_progress()
                sleep(1.0)
            show_progress()
        except KeyboardInterrupt as exc:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            if backend.is_container and "--name" in command:
                name = command[command.index("--name") + 1]
                subprocess.run([backend.executable, "rm", "-f", name], capture_output=True)
            raise BuildError("render interrupted", exit_code=130) from exc
        except OSError as exc:
            raise BuildError(f"could not start render backend {command[0]!r}: {exc}") from exc
    return_code = process.returncode
    if return_code:
        tail = _log_tail(log_path)
        raise BuildError(
            f"render failed with exit code {return_code}; log: {log_path}\n{tail}",
            exit_code=return_code,
        )
    images = len(list((output_dir / "images").glob("*.jpg")))
    print(f"[build-dataset] rendered {images} image(s) -> {output_dir}", flush=True)


def _run_stage(name: str, action: Callable, *args) -> None:
    try:
        action(*args)
    except BuildError:
        raise
    except ImportError as exc:
        raise BuildError(
            f"{name} failed: {exc}; activate the project environment and run "
            "python -m pip install -r requirements.txt"
        ) from exc
    except Exception as exc:
        raise BuildError(f"{name} failed: {exc}") from exc


def _render_failure_counts(output: Path) -> tuple[int, int | None]:
    try:
        stats = json.loads((output / "stats.json").read_text(encoding="utf-8"))
        recorded = len(stats.get("failures") or [])
    except (OSError, ValueError, TypeError, AttributeError):
        recorded = 0
    try:
        progress = json.loads((output / "progress.json").read_text(encoding="utf-8"))
        reported = int(progress.get("failures", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        reported = None
    return recorded, reported


def build_dataset(
    options: BuildOptions,
    *,
    repo_root: Path = REPO_ROOT,
    backend_resolver: Callable = resolve_backend,
    render_runner: Callable = run_render_command,
    asset_preparer: Callable = prepare_assets,
    degrader: Callable = degrade_images,
    validator: Callable = validate_images,
) -> ResolvedBuild:
    """Run asset preparation, rendering, degradation, and optional validation."""
    resolved = resolve_build(options, repo_root=repo_root)
    backend = backend_resolver(engine=options.engine, blender=options.blender)
    if not resolved.scene.is_file():
        raise BuildError(f"missing Blender scene: {resolved.scene}")
    resolved.output.mkdir(parents=True, exist_ok=True)
    previous_failures, _ = _render_failure_counts(resolved.output)
    (resolved.output / "render.log").write_text("", encoding="utf-8")
    progress = resolved.output / "progress.json"
    if progress.exists():
        progress.unlink()

    print(
        f"[build-dataset] engine={backend.engine} mode={options.mode or 'legacy'} "
        f"config={resolved.config} out={resolved.output} count={resolved.count} start={resolved.start}",
        flush=True,
    )
    if options.mode in ASSET_FREE_MODES:
        print(f"[build-dataset] asset preparation skipped for mode={options.mode}", flush=True)
    else:
        print("[build-dataset] preparing synthetic assets", flush=True)
        _run_stage("asset preparation", asset_preparer, resolved)

    command = build_render_command(backend, resolved.render_request())
    print(f"[build-dataset] rendering; log: {resolved.output / 'render.log'}", flush=True)
    _run_stage("render", render_runner, command, resolved.output, backend)
    recorded_failures, reported_failures = _render_failure_counts(resolved.output)
    baseline = 0 if recorded_failures < previous_failures else previous_failures
    total_failures = max(recorded_failures, reported_failures or 0)
    if total_failures > baseline:
        raise BuildError(
            f"render recorded {total_failures - baseline} new seed failure(s); "
            f"see {resolved.output / 'stats.json'} and {resolved.output / 'render.log'}; "
            "rerunning resumes missing scenes"
        )
    print("[build-dataset] applying photometric degradation", flush=True)
    _run_stage("degradation", degrader, resolved)
    if not options.no_validate:
        print("[build-dataset] validating dataset", flush=True)
        _run_stage("validation", validator, resolved)
    print(
        f"[build-dataset] done; images={resolved.output / 'images'} "
        f"annotations={resolved.output / 'annotations'} manifest={resolved.output / 'manifest.jsonl'}",
        flush=True,
    )
    return resolved


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register generation options on a standalone or subcommand parser."""
    parser.add_argument("--mode", choices=MODES, help="asset composition; omit for the legacy mixed pipeline")
    parser.add_argument("--template", help="explicit thermo_hygrometer or digital_indicator template")
    parser.add_argument("--config", type=Path, help="generation JSON (default depends on --mode)")
    parser.add_argument("--count", type=int, help="number of seed positions to process (default: config count)")
    parser.add_argument("--start", type=int, help="first seed (default: config start_seed)")
    parser.add_argument("--out", type=Path, help="output directory (default: config mode_outputs/output)")
    parser.add_argument(
        "--engine", choices=SUPPORTED_ENGINES, default=os.environ.get("SYNTH_ENGINE", "auto"),
        help="render backend (default: auto = WSLc, Docker, then local Blender)",
    )
    parser.add_argument(
        "--blender", default=os.environ.get("SYNTH_BLENDER"),
        help="local Blender executable; implies --engine blender",
    )
    parser.add_argument("--device", choices=SUPPORTED_DEVICES, help="Cycles device (default: config)")
    parser.add_argument("--variant", choices=SUPPORTED_VARIANTS, default="main", help="pressure-dial variant")
    parser.add_argument("--no-validate", action="store_true", help="skip final dataset validation")


def build_parser() -> argparse.ArgumentParser:
    """Build the compatibility parser used by the installed build script."""
    parser = argparse.ArgumentParser(
        prog="gauge-dataset-build",
        description="Generate, degrade, and validate a synthetic gauge dataset",
    )
    add_arguments(parser)
    return parser


def add_parsers(subparsers: argparse._SubParsersAction) -> None:
    """Register the unified ``generate`` subcommand."""
    parser = subparsers.add_parser(
        "generate",
        help="Generate, degrade, and validate a synthetic dataset",
        description="Generate, degrade, and validate a synthetic gauge dataset",
    )
    add_arguments(parser)
    parser.set_defaults(func=run_from_args)


def options_from_args(args: argparse.Namespace) -> BuildOptions:
    """Convert parsed CLI arguments into generation options."""
    return BuildOptions(
        mode=args.mode,
        template=args.template,
        config=args.config,
        count=args.count,
        start=args.start,
        out=args.out,
        engine=args.engine,
        blender=args.blender,
        device=args.device,
        variant=args.variant,
        no_validate=args.no_validate,
    )


def run_from_args(args: argparse.Namespace) -> int:
    """Run a generation request parsed by either public CLI."""
    try:
        build_dataset(options_from_args(args))
    except (BuildError, ValueError) as exc:
        print(f"[build-dataset][error] {exc}", file=sys.stderr)
        return exc.exit_code if isinstance(exc, BuildError) else 1
    except KeyboardInterrupt:
        print("[build-dataset][error] interrupted", file=sys.stderr)
        return 130
    return 0


def main(argv: list[str] | None = None) -> int:
    return run_from_args(build_parser().parse_args(argv))
