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
python main.py export-single --mode gauge --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe" --count 2 --out dataset/raw/gauge
```

### Blender 后端

`--blender-backend` 支持 `local`、`docker` 和 `wsl`，默认 `local`。`wsl` 指通过 WSL Containers 的 `wslc` 命令运行容器；`docker` 与 `wsl` 均使用临时容器，在渲染结束后自动删除容器。容器后端必须提供 `--container-image`，此时 `--blender` 表示容器内的 Blender 命令，默认值为 `blender`。

```bash
python main.py export-multi --blender-backend docker --container-image <blender-image> --count 2 --out dataset/raw/multi-docker
python main.py export-multi --blender-backend wsl --container-image <blender-image> --count 2 --out dataset/raw/multi-wsl
```

需要向容器传入 GPU 等参数时，重复添加 `--container-arg`，例如 `--container-arg=--gpus=all`。仓库会挂载到容器内的 `/workspace/multi-synth-g`；配置、基础场景和输出目录必须位于仓库内。日志、生成图像和 `progress.json` 仍写在宿主机输出目录。

容器只负责 Blender 渲染，光度处理和标注校验仍在宿主机执行，因此宿主 Python 依赖仍需安装。`--device` 支持 `auto`、`cpu`、`cuda`、`optix` 和 `oneapi`，日志同时记录请求设备与实际选中设备。

## 生成、验证与标签导出

以下命令均在项目根目录执行，每个示例生成 2 个场景。可调整 `--count` 和 `--start` 控制数量与起始种子。生成后默认会自动验证，随后可用 `validate` 独立复验，再用 `export-labels` 导出标签。

### 压力表

```bash
python main.py export-single --mode gauge --count 2 --out dataset/raw/gauge
python main.py validate --dataset dataset/raw/gauge
python main.py export-labels --source dataset/raw/gauge --out data/export/gauge
```

### 数显万用表

```bash
python main.py export-single --mode digital --count 2 --out dataset/raw/digital
python main.py validate --dataset dataset/raw/digital
python main.py export-labels --source dataset/raw/digital --out data/export/digital
```

### 液柱温度计

```bash
python main.py export-single --mode thermo --count 2 --out dataset/raw/thermo
python main.py validate --dataset dataset/raw/thermo
python main.py export-labels --source dataset/raw/thermo --out data/export/thermo
```

`thermometer` 可作为 `thermo` 的兼容别名。

### 圆形共轴温湿度表

```bash
python main.py export-single --mode round_hygro --count 2 --out dataset/raw/round_hygro
python main.py validate --dataset dataset/raw/round_hygro
python main.py export-labels --source dataset/raw/round_hygro --out data/export/round_hygro
```

### 圆形子盘温湿度表

```bash
python main.py export-single --mode circular_hygro --count 2 --out dataset/raw/circular_hygro
python main.py validate --dataset dataset/raw/circular_hygro
python main.py export-labels --source dataset/raw/circular_hygro --out data/export/circular_hygro
```

### 数字指示仪

```bash
python main.py export-single --mode digital_indicator --count 2 --out dataset/raw/digital_indicator
python main.py validate --dataset dataset/raw/digital_indicator
python main.py export-labels --source dataset/raw/digital_indicator --out data/export/digital_indicator
```

用于验证或 OOD 划分的独立数显留出模板：

```bash
python main.py export-single --mode digital_holdout --count 2 --out dataset/raw/digital_holdout
python main.py validate --dataset dataset/raw/digital_holdout
python main.py export-labels --source dataset/raw/digital_holdout --out data/export/digital_holdout
```

### 多表型

```bash
python main.py export-multi --count 2 --out dataset/raw/multi
python main.py validate --dataset dataset/raw/multi
python main.py export-labels --source dataset/raw/multi --out data/export/multi
```

## 输出

原始数据写入 `--out` 目录，未指定时写入 `dataset/raw/<表型>`。目录主要包括 `images/`、`annotations/` 和 `validation_report.json`。验证失败时命令返回非零状态。

当前 `composition_version = 5`。旧版本场景不能直接视为当前版本的完整检查点，续产前应重新生成。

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

项目代码采用 [MIT License](LICENSE)。第三方模型、字体、HDR、贴图和参考图的许可需单独核查；复制、再分发或商用前应保留原许可与署名文件。
