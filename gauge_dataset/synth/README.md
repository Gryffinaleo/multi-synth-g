# gauge_dataset.synth

Blender 解析标注生成器，直接输出 `instruments/channels/scales/indicators`。

| `reading_method` | 实现 | 读数锚点 |
|---|---|---|
| `analog_pointer` | `instances.py`、`dial.py`、`style.py` | 表盘单应、指针端点、主/次刻度 |
| `digital_display` | `gauges/digital.py` 或 `synth_assets` | 屏幕四角、字符框、显示文本 |
| `liquid_column` | `gauges/mercury.py` 或 `synth_assets` | 液柱顶端、线性刻度端点 |

唯一生成入口：

```bash
python main.py export-single --mode gauge --count 200
python main.py export-multi --count 200
```

输出为 `images/*.jpg`、`annotations/*.json`、`manifest.jsonl`、`progress.json` 和 `stats.json`。断点续跑只接受当前结构版本，旧标注不会被误判为完整结果。

宿主校验：

```bash
python main.py validate --dataset data/raw/synth-multi
```

生成模块可以引用 `bpy`，但 `gauge_dataset.schema`、导出器和校验器均可在普通宿主 Python 中运行。
