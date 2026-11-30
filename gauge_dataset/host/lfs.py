"""Materialize Git LFS assets before passing them to Blender."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LFS_POINTER_HEADER = b"version https://git-lfs.github.com/spec/v1\n"


def is_lfs_pointer(path: Path) -> bool:
    """Return whether a file is an unresolved Git LFS pointer."""
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(len(LFS_POINTER_HEADER)) == LFS_POINTER_HEADER


def ensure_lfs_assets(paths: list[Path]) -> None:
    """Pull repository LFS objects when any required asset is a pointer."""
    pointers = [path for path in paths if is_lfs_pointer(path)]
    if not pointers:
        return
    if shutil.which("git-lfs") is None:
        names = ", ".join(str(path) for path in pointers)
        raise RuntimeError(
            f"Git LFS is required to materialize: {names}. "
            "Install Git LFS, run 'git lfs install && git lfs pull', and retry."
        )

    print(f"[main] pulling Git LFS assets ({len(pointers)} pointer files detected)")
    result = subprocess.run(["git", "lfs", "pull"], cwd=ROOT, check=False)
    if result.returncode:
        raise RuntimeError(
            f"Git LFS pull failed with exit code {result.returncode}; "
            "run 'git lfs pull' in the repository and retry."
        )

    unresolved = [path for path in pointers if is_lfs_pointer(path)]
    if unresolved:
        names = ", ".join(str(path) for path in unresolved)
        raise RuntimeError(f"assets are still Git LFS pointer files after pull: {names}")
