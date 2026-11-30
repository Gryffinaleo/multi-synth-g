# multi-synth-g

`multi-synth-g` 是基于 Blender 的仪表合成数据工程，负责可编辑仪表模型、单表型与多表型场景生成、规范化真值标注、标签导出、叠加复核和生产校验。模型训练、读数推理与评测不属于本项目。

仓库名是 `multi-synth-g`；Python 导入包仍为 `gauge_dataset`，`pyproject.toml` 中的发行包元数据仍使用 `gauge-dataset`，三者用途不同。

## 环境

- Python 3.10 或更高版本，宿主依赖见 `requirements.txt`。
- Blender；当前工程已在 Blender 4.5 LTS 上验证。渲染由 Blender 自带 Python 执行，宿主环境无需安装 `bpy`。
- 可选 CUDA/OptiX 设备，可用性取决于本机 Blender 和显卡驱动。

安装宿主依赖；需要以包形式开发时，再执行可编辑安装：

```bash
python -m pip install -r requirements.txt
python -m pip install -e .
```

生成器按 `--blender`、`SYNTH_BLENDER` 环境变量、PATH 和常见安装路径的顺序查找 Blender。找不到时，应通过 `--blender` 或 `SYNTH_BLENDER` 指向实际可执行文件。

### Blender 后端

`--blender-backend` 支持 `local`、`docker` 和 `wsl`，默认 `local`。`wsl` 指通过 WSL Containers 的 `wslc` 命令运行容器；`docker` 与 `wsl` 均使用临时容器，在渲染结束后自动删除容器。容器后端必须提供 `--container-image`，`--blender` 此时表示容器内的 Blender 命令，默认值为 `blender`。

```bash
python main.py export-multi --blender-backend docker --container-image <blender-image> --count 2 --out data/raw/multi-docker
python main.py export-multi --blender-backend wsl --container-image <blender-image> --count 2 --out data/raw/multi-wsl
```

需要向容器传入 GPU 等参数时，重复添加 `--container-arg`，例如 `--container-arg=--gpus=all`。仓库会挂载到容器内的 `/workspace/multi-synth-g`；配置、基础场景和输出目录必须位于仓库内。日志、生成图像和 `progress.json` 仍写在宿主机输出目录，终端进度显示保持不变。

容器只负责 Blender 渲染，光度处理和标注校验仍在宿主机执行，因此宿主 Python 依赖仍需安装。

## 快速开始

先查看命令帮助，再各生成两个单表型和多表型场景：

```bash
python main.py --help
python main.py export-single --mode gauge --count 2 --out dataset/raw/synth-gauge
python main.py export-multi --count 2 --out dataset/raw/synth-multi
```

每条生成命令都会调用 Blender，写出图像和原始标注，执行光度处理，然后运行生产 `validate`。常用参数如下：

| 参数 | 作用 |
| --- | --- |
| `--count` | 场景数量，默认取所选 profile 的 `count` |
| `--start` | 起始种子，默认取所选 profile 的 `start_seed` |
| `--out` | 输出目录，默认使用该表型的正式输出路径 |
| `--config` | 配置路径，默认 `configs/generation.json` |
| `--blender` | 宿主机或容器内的 Blender 可执行文件 |
| `--blender-backend` | `local`、`docker` 或 `wsl`（wslc），默认 `local` |
| `--container-image` | Docker／wslc 后端的 Blender 镜像 |
| `--container-arg` | 额外的容器运行参数，可重复指定 |
| `--device` | Cycles 设备：`auto`、`cpu`、`cuda`、`optix` 或 `oneapi`（oneAPI） |
| `--variant` | 压力表盘变体：`main` 或 `decimal` |
| `--no-validate` | 跳过自动校验，正式数据不建议使用 |

试验和验收应使用独立的 `--out` 目录，避免写入正式结果。

## 单表型生成

```bash
python main.py export-single --mode <表型> --count 20 --start 3001 --device cpu/cuda/optix/oneapi
```

支持的 `--mode`：

| 表型 | 内容 |
| --- | --- |
| `round_hygro` | 圆形共轴双指针温湿度表 |
| `circular_hygro` | 主温度盘嵌套湿度子盘 |
| `digital_indicator` | 独立数显指示表 |
| `digital_holdout` | 独立几何的数显留出模板，用于验证/OOD 划分 |
| `gauge` | 指针式压力表 |
| `digital` | 数显万用表 |
| `thermo` | 液柱温度计 |

`thermometer` 是 `thermo` 的兼容别名，输出仍归入 `thermo`。`digital` 与 `digital_indicator` 使用不同模板，不能互换。未指定 `--out` 时，结果写入 `data/high-quality/<表型>`。

## 多表型生成

```bash
python main.py export-multi --count 20 --start 5401
```

`export-multi` 使用 `multi` profile，从压力表、万用表和液柱温度计中抽取不重复类型并随机构图，不会拆成多次单表型任务。当前 `multi_n_gauges` 配置为每场 2 台，因此不保证三种仪表同时出现；默认输出为 `data/high-quality/multi`。

## 配置

唯一生成配置是 `configs/generation.json`。所选 profile 与顶层配置合并后驱动生成。

- 顶层配置：图像尺寸、采样数、线程、种子、光度退化、视角、单位、划分比例和资产映射；`base_scene` 指向项目自建的可编辑压力表基础场景。
- `profiles`：各表型的内部模式、输出目录、起始种子、资产库及相机、尺寸和布局覆盖项。
- `catalog`、`analog`：压力表量程、分度、双刻度、颜色带和印字方向。双刻度由同一物理映射换算，支持 MPa、kPa、bar、psi、kgf/cm²。
- `digital`、`assets`：数显字符、单位、LCD/LED、屏幕及模型对象映射。
- `review_cases`：指定种子的读数、材质、视角和数据划分案例。

修改模型对象名、模板集合或屏幕几何时，应同步修改配置或对应常量；资产对象约定详见 `assets/README.md`。

## 标注、导出与校验

原始标注仅使用 `schema_version = 2`，真值和投影几何在场景生成时计算，不从渲染图像反推。核心结构包括：

- `instruments`：设备框、设备类别、读数方式、模板标识和视场。
- `regions`：通道区域、轮廓、单应矩阵与区域几何。
- `channels`：测量量、规范单位、真值及区域、刻度、指示器引用。
- `scales`：圆弧或直线几何、量程、分度、刻度、印字和颜色带。
- `indicators`：指针、数显屏幕或液柱。

生成目录通常包含 `images/`、`annotations/`、`render.log`、`progress.json` 和 `validation_report.json`。对已有数据手动运行生产校验和叠加复核：

```bash
python main.py validate --dataset dataset/raw/synth-gauge
python main.py review-overlay --dataset dataset/raw/synth-gauge
```

`validate` 检查 schema 版本、引用关系、几何、读数状态、图像存在性和图像尺寸，并写入 `validation_report.json`。`review-overlay` 生成 `overlays/` 和 `contact_sheet.jpg`，用于人工检查通道真值与投影位置。

导出全部适用标签格式：

```bash
python main.py export-labels --source dataset/raw/synth-gauge --out data/export/gauge
```

导出器支持 `detect`、`pose`、`obb`、`text`、`router`、`screen`、`thermo_pose` 和 `crnn`，实际内容按仪表读数方式生成。数显 unit 与温度计 range 分类数据可分别导出：

```bash
python main.py export-classify --task unit --source data/high-quality/digital --out data/export/digital/unit
python main.py export-classify --task range --source data/high-quality/thermo --out data/export/thermo/range
```

## 目录

```text
multi-synth-g/
├── assets/                 # Blender 模型、字体、HDR、生成模板与资产说明
├── configs/generation.json # 唯一生成配置
├── gauge_dataset/
│   ├── host/               # 宿主侧生成、光度处理与复核
│   ├── modeling/           # 可编辑模板建模脚本
│   ├── synth/              # 统一生成管线、资产实现、Blender 入口与生产校验
│   ├── export.py           # YOLO、CRNN 与分类数据导出
│   └── schema.py           # schema v2 及仪表结构校验
├── data/                   # 生成数据、检查批次和校验报告
├── docs/                   # 调研、参考图和后续记录
├── main.py                 # 统一命令入口
├── pyproject.toml
└── requirements.txt
```

生成数据、导出结果和复核图像不应作为源码提交。正式批次除通过结构校验外，仍需抽检图像和模型效果。

当前范围不包含方形左右式或矩形上下式温湿度模板。旧 `gauges/arcs/pointers` 或 v1 原始标注需要重新生成，项目不提供旧格式兼容写出。

## 许可与第三方资产

项目代码采用 [MIT License](LICENSE)，版权主体为 `multi-synth-g contributors`。

`assets/` 中的第三方或外部来源模型、字体、HDR、贴图和参考图不当然适用 MIT；当前未附完整第三方许可清单。复制、再分发或商用前应逐项核查授权，并保留原许可与署名文件。项目自建的参数化模型源码适用 MIT，但生成资产中如含第三方内容，仍须遵循对应第三方许可。
