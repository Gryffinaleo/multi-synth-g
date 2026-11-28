from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

PROJECT = Path(__file__).resolve().parent
WORKSPACE = PROJECT
OUTPUT = WORKSPACE / "deliverables" / "gauge-high-quality-results.zip"
OUTPUT.parent.mkdir(parents=True, exist_ok=True)
ACTIVE = (
    "round_hygro",
    "circular_hygro",
    "digital_indicator",
    "digital_holdout",
)
RETIRED_LABELS = (
    "round_dual_hygrometer",
    "circular_subdial_hygrometer",
    "digital_indicator_holdout",
    "mercury_thermometer",
    "split_square_hygrometer",
    "vertical_dual_hygrometer",
)
RETIRED_PATHS = (
    "data/sample-review/thermometer",
    "data/high-quality/thermometer",
    "data/raw/synth-thermometer",
)
FORBIDDEN_REFERENCES = ("build_dataset.sh", "build_dataset.py")
files = []
for root in (
    PROJECT / "data" / "sample-review",
    PROJECT / "gauge_dataset",
    PROJECT / "configs",
    PROJECT / "docs",
):
    files.extend(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc")
for name in ACTIVE:
    files.append(PROJECT / "assets" / "generated" / name / "template.blend")
files.append(PROJECT / "assets" / "README.md")
for name in (
    "README.md", "main.py", "pyproject.toml", "requirements.txt", ".gitignore",
):
    files.append(PROJECT / name)
with ZipFile(OUTPUT, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
    for path in sorted(set(files)):
        archive.write(path, Path("gauge-dataset") / path.relative_to(PROJECT))
with ZipFile(OUTPUT) as archive:
    bad = archive.testzip()
    assert bad is None, bad
    names = archive.namelist()
    assert sum(name.endswith(".jpg") and "/images/" in name for name in names) == 142
    assert sum(name.endswith(".json") and "/annotations/" in name for name in names) == 142
    assert sum(name.endswith("template.blend") for name in names) == 4
    assert not any(label in name for label in RETIRED_LABELS for name in names)
    for name in names:
        normalized = name.replace("\\", "/")
        assert not any(path in normalized for path in RETIRED_PATHS), name
        assert not normalized.endswith(FORBIDDEN_REFERENCES), name
        assert "tests" not in Path(normalized).parts, name
        assert not any(part in ("output", "outputs") for part in Path(normalized).parts), name
        if name.endswith((".json", ".jsonl", ".py", ".md", ".sh")):
            text = archive.read(name).decode("utf-8").replace("\\", "/")
            assert not any(label in text for label in RETIRED_LABELS), name
            assert not any(path in text for path in RETIRED_PATHS), name
            assert not any(reference in text for reference in FORBIDDEN_REFERENCES), name
print(OUTPUT)
print("entries", len(names), "bytes", OUTPUT.stat().st_size, "archive_test", "OK", "images", 142, "annotations", 142, "models", 4)
