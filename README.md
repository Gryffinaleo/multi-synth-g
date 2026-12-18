# Multi-SynthG

使用 Blender 无头模式生成单表型和多表型仪表合成数据，并提供数据验证与训练标签导出。所有操作统一通过 `python main.py` 完成。

## 环境准备

需要 Python 3.10+ 和 Blender 4.5 LTS。安装依赖并拉取 Git LFS 资产：

```bash
python -m pip install -r requirements.txt
git lfs install
git lfs pull
```

### Blender 后端

`--blender-backend` 支持 `local`、`docker` 和 `wslc`，默认 `local`。本地后端自动查找 Blender；安装位置不在默认路径时，可通过 `SYNTH_BLENDER` 环境变量指定可执行文件。

```bash
python main.py export-single --mode gauge --blender-backend local --count 2 --output dataset/raw/gauge
python main.py export-multi --blender-backend docker --count 2 --output dataset/raw/multi-docker
python main.py export-multi --blender-backend wslc --count 2 --output dataset/raw/multi-wsl
```

`docker` 与 `wslc` 自动检测对应后端的本地镜像，从仓库名为 `blender` 且带版本号的镜像中选择 Blender 4.5 或更高版本；没有兼容镜像时会报错，不会自动拉取或绑定镜像源。两种后端均使用临时容器，渲染结束后自动删除容器；非 CPU 渲染自动传入全部 GPU。仓库挂载到容器内的 `/workspace/multi-synth-g`，配置、基础场景和输出目录必须位于仓库内。日志、生成图像和 `progress.json` 仍写在宿主机输出目录。

容器只负责 Blender 渲染，光度处理和强制标注校验仍在宿主机执行，因此宿主 Python 依赖仍需安装。`--device` 支持 `auto`、`cpu`、`cuda`、`optix` 和 `oneapi`，日志同时记录请求设备与实际选中设备。

## 生成、验证与标签导出

以下命令均在项目根目录执行，每个示例生成 2 个场景。可调整 `--count` 和 `--start` 控制数量与起始种子。生成后默认会自动验证，随后可用 `validate` 独立复验，再用 `export-inodelabels` 导出标签。

### 压力表

```bash
python main.py export-single --mode gauge --count 2 --output dataset/raw/gauge
python main.py validate --dataset dataset/raw/gauge
python main.py export-labels --source dataset/raw/gauge --output dataset/export/gauge
```

### 数显万用表

```bash
python main.py export-single --mode digital --count 2 --output dataset/raw/digital
python main.py validate --dataset dataset/raw/digital
python main.py export-labels --source dataset/raw/digital --output dataset/export/digital
```

### 液柱温度计

```bash
python main.py export-single --mode thermo --count 2 --output dataset/raw/thermo
python main.py validate --dataset dataset/raw/thermo
python main.py export-labels --source dataset/raw/thermo --output dataset/export/thermo
```

`thermometer` 可作为 `thermo` 的兼容别名。

### 圆形共轴温湿度表

```bash
python main.py export-single --mode round_hygro --count 2 --output dataset/raw/round_hygro
python main.py validate --dataset dataset/raw/round_hygro
python main.py export-labels --source dataset/raw/round_hygro --output dataset/export/round_hygro
```

### 圆形子盘温湿度表

```bash
python main.py export-single --mode circular_hygro --count 2 --output dataset/raw/circular_hygro
python main.py validate --dataset dataset/raw/circular_hygro
python main.py export-labels --source dataset/raw/circular_hygro --output dataset/export/circular_hygro
```

### 数字指示仪

```bash
python main.py export-single --mode digital_indicator --count 2 --output dataset/raw/digital_indicator
python main.py validate --dataset dataset/raw/digital_indicator
python main.py export-labels --source dataset/raw/digital_indicator --output dataset/export/digital_indicator
```

用于验证或 OOD 划分的独立数显留出模板：

```bash
python main.py export-single --mode digital_holdout --count 2 --output dataset/raw/digital_holdout
python main.py validate --dataset dataset/raw/digital_holdout
python main.py export-labels --source dataset/raw/digital_holdout --output dataset/export/digital_holdout
```

### 多表型

```bash
python main.py export-multi --count 2 --output dataset/raw/multi
python main.py validate --dataset dataset/raw/multi
python main.py export-labels --source dataset/raw/multi --output dataset/export/multi
```

### 标签任务分配

合成数据直接由 canonical JSON 导出训练标签，不需要 LabelMe 转换。单表型数据集负责训练对应的读数模型；multi 只训练路由，根据仪表类别和检测框选择相应的单表型模型，不重复导出读数任务。

| 数据集 | 训练标签 | 分类裁剪 |
|---|---|---|
| `gauge` | `pose`、`obb`、`crnn`、`text` | 无 |
| `digital` | `screen`、`crnn` | `classify/unit` |
| `thermo` / `thermometer` | `thermo_pose` | `classify/range` |
| `round_hygro` | `pose`、`obb`、`crnn`、`text` | 无 |
| `circular_hygro` | `pose`、`obb`、`crnn`、`text` | 无 |
| `digital_indicator` | `screen`、`crnn` | `classify/unit` |
| `digital_holdout` | `screen`、`crnn` | `classify/unit` |
| `multi` | `router` | 无 |

导出器根据标注中的 `variant` 自动选择任务，与输出目录名称无关。只需要 `export-labels` 一个命令：分类裁剪按表型自动生成，multi 只训练路由器，不重复导出读数或分类任务，也不执行额外的 router 合并。

所有场景读取和导出阶段均使用 tqdm 显示进度。重跑导出会清理本命令负责的已知任务目录、分类目录和 YAML，不会删除输出根目录中的其他文件。

## 输出

原始数据写入 `--output` 目录，未指定时写入 `dataset/raw/<表型>`。目录主要包括 `images/`、`annotations/` 和 `validation_report.json`。验证失败时命令返回非零状态。

所有生成命令自动支持断点续跑，无需额外参数。中断后使用相同的表型、输出目录和种子范围重新执行命令即可；需要扩产时保持起始种子不变并增大 `--count`。启动时会校验已有 JPEG 和标注，重建 `manifest.jsonl` 与 `stats.json`，跳过完整场景，只重做缺失、损坏或结构版本过期的场景。光度处理中断时会恢复临时原件，避免重复处理。不同表型或配置应使用不同输出目录。

当前 `composition_version = 5`。旧版本场景不能直接视为当前版本的完整检查点，续产前应重新生成。

标签写入 `export-labels` 指定的目录，只生成上表中当前表型训练所需的格式。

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
