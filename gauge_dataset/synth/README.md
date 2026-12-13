# gauge_dataset.synth

Blender 解析标注生成器，直接输出 `instruments/channels/scales/indicators`。

| `reading_method` | 实现 | 读数锚点 |
|---|---|---|
| `analog_pointer` | `instances.py`、`dial.py`、`style.py` | 表盘单应、指针端点、主/次刻度 |
| `digital_display` | `gauges/digital.py` 或 `assets/` | 屏幕四角、字符框、显示文本 |
| `liquid_column` | `gauges/mercury.py` 或 `assets/` | 液柱顶端、线性刻度端点 |

唯一生成入口：

```bash
python main.py export-single --mode gauge --count 200
python main.py export-multi --count 200
```

`pipeline.py` 是唯一的批量生成循环，`config.py` 统一加载 mode、profile 和模板覆盖；`procedural.py` 提供程序化仪表，`assets/` 提供可编辑资产实现。内部 CLI 为 `gauge_dataset.synth.cli`，唯一 Blender `-P` 入口为 `gauge_dataset/synth/_blender_entry.py`。设备参数支持 `auto`、`cpu`、`cuda`、`optix` 和 `oneapi`，日志同时记录请求设备与实际选中设备。

输出为 `images/*.jpg`、`annotations/*.json`、`manifest.jsonl`、`progress.json` 和 `stats.json`。断点续跑会校验 JPEG、完整标注、种子和当前结构版本，启动时从有效场景重建清单与统计；缺失或损坏的场景会重新渲染，完整场景不会重复计数。新标注同时记录模型来源和视角分组，供后续恢复使用。

宿主校验：

```bash
python main.py validate --dataset dataset/raw/synth-multi
```

生成模块可以引用 `bpy`，但 `gauge_dataset.schema`、导出器和校验器均可在普通宿主 Python 中运行。
