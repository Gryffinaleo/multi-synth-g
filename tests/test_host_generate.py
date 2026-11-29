from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gauge_dataset.host import lfs


LFS_POINTER = (
    b"version https://git-lfs.github.com/spec/v1\n"
    b"oid sha256:afbffba96cb31653ea01d0e3d89874ba60ca6f4e6208bef7f54cbbe09435febb\n"
    b"size 1189305\n"
)


class LfsAssetTests(unittest.TestCase):
    def test_materializes_pointer_before_starting_blender(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            asset = Path(temporary_directory) / "template.blend"
            asset.write_bytes(LFS_POINTER)

            def hydrate(command, **kwargs):
                asset.write_bytes(b"BLENDER-v450")
                return subprocess.CompletedProcess(command, 0)

            with (
                mock.patch.object(lfs.shutil, "which", return_value="/usr/bin/git-lfs"),
                mock.patch.object(lfs.subprocess, "run", side_effect=hydrate) as run,
            ):
                lfs.ensure_lfs_assets([asset])

            run.assert_called_once_with(["git", "lfs", "pull"], cwd=lfs.ROOT, check=False)
            self.assertFalse(lfs.is_lfs_pointer(asset))

    def test_does_not_pull_when_asset_is_already_materialized(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            asset = Path(temporary_directory) / "template.blend"
            asset.write_bytes(b"BLENDER-v450")

            with mock.patch.object(lfs.subprocess, "run") as run:
                lfs.ensure_lfs_assets([asset])

            run.assert_not_called()

    def test_missing_git_lfs_has_actionable_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            asset = Path(temporary_directory) / "template.blend"
            asset.write_bytes(LFS_POINTER)

            with mock.patch.object(lfs.shutil, "which", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "Git LFS is required"):
                    lfs.ensure_lfs_assets([asset])

    def test_successful_pull_must_replace_pointer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            asset = Path(temporary_directory) / "template.blend"
            asset.write_bytes(LFS_POINTER)

            with (
                mock.patch.object(lfs.shutil, "which", return_value="/usr/bin/git-lfs"),
                mock.patch.object(
                    lfs.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess(["git", "lfs", "pull"], 0),
                ),
            ):
                with self.assertRaisesRegex(RuntimeError, "still Git LFS pointer files"):
                    lfs.ensure_lfs_assets([asset])


if __name__ == "__main__":
    unittest.main()
