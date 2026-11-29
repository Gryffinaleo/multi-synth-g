"""Render-backend discovery and Blender command construction.

This module is dependency-light and contains no scene-generation logic. All
commands use argument lists so Windows paths with spaces are passed literally.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path, PurePath
import shutil
import subprocess
from typing import Callable, Mapping

SUPPORTED_ENGINES = ("auto", "wslc", "docker", "blender")
DEFAULT_BLENDER_IMAGE = "docker.m.daocloud.io/linuxserver/blender:4.1.1"


class BuildError(RuntimeError):
    """An actionable dataset-build failure."""

    def __init__(self, message: str, *, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = int(exit_code)


@dataclass(frozen=True)
class RenderBackend:
    """A resolved local Blender executable or container engine."""

    engine: str
    executable: str
    image: str | None = None

    @property
    def is_container(self) -> bool:
        return self.engine in {"docker", "wslc"}


@dataclass(frozen=True)
class RenderRequest:
    """All paths and overrides needed by either Blender entry script."""

    repo_root: Path
    config: Path
    output: Path
    entry: Path
    scene: Path
    variant: str
    commit: str
    mode: str | None = None
    template: str | None = None
    count: int | None = None
    start: int | None = None
    device: str | None = None


def _common_executables(name: str, environ: Mapping[str, str]) -> list[str]:
    program_files = environ.get("ProgramFiles", "C:/Program Files")
    if name == "wslc":
        return [f"{program_files}/WSL/wslc.exe"]
    if name == "docker":
        return [f"{program_files}/Docker/Docker/resources/bin/docker.exe"]
    versions = ("5.0", "4.5", "4.4", "4.3", "4.2", "4.1")
    local = environ.get("LOCALAPPDATA")
    candidates = [
        f"{program_files}/Blender Foundation/Blender {version}/blender.exe"
        for version in versions
    ]
    if local:
        candidates.extend(
            f"{local}/Programs/Blender Foundation/Blender {version}/blender.exe"
            for version in versions
        )
    candidates.extend((
        "/usr/bin/blender",
        "/usr/local/bin/blender",
        "/snap/bin/blender",
        "/opt/blender/blender",
        "/Applications/Blender.app/Contents/MacOS/Blender",
    ))
    return candidates


def _find_executable(
    name: str,
    *,
    which: Callable[[str], str | None],
    exists: Callable[[str], bool],
    environ: Mapping[str, str],
) -> str | None:
    for candidate in (name, f"{name}.exe"):
        found = which(candidate)
        if found:
            return found
    return next((path for path in _common_executables(name, environ) if exists(path)), None)


def resolve_backend(
    engine: str = "auto",
    blender: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    exists: Callable[[str], bool] | None = None,
) -> RenderBackend:
    """Resolve ``auto`` as WSLc, Docker, then local Blender, like the old Shell."""
    environ = os.environ if environ is None else environ
    exists = (lambda path: Path(path).is_file()) if exists is None else exists
    engine = str(engine).lower()
    if engine not in SUPPORTED_ENGINES:
        raise BuildError(f"unknown engine {engine!r}; choose from {', '.join(SUPPORTED_ENGINES)}")
    image = environ.get("SYNTH_IMAGE", DEFAULT_BLENDER_IMAGE)
    if blender:
        found = which(blender) or (blender if exists(blender) else None)
        if not found:
            raise BuildError(f"Blender is not executable: {blender}; pass --blender with an executable path")
        return RenderBackend("blender", found)
    if engine == "auto":
        for candidate in ("wslc", "docker"):
            found = _find_executable(candidate, which=which, exists=exists, environ=environ)
            if found:
                return RenderBackend(candidate, found, image)
        found = _find_executable("blender", which=which, exists=exists, environ=environ)
        if found:
            return RenderBackend("blender", found)
        raise BuildError(
            "no render backend found; install Blender 4.1+ or Docker/WSLc, "
            "or pass --blender /path/to/blender"
        )
    found = _find_executable(engine, which=which, exists=exists, environ=environ)
    if not found:
        hint = "pass --blender /path/to/blender" if engine == "blender" else f"install {engine} or use --engine blender"
        raise BuildError(f"render backend {engine!r} was not found; {hint}")
    return RenderBackend(engine, found, None if engine == "blender" else image)


def container_path(path: PurePath, repo_root: PurePath) -> str:
    """Map a repository path to ``/work`` without depending on the host OS."""
    candidate = path if path.is_absolute() else repo_root / path
    if ".." in candidate.parts:
        raise ValueError(f"path outside the repository cannot be mounted: {path}")
    try:
        relative = candidate.relative_to(repo_root)
    except ValueError as exc:
        raise ValueError(f"path outside the repository cannot be mounted: {path}") from exc
    suffix = relative.as_posix()
    return "/work" if suffix == "." else f"/work/{suffix}"


def _blender_arguments(request: RenderRequest, paths: Callable[[Path], str]) -> list[str]:
    arguments = [
        "-b", paths(request.scene),
        "-noaudio", "--python-exit-code", "1",
        "-P", paths(request.entry),
        "--",
        "--config", paths(request.config),
        "--out", paths(request.output),
        "--variant", request.variant,
        "--git-commit", request.commit,
    ]
    if request.device:
        arguments.extend(("--device", request.device))
    if request.count is not None:
        arguments.extend(("--count", str(request.count)))
    if request.start is not None:
        arguments.extend(("--start", str(request.start)))
    if request.mode:
        arguments.extend(("--mode", request.mode))
    if request.template:
        arguments.extend(("--template", request.template))
    return arguments


def ensure_container_image(backend: RenderBackend, *, runner: Callable = subprocess.run) -> None:
    """Ensure the configured image exists locally, pulling it only when absent."""
    if not backend.is_container:
        return
    image = backend.image or DEFAULT_BLENDER_IMAGE
    inspected = runner(
        [backend.executable, "image", "inspect", image],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if inspected.returncode == 0:
        return
    print(f"[build-dataset] pulling container image {image}", flush=True)
    pulled = runner([backend.executable, "pull", image])
    if pulled.returncode:
        raise BuildError(
            f"container image pull failed for {image}; check SYNTH_IMAGE, the registry, and network access",
            exit_code=pulled.returncode,
        )


def build_render_command(
    backend: RenderBackend,
    request: RenderRequest,
    *,
    container_name: str | None = None,
) -> list[str]:
    """Construct a local headless Blender or containerized Blender command."""
    if backend.engine == "blender":
        return [backend.executable, *_blender_arguments(request, lambda path: str(path))]
    if not backend.is_container:
        raise BuildError(f"unsupported resolved backend: {backend.engine}")
    container_name = container_name or f"synth-render-{os.getpid()}"
    command = [backend.executable, "run", "--rm", "--name", container_name]
    if backend.engine == "docker" and request.device in {"cuda", "optix"}:
        command.extend(("--gpus", "all"))
    command.extend((
        "-v", f"{request.repo_root.as_posix()}:/work",
        "--entrypoint", "/usr/bin/blender",
        backend.image or DEFAULT_BLENDER_IMAGE,
    ))
    command.extend(_blender_arguments(request, lambda path: container_path(path, request.repo_root)))
    return command
