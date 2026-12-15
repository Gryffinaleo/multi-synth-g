# 标签导出统一实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 只通过 `export-labels` 自动导出每个表型所需的训练数据，删除旧分类/合并入口，并为所有场景遍历提供 tqdm 进度。

**Architecture:** `export.py` 按“读取场景 → 选择任务 → 调用写出器”组织。固定任务表决定 YOLO/CRNN 与分类输出；multi 只生成 router，不执行旧合并。README 与固定任务表保持一致。

**Tech Stack:** Python 3.10+、argparse、pathlib、tqdm、OpenCV、现有 canonical JSON 标注。

## Global Constraints

- 只修改 `fix` 分支，不直接提交 `master`。
- 不新增测试或冒烟代码文件；使用 CLI 和一次性内联断言验证。
- 保留现有标签格式、图像处理和 canonical 标注结构。
- digital 系列自动导出 `classify/unit`；thermo 自动导出 `classify/range`；multi 只导出 router。
- 所有场景遍历使用 `_progress()` 显示 tqdm 进度。

---

### Task 1: 自动任务选择与分类导出接入

**Files:**
- Modify: `gauge_dataset/export.py`

**Interfaces:**
- Consumes: 现有 `VARIANT_TASKS`、`CLS_TASKS`、`_selected_formats(scenes)` 和 `export_classify()` 的图像处理逻辑。
- Produces: `VARIANT_CLASSIFY`、`_selected_classifications(scenes)` 和接受已加载场景的 `_export_classify(task, scenes, out_root, margin=0.6)`。

- [ ] **Step 1: 确认当前分类仍需独立命令**

Run:

```bash
python main.py export-classify --help
```

Expected: 命令存在，且要求 `--task`、`--source`、`--output`。

- [ ] **Step 2: 添加固定分类任务表**

在 `VARIANT_TASKS` 后加入：

```python
VARIANT_CLASSIFY = {
    "digital": ("unit",),
    "digital_indicator": ("unit",),
    "digital_holdout": ("unit",),
    "thermometer": ("range",),
}
CLASSIFY_ROOT = "classify"
```

新增：

```python
def _selected_classifications(scenes: list[dict]) -> tuple[str, ...]:
    variants = {scene["annotation"]["variant"] for scene in scenes}
    selected = {task for variant in variants for task in VARIANT_CLASSIFY.get(variant, ())}
    return tuple(task for task in CLS_TASKS if task in selected)
```

- [ ] **Step 3: 让分类写出器复用已加载场景**

将 `export_classify()` 改为内部函数，签名和开头为：

```python
def _export_classify(task: str, scenes: list[dict], out_root: str | Path,
                     margin: float = 0.6) -> dict:
    if task not in CLS_TASKS:
        raise ValueError(f"unknown classification task: {task}")
    from gauge_dataset.imageio import imread_unicode, imwrite_unicode

    out = Path(out_root)
```

删除其中的 `_load_scenes(Path(source), None)`；场景由调用方提供。

- [ ] **Step 4: 在 export_labels 中调用分类写出器**

在现有格式循环完成后加入：

```python
    for task in _selected_classifications(scenes):
        _export_classify(task, scenes, out_root / CLASSIFY_ROOT / task)
```

- [ ] **Step 5: 验证任务选择**

Run:

```bash
python - <<'PY'
from gauge_dataset.export import _selected_classifications
cases = [
    ([{"annotation": {"variant": "digital"}}], ("unit",)),
    ([{"annotation": {"variant": "thermometer"}}], ("range",)),
    ([{"annotation": {"variant": "multi"}}], ()),
]
for scenes, expected in cases:
    assert _selected_classifications(scenes) == expected
print("classification task selection PASS")
PY
```

Expected: `classification task selection PASS`。

---

### Task 2: 删除旧命令和公开高级入口

**Files:**
- Modify: `gauge_dataset/export.py`

**Interfaces:**
- Consumes: Task 1 的内部 `_export_classify()`。
- Produces: 仅保留 `export-labels` 子命令；`merge_router()`、`export_classify()` 及旧 parser/runner 不再存在。

- [ ] **Step 1: 收敛 parser 注册**

将 `add_parsers()` 改为：

```python
def add_parsers(sub: argparse._SubParsersAction) -> None:
    add_export_labels_parser(sub)
```

删除 `add_merge_router_parser()` 和 `add_export_classify_parser()`。

- [ ] **Step 2: 删除旧公开函数和合并实现**

删除 `merge_router()`、`run_merge_router()`、`run_export_classify()`。删除仅供 router 合并使用的 `_link_or_copy()`。删除 `export_labels()` 的 `negative_dirs` 参数及 `_export_yolo()` 中不可由固定任务到达的 negative 分支。

- [ ] **Step 3: 验证外部接口**

Run:

```bash
python main.py --help
python - <<'PY'
from gauge_dataset import export
for name in ("merge_router", "export_classify", "run_merge_router", "run_export_classify"):
    assert not hasattr(export, name), name
print("legacy APIs removed")
PY
```

Expected: 帮助中没有 `export-classify` 或 `merge-router`；断言通过。

---

### Task 3: 所有场景遍历统一 tqdm

**Files:**
- Modify: `gauge_dataset/export.py`

**Interfaces:**
- Consumes: 现有 `_progress(items, **kwargs)`。
- Produces: 数据读取、YOLO、CRNN、分类裁剪均显示 tqdm 进度。

- [ ] **Step 1: 为场景读取添加进度**

在 `_load_scenes()` 中将文件遍历改为：

```python
        paths = sorted((root / "annotations").glob("*.json"))
        for path in _progress(paths, desc=f"load:{root.name}", unit="scene"):
```

- [ ] **Step 2: CRNN 复用统一辅助函数**

删除 `_export_crnn()` 内的 `from tqdm import tqdm`，将进度条创建改为：

```python
    bar = _progress(scenes, desc="crnn", unit="scene")
```

- [ ] **Step 3: 分类裁剪添加进度**

在 `_export_classify()` 中使用：

```python
    bar = _progress(scenes, desc=f"classify:{task}", unit="scene")
    for scene in bar:
```

在每轮末尾加入：

```python
        bar.set_postfix(crops=sum(counts.values()))
```

- [ ] **Step 4: 验证真实导出进度**

对包含一个已完成场景的独立目录运行：

```bash
python main.py export-labels --source <单场景数据集> --output <临时导出目录>
```

Expected: 读取和适用写出器均出现 tqdm 百分比、`ok` 或对象/裁剪统计；最终导出成功。

---

### Task 4: 文档、清理验证与提交

**Files:**
- Modify: `README.md`
- Modify: `gauge_dataset/export.py`

**Interfaces:**
- Consumes: Task 1–3 的固定任务协议。
- Produces: 用户可理解的单一导出流程及可维护的清理逻辑。

- [ ] **Step 1: 收敛重跑清理**

在 `export_labels()` 中清理 `EXPORT_FORMATS` 后，再清理分类输出：

```python
    for task in CLS_TASKS:
        target = out_root / CLASSIFY_ROOT / task
        if target.exists():
            shutil.rmtree(target)
```

随后只重新生成 `_selected_classifications(scenes)` 返回的分类任务。

- [ ] **Step 2: 更新 README**

在任务表中增加分类输出；删除 `merge-router` 说明。补充：

```markdown
导出只需要 `export-labels`。分类裁剪按表型自动生成，写入 `classify/unit` 或 `classify/range`。
multi 只训练路由器，因此不重复导出读数或分类任务。所有场景读取和导出阶段均使用 tqdm 显示进度。
重跑只清理本命令负责的已知任务目录与元数据。
```

- [ ] **Step 3: 执行最终验证**

Run:

```bash
python -m compileall -q main.py gauge_dataset
python main.py --help
python main.py export-labels --help
git diff --stat
```

Expected: 无语法错误；帮助只保留 `export-labels`；差异仅包含计划内文件。对代表性场景执行两次导出，确认图像与标签内容一致，分类目录符合固定协议。

- [ ] **Step 4: 提交并推送 fix**

```bash
git add gauge_dataset/export.py README.md
git add -f docs/superpowers/plans/2026-12-15-label-export.md
git commit -m "refactor: unify label export workflow"
git push origin fix
```

Expected: 提交包含统一实现、文档和计划；远程 `fix` 更新成功。
