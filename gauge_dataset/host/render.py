"""Run Blender while exposing its file-backed progress on the host terminal."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from tqdm import tqdm


def _blender_environment() -> dict[str, str]:
    env = os.environ.copy()
    conda_prefix = env.get("CONDA_PREFIX")
    if not conda_prefix or not env.get("LD_LIBRARY_PATH"):
        return env
    conda_lib = os.path.normpath(str(Path(conda_prefix) / "lib"))
    paths = [
        path for path in env["LD_LIBRARY_PATH"].split(os.pathsep)
        if path and os.path.normpath(path) != conda_lib
    ]
    if paths:
        env["LD_LIBRARY_PATH"] = os.pathsep.join(paths)
    else:
        env.pop("LD_LIBRARY_PATH")
    return env


def run_render(command: list[str], cwd: Path, log_path: Path, progress_path: Path, total: int) -> int:
    """Keep Blender output in its log and display scene progress with tqdm."""
    with log_path.open("w", encoding="utf-8") as log, tqdm(
        total=total, desc="render", unit="scene", dynamic_ncols=True
    ) as bar:
        process = subprocess.Popen(
            command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, env=_blender_environment()
        )
        return monitor_render(process, progress_path, total, bar)


def monitor_render(process, progress_path: Path, total: int, bar, poll_interval: float = 1.0) -> int:
    """Poll Blender's progress JSON until the process exits."""
    completed = 0
    previous_postfix = None
    while True:
        try:
            returncode = process.wait(timeout=poll_interval)
        except subprocess.TimeoutExpired:
            returncode = None

        payload = _read_progress(progress_path)
        if payload:
            try:
                reported = int(payload.get("done", completed))
            except (TypeError, ValueError):
                reported = completed
            reported = max(completed, min(total, reported))
            if reported > completed:
                bar.update(reported - completed)
                completed = reported

            postfix = (
                f"{payload.get('status', 'rendering')}; "
                f"seed={payload.get('last_seed', '-')}; failed={payload.get('failures', 0)}"
            )
            if postfix != previous_postfix:
                bar.set_postfix_str(postfix)
                previous_postfix = postfix

        if returncode is not None:
            return returncode


def _read_progress(path: Path) -> dict | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None
