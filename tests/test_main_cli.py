"""Unit tests for the unified host-side command-line interface."""
from __future__ import annotations

from contextlib import redirect_stderr
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import main as main_cli
from gauge_dataset.host import generation
from gauge_dataset.host.backends import BuildError


class MainCliTests(unittest.TestCase):
    """Exercise CLI dispatch without starting Blender or reading datasets."""

    def test_generate_forwards_all_options(self) -> None:
        with patch.object(generation, "build_dataset") as build_dataset:
            result = main_cli.main(
                [
                    "generate",
                    "--mode",
                    "digital_indicator",
                    "--template",
                    "digital_indicator",
                    "--config",
                    "configs/phase2_review.json",
                    "--count",
                    "2",
                    "--start",
                    "2101",
                    "--out",
                    "data/raw/test-digital-indicator",
                    "--engine",
                    "blender",
                    "--blender",
                    "blender.exe",
                    "--device",
                    "cpu",
                    "--variant",
                    "main",
                    "--no-validate",
                ]
            )

        self.assertEqual(result, 0)
        build_dataset.assert_called_once_with(
            generation.BuildOptions(
                mode="digital_indicator",
                template="digital_indicator",
                config=Path("configs/phase2_review.json"),
                count=2,
                start=2101,
                out=Path("data/raw/test-digital-indicator"),
                engine="blender",
                blender="blender.exe",
                device="cpu",
                variant="main",
                no_validate=True,
            )
        )

    def test_generate_accepts_every_documented_mode(self) -> None:
        documented_modes = (
            "gauge",
            "digital",
            "thermometer",
            "thermo_hygrometer",
            "digital_indicator",
            "multi",
        )
        with patch.object(generation, "build_dataset") as build_dataset:
            for mode in documented_modes:
                with self.subTest(mode=mode):
                    result = main_cli.main(
                        [
                            "generate",
                            "--mode",
                            mode,
                            "--count",
                            "1",
                            "--out",
                            f"data/raw/test-{mode}",
                        ]
                    )
                    self.assertEqual(result, 0)

        self.assertEqual(
            [call.args[0].mode for call in build_dataset.call_args_list],
            list(documented_modes),
        )

    def test_generate_preserves_build_error_exit_code(self) -> None:
        stderr = io.StringIO()
        with (
            patch.object(
                generation,
                "build_dataset",
                side_effect=BuildError("render failed", exit_code=7),
            ),
            redirect_stderr(stderr),
        ):
            result = main_cli.main(["generate", "--mode", "gauge"])

        self.assertEqual(result, 7)
        self.assertIn("render failed", stderr.getvalue())

    def test_validate_keeps_existing_arguments(self) -> None:
        with patch.object(main_cli.validate, "main", return_value=0) as validate_main:
            result = main_cli.main(
                [
                    "validate",
                    "--dataset",
                    "data/raw/test-gauge",
                    "--report",
                    "data/raw/test-gauge/report.json",
                ]
            )

        self.assertEqual(result, 0)
        validate_main.assert_called_once_with(
            [
                "--dataset",
                "data/raw/test-gauge",
                "--report",
                "data/raw/test-gauge/report.json",
            ]
        )

    def test_export_labels_keeps_existing_behavior(self) -> None:
        with patch.object(main_cli.export, "export_labels") as export_labels:
            result = main_cli.main(
                [
                    "export-labels",
                    "--source",
                    "data/raw/test-gauge",
                    "--out",
                    "data/export/test-gauge",
                ]
            )

        self.assertEqual(result, 0)
        export_labels.assert_called_once_with(
            "data/raw/test-gauge",
            out_root="data/export/test-gauge",
            crop_margin=0.02,
            full_frame=False,
            limit=None,
            crnn_height=32,
            crnn_width=128,
            negative_dirs=None,
        )


if __name__ == "__main__":
    unittest.main()
