# Multi-SynthG

使用 Blender 无头模式生成压力表、数显表、温度计、温湿度表、数字指示仪和多表型合成数据，并提供数据验证与训练标签导出。数据集生成、验证和标签导出统一通过 `python main.py` 完成。

## 环境准备

需要 Python 3.10+ 和 Blender 4.1+。在项目根目录创建并激活环境，然后安装依赖：

```bash
conda create -n multi-synth-g python=3.10 -y
conda activate multi-synth-g
python -m pip install -r requirements.txt
```

Blender 使用其自带的 Python；宿主 Python 环境不需要安装 `bpy`。以下生成示例使用本地 Blender（`--engine blender`），请确保 Blender 可执行文件已加入 `PATH`，或通过 `--blender` 指定完整路径。

Windows 未将 Blender 加入 `PATH` 时，可按实际安装位置运行，例如：

```bash
python main.py generate --mode gauge --engine blender --blender "C:\Program Files\Blender Foundation\Blender 4.1\blender.exe" --count 2 --out data/raw/synth-gauge
```

## 生成、验证与标签导出

以下命令均在项目根目录执行，每个示例生成 2 个场景。可调整 `--count` 改变数量。生成结束时默认会执行一次验证；随后的 `validate` 命令用于独立复验并写入验证报告，`export-labels` 将该模式的标签导出到单独目录。

### gauge：压力表

```bash
python main.py generate --mode gauge --engine blender --count 2 --out data/raw/synth-gauge
python main.py validate --dataset data/raw/synth-gauge
python main.py export-labels --source data/raw/synth-gauge --out data/export/gauge
```

### digital：数显表

```bash
python main.py generate --mode digital --engine blender --count 2 --out data/raw/synth-digital
python main.py validate --dataset data/raw/synth-digital
python main.py export-labels --source data/raw/synth-digital --out data/export/digital
```

### thermometer：液柱温度计

```bash
python main.py generate --mode thermometer --engine blender --count 2 --out data/raw/synth-thermometer
python main.py validate --dataset data/raw/synth-thermometer
python main.py export-labels --source data/raw/synth-thermometer --out data/export/thermometer
```

### thermo_hygrometer：温湿度表

```bash
python main.py generate --mode thermo_hygrometer --config configs/phase2_review.json --engine blender --count 2 --out data/raw/synth-thermo-hygrometer
python main.py validate --dataset data/raw/synth-thermo-hygrometer
python main.py export-labels --source data/raw/synth-thermo-hygrometer --out data/export/thermo-hygrometer
```

### digital_indicator：数字指示仪

```bash
python main.py generate --mode digital_indicator --template digital_indicator --config configs/phase2_review.json --engine blender --count 2 --out data/raw/synth-digital-indicator
python main.py validate --dataset data/raw/synth-digital-indicator
python main.py export-labels --source data/raw/synth-digital-indicator --out data/export/digital-indicator
```

### multi：多表型

```bash
python main.py generate --mode multi --engine blender --count 2 --out data/raw/synth-multi
python main.py validate --dataset data/raw/synth-multi
python main.py export-labels --source data/raw/synth-multi --out data/export/multi
```

## 输出说明

原始数据写入各命令的 `--out` 目录，主要包括：

- `images/`：生成的 JPEG 图像；
- `annotations/`：与图像对应的原始 JSON 标注；
- `manifest.jsonl`：场景清单；
- `validation_report.json`：验证结果，验证失败时命令返回非零状态。

标签写入对应的 `data/export/<模式>/` 目录。`export-labels` 会导出支持的 YOLO 检测、关键点、旋转框、文本、路由、屏幕、温度计关键点及 CRNN 标签；与当前表型无关的格式可能没有样本。

## 测试与命令帮助

```bash
python -m unittest discover -s tests -v
python main.py --help
python main.py generate --help
python main.py validate --help
python main.py export-labels --help
```

单元测试不会启动 Blender 或执行批量渲染。图像处理和标签导出需要已安装 `requirements.txt` 中的依赖。
