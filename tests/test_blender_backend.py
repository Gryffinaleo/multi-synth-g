from __future__ import annotations

import unittest
from pathlib import PurePosixPath, PureWindowsPath
from unittest import mock

from gauge_dataset.host import blender_backend


class BlenderBackendTests(unittest.TestCase):
    def test_local_backend_preserves_direct_blender_command(self) -> None:
        paths = self.paths(PurePosixPath("/repo"))

        command = blender_backend.build_blender_command(
            "local",
            "/usr/bin/blender",
            paths,
            ["--variant", "main", "--mode", "multi"],
        )

        self.assertEqual(
            command,
            [
                "/usr/bin/blender",
                "-b",
                "/repo/assets/generated/gauge/template.blend",
                "-noaudio",
                "--python-exit-code",
                "1",
                "-P",
                "/repo/gauge_dataset/synth_assets/_blender_entry.py",
                "--",
                "--config",
                "/repo/configs/generation.json",
                "--out",
                "/repo/data/raw/multi",
                "--variant",
                "main",
                "--mode",
                "multi",
            ],
        )

    def test_docker_backend_mounts_repository_and_rewrites_paths(self) -> None:
        paths = self.paths(PurePosixPath("/repo"))

        with mock.patch.object(blender_backend, "find_container_runtime", return_value="/usr/bin/docker"):
            command = blender_backend.build_blender_command(
                "docker",
                "blender",
                paths,
                ["--mode", "multi"],
                container_image="example/blender:4.5",
                container_args=["--gpus=all"],
            )

        self.assertEqual(
            command[:13],
            [
                "/usr/bin/docker",
                "run",
                "--rm",
                "--volume",
                "/repo:/workspace/multi-synth-g",
                "--workdir",
                "/workspace/multi-synth-g",
                "--gpus=all",
                "--entrypoint",
                "blender",
                "example/blender:4.5",
                "-b",
                "/workspace/multi-synth-g/assets/generated/gauge/template.blend",
            ],
        )
        self.assertIn("/workspace/multi-synth-g/configs/generation.json", command)
        self.assertIn("/workspace/multi-synth-g/data/raw/multi", command)

    def test_wsl_backend_uses_wslc_and_windows_source_path(self) -> None:
        root = PureWindowsPath(r"E:\tasks\Multi-SynthG")
        paths = self.paths(root)

        with mock.patch.object(blender_backend, "find_container_runtime", return_value=r"C:\Program Files\WSL\wslc.exe"):
            command = blender_backend.build_blender_command(
                "wsl",
                "blender",
                paths,
                ["--mode", "multi"],
                container_image="example/blender:4.5",
            )

        self.assertEqual(command[0], r"C:\Program Files\WSL\wslc.exe")
        self.assertIn(r"E:\tasks\Multi-SynthG:/workspace/multi-synth-g", command)
        self.assertIn("/workspace/multi-synth-g/configs/generation.json", command)

    def test_container_backend_requires_image(self) -> None:
        with self.assertRaisesRegex(ValueError, "--container-image is required"):
            blender_backend.build_blender_command(
                "docker",
                "blender",
                self.paths(PurePosixPath("/repo")),
                [],
            )

    def test_container_backend_rejects_output_outside_repository(self) -> None:
        root = PurePosixPath("/repo")
        paths = self.paths(root)
        paths = blender_backend.BackendPaths(
            root=root,
            config=paths.config,
            base_scene=paths.base_scene,
            entry=paths.entry,
            output=PurePosixPath("/outside/output"),
        )

        with self.assertRaisesRegex(ValueError, "must be inside the repository"):
            blender_backend.build_blender_command(
                "docker",
                "blender",
                paths,
                [],
                container_image="example/blender:4.5",
            )

    @staticmethod
    def paths(root) -> blender_backend.BackendPaths:
        return blender_backend.BackendPaths(
            root=root,
            config=root / "configs/generation.json",
            base_scene=root / "assets/generated/gauge/template.blend",
            entry=root / "gauge_dataset/synth_assets/_blender_entry.py",
            output=root / "data/raw/multi",
        )


if __name__ == "__main__":
    unittest.main()
