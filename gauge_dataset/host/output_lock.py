"""Prevent concurrent generation commands from sharing an output directory."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path


def _acquire(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def output_lock(output_dir: Path):
    """Hold an operating-system lock for the complete generation command."""
    output_dir.mkdir(parents=True, exist_ok=True)
    handle = (output_dir / ".generation.lock").open("a+b")
    try:
        _acquire(handle)
    except (BlockingIOError, OSError) as error:
        handle.close()
        raise RuntimeError(f"another generator is using output directory: {output_dir}") from error
    try:
        handle.seek(0)
        handle.truncate()
        handle.write(f"{os.getpid()}\n".encode("ascii"))
        handle.flush()
        yield
    finally:
        try:
            _release(handle)
        finally:
            handle.close()
