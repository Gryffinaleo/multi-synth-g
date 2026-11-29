# gauge_dataset.synth

Blender 解析标注生成器，直接输出 `instruments/channels/scales/indicators`。

| `reading_method` | 实现 | 读数锚点 |
|---|---|---|
| `analog_pointer` | `instances.py`、`dial.py`、`style.py` | 表盘单应、指针端点、主/次刻度 |
| `digital_display` | `gauges/digital.py` 或 `synth_assets` | 屏幕四角、字符框、显示文本 |
| `liquid_column` | `gauges/mercury.py` 或 `synth_assets` | 液柱顶端、线性刻度端点 |

推荐的完整生成入口：

```bash
python main.py generate --mode multi --count 200
```

`gauge_dataset.host.generation` 负责配置默认值、后端、资产准备、退化和校验；本包继续负责 Blender 场景、解析标注和按种子检查点。`_blender_entry.py` 与 `cli.py` 是 Blender 内部兼容入口，保留原有 `--git-commit` 等参数。

输出为 `images/*.jpg`、`annotations/*.json`、`manifest.jsonl`、`progress.json` 和 `stats.json`。断点续跑只接受当前结构版本，旧标注不会被误判为完整结果。

宿主校验：

```bash
python main.py validate --dataset data/raw/synth-multi
```

生成模块可以引用 `bpy`，但包级导出、`gauge_dataset.schema`、导出器和校验器均可在普通宿主 Python 中运行，且不会隐式导入 OpenCV 或 Blender。
