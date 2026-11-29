# Multi-SynthG

使用 Blender 无头模式生成单表型和多表型仪表合成数据，并提供数据验证与训练标签导出。所有操作统一通过 `python main.py` 完成。

## 环境准备

需要 Python 3.10+ 和 Blender 4.5 LTS。安装依赖并拉取 Git LFS 资产：

```bash
python -m pip install -r requirements.txt
git lfs install
git lfs pull
```

生成器会自动查找 Blender；也可通过 `--blender` 指定可执行文件，例如：

```bash
python main.py export-single --mode gauge --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe" --count 2 --out data/raw/gauge
```

## 生成、验证与标签导出

以下命令均在项目根目录执行，每个示例生成 2 个场景。可调整 `--count` 和 `--start` 控制数量与起始种子。生成后默认会自动验证，随后可用 `validate` 独立复验，再用 `export-labels` 导出标签。

### 压力表

```bash
python main.py export-single --mode gauge --count 2 --out data/raw/gauge
python main.py validate --dataset data/raw/gauge
python main.py export-labels --source data/raw/gauge --out data/export/gauge
```

### 数显万用表

```bash
python main.py export-single --mode digital --count 2 --out data/raw/digital
python main.py validate --dataset data/raw/digital
python main.py export-labels --source data/raw/digital --out data/export/digital
```

### 液柱温度计

```bash
python main.py export-single --mode thermo --count 2 --out data/raw/thermo
python main.py validate --dataset data/raw/thermo
python main.py export-labels --source data/raw/thermo --out data/export/thermo
```

`thermometer` 可作为 `thermo` 的兼容别名。

### 圆形共轴温湿度表

```bash
python main.py export-single --mode round_hygro --count 2 --out data/raw/round-hygro
python main.py validate --dataset data/raw/round-hygro
python main.py export-labels --source data/raw/round-hygro --out data/export/round-hygro
```

### 圆形子盘温湿度表

```bash
python main.py export-single --mode circular_hygro --count 2 --out data/raw/circular-hygro
python main.py validate --dataset data/raw/circular-hygro
python main.py export-labels --source data/raw/circular-hygro --out data/export/circular-hygro
```

### 数字指示仪

```bash
python main.py export-single --mode digital_indicator --count 2 --out data/raw/digital-indicator
python main.py validate --dataset data/raw/digital-indicator
python main.py export-labels --source data/raw/digital-indicator --out data/export/digital-indicator
```

用于验证或 OOD 划分的独立数显留出模板：

```bash
python main.py export-single --mode digital_holdout --count 2 --out data/raw/digital-holdout
python main.py validate --dataset data/raw/digital-holdout
python main.py export-labels --source data/raw/digital-holdout --out data/export/digital-holdout
```

### 多表型

```bash
python main.py export-multi --count 2 --out data/raw/multi
python main.py validate --dataset data/raw/multi
python main.py export-labels --source data/raw/multi --out data/export/multi
```

## 输出

原始数据写入 `--out` 目录，主要包括 `images/`、`annotations/` 和 `validation_report.json`。验证失败时命令返回非零状态。

标签写入 `export-labels` 指定的目录。导出器会生成当前表型适用的 YOLO 检测、关键点、旋转框、文本、路由、屏幕、温度计关键点及 CRNN 标签。

## 命令帮助

```bash
python main.py --help
python main.py export-single --help
python main.py export-multi --help
python main.py validate --help
python main.py export-labels --help
```

## 许可

项目代码采用 [MIT License](LICENSE)。第三方模型、字体、HDR、贴图和参考图的许可需单独核查。
