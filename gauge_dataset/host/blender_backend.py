"""Build local, Docker, or WSL Containers (wslc) Blender commands."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath


CONTAINER_ROOT = PurePosixPath("/workspace/multi-synth-g")


@dataclass(frozen=True)
class BackendPaths:
    root: PurePath
    config: PurePath
    base_scene: PurePath
    entry: PurePath
    output: PurePath


def build_blender_command(
    backend: str,
    executable: str,
    paths: BackendPaths,
    generation_args: list[str],
    device: str | None = None,
) -> list[str]:
    """Build one process command without changing host-side output paths."""
    if backend == "local":
        return [executable, *_blender_arguments(paths, generation_args)]
    if backend not in ("docker", "wslc"):
        raise ValueError(f"unknown Blender backend: {backend}")

    container_paths = BackendPaths(
        root=CONTAINER_ROOT,
        config=_container_path(paths.config, paths.root),
        base_scene=_container_path(paths.base_scene, paths.root),
        entry=_container_path(paths.entry, paths.root),
        output=_container_path(paths.output, paths.root),
    )
    runtime = find_container_runtime(backend)
    image = find_container_image(runtime)
    source = str(paths.root)
    return [
        runtime,
        "run",
        "--rm",
        "--volume",
        f"{source}:{CONTAINER_ROOT}",
        "--workdir",
        str(CONTAINER_ROOT),
        *(("--gpus", "all") if str(device or "auto").lower() != "cpu" else ()),
        "--entrypoint",
        executable,
        image,
        *_blender_arguments(container_paths, generation_args),
    ]


def find_container_runtime(backend: str) -> str:
    if backend == "docker":
        executable = shutil.which("docker")
        if executable:
            return executable
        raise FileNotFoundError("Docker not found; install Docker or use --blender-backend local")
    if backend == "wslc":
        candidates = [shutil.which("wslc"), shutil.which("wslc.exe")]
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        candidates.append(str(Path(program_files) / "WSL" / "wslc.exe"))
        for candidate in candidates:
            if candidate and Path(candidate).is_file():
                return str(Path(candidate).resolve())
        raise FileNotFoundError("wslc not found; install WSL Containers or use --blender-backend local")
    raise ValueError(f"unknown container backend: {backend}")


def find_container_image(runtime: str) -> str:
    result = subprocess.run(
        [runtime, "images", "--format", "json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"failed to list container images with {runtime}: {result.stderr.strip()}")
    candidates = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        repository = str(item.get("Repository") or "")
        tag = str(item.get("Tag") or "")
        match = re.fullmatch(r"(\d+)\.(\d+)(?:\.(\d+))?", tag)
        if repository.rsplit("/", 1)[-1] != "blender" or match is None:
            continue
        version = tuple(int(part or 0) for part in match.groups())
        if version >= (4, 5):
            candidates.append((version, f"{repository}:{tag}"))
    if not candidates:
        raise FileNotFoundError(
            f"no local Blender 4.5+ image found with {runtime}; pull a version-tagged image first"
        )
    return max(candidates)[1]


def _blender_arguments(paths: BackendPaths, generation_args: list[str]) -> list[str]:
    return [
        "-b",
        str(paths.base_scene),
        "-noaudio",
        "--python-exit-code",
        "1",
        "-P",
        str(paths.entry),
        "--",
        "--config",
        str(paths.config),
        "--output",
        str(paths.output),
        *generation_args,
    ]


def _container_path(path: PurePath, root: PurePath) -> PurePosixPath:
    try:
        relative = path.relative_to(root)
    except ValueError:
        raise ValueError(f"container paths must be inside the repository: {path}") from None
    return CONTAINER_ROOT / PurePosixPath(relative.as_posix())
