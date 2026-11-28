# multi-synth-g

基于 Blender 的可编辑仪表合成数据工程，用于生成单仪表与多仪表场景、规范化真值标注，以及目标检测、姿态估计、旋转框和文字识别等训练数据。项目只负责数据生成、导出、复核与校验，不包含仪表读数模型训练或推理。

当前 Python 导入包仍为 `gauge_dataset`；`pyproject.toml` 中的发行包元数据也仍使用 `gauge-dataset`，它们不等同于仓库名。

## 主要特性

- 支持压力表、万用表、液柱温度计、两类温湿度表和独立数显指示表。
- 使用可编辑 `.blend` 模型、材质与字体，刻度、读数、指针、屏幕和液柱由代码驱动。
- 单表型与多表型共用 `configs/generation.json`，支持种子、视角、布局、单位和光度退化配置。
- 原始标注采用 `schema_version = 2`，直接保存通道真值和投影几何，不从渲染图像反推读数。
- 生成后自动执行光度处理和生产 `validate`；另提供标注叠加图与多格式标签导出。

## 环境依赖

- Python 3.10 或更高版本；宿主依赖见 `requirements.txt`，也可读取 `pyproject.toml` 安装。
- Blender。当前工程已在 Blender 4.5 LTS 上验证；渲染由 Blender 自带 Python 执行，宿主环境无需安装 `bpy`。
- 可选 CUDA/OptiX 设备，具体可用性取决于本机 Blender 与显卡驱动。

通用安装方式：

```bash
python -m pip install -r requirements.txt
# 需要以可编辑包形式安装时：
python -m pip install -e .
```

生成器依次接受 `--blender`、`SYNTH_BLENDER` 环境变量、PATH 中的 Blender，以及常见安装路径。本机可选路径如下，其他环境应替换为实际路径：

```text
Python:  D:/miniconda3/envs/gauge-reader/python.exe
Blender: D:/Program Files/Blender Foundation/Blender 4.5/blender.exe
```

## 快速开始

先查看命令帮助，再生成两个小数据集：

```bash
python main.py --help
python main.py export-single --mode gauge --count 2 --out data/raw/synth-gauge
python main.py export-multi --count 2 --out data/raw/synth-multi
```

每条生成命令都会调用 Blender，写出图像和标注，执行光度处理，然后运行生产校验。常用参数：

| 参数 | 作用 |
| --- | --- |
| `--count` | 场景数量，默认取所选 profile 的 `count` |
| `--start` | 起始种子，默认取所选 profile 的 `start_seed` |
| `--out` | 输出目录；省略时使用该表型的正式输出路径 |
| `--config` | 配置路径，默认 `configs/generation.json` |
| `--blender` | 显式指定 Blender 可执行文件 |
| `--device` | `auto`、`cpu`、`cuda` 或 `optix` |
| `--no-validate` | 跳过自动校验；正式数据不建议使用 |

未指定 `--out` 时，结果写入 `data/high-quality/<表型>`。为避免覆盖正式结果，试验和验收应使用独立的 `--out` 目录。

### 单表型生成

```bash
python main.py export-single --mode <表型> --count 20 --start 3001
```

支持的 `--mode`：

| 表型 | 内容 |
| --- | --- |
| `round_hygro` | 圆形共轴双指针温湿度表 |
| `circular_hygro` | 主温度盘嵌套湿度子盘 |
| `digital_indicator` | 独立数显指示表 |
| `digital_holdout` | 独立几何的数显留出模板，仅用于验证/OOD 划分 |
| `gauge` | 指针式压力表 |
| `digital` | 数显万用表 |
| `thermo` | 液柱温度计 |

`thermometer` 仅作为 `thermo` 的兼容别名。`digital` 与 `digital_indicator` 使用不同模板，不能互换。

### 多表型生成

```bash
python main.py export-multi --count 20 --start 5401
```

`export-multi` 使用 `multi` profile，在同一场景中组合压力表、万用表和液柱温度计，并生成多仪表标注；它不会拆成多次单表型任务。

本机未将 Blender 加入 PATH 时，可在命令末尾添加：

```bash
--blender "D:/Program Files/Blender Foundation/Blender 4.5/blender.exe"
```

## 配置说明

当前唯一生成配置为 `configs/generation.json`，不依赖 `build_dataset.sh` 或 `build_dataset.py`。

- 顶层配置：共享图像尺寸、采样数、线程、种子、退化、视角、单位、划分比例和资产映射；`base_scene` 显式指定项目自建的可编辑压力表基础场景。
- `profiles`：各表型的内部模式、输出目录、起始种子、资产库及相机/尺寸/布局覆盖项；所选 profile 与顶层配置合并。
- `catalog` 与 `analog`：压力表量程、分度、双刻度、颜色带和印字方向。双刻度由同一物理映射换算，支持 MPa、kPa、bar、psi、kgf/cm²。
- `digital`、`assets`：数显字符、单位、LCD/LED、屏幕及模型对象映射。
- `review_cases`：指定种子的读数、材质、视角和数据划分案例。

修改模型对象名或屏幕几何时，应同步修改配置或对应常量；资产对象约定详见 `assets/README.md`。

## 目录结构

```text
multi-synth-g/
├── assets/                 # Blender 模型、字体、HDR、生成模板与资产说明
├── configs/generation.json # 唯一生成配置
├── gauge_dataset/
│   ├── host/               # 宿主侧生成、退化与复核
│   ├── modeling/           # 可编辑第二阶段模板建模脚本
│   ├── synth/              # Blender 场景、标注与生产校验
│   ├── synth_assets/       # 当前资产合成管线及 Blender 入口
│   ├── export.py           # YOLO、CRNN 与分类数据导出
│   └── schema.py           # schema v2 及仪表结构校验
├── data/                   # 已有生成数据、检查批次和校验报告
├── docs/                   # 调研、参考图和后续记录
├── references/             # 参考图像
├── main.py                 # 统一命令入口
├── pyproject.toml
└── requirements.txt
```

## 标注、导出与生产校验

生成目录通常包含 `images/`、`annotations/`、`render.log`、`progress.json` 和 `validation_report.json`。原始标注的核心结构为：

- `instruments`：设备框、设备类别、读数方式、模板标识和视场。
- `regions`：通道区域、轮廓、单应矩阵与区域几何。
- `channels`：测量量、规范单位、真值及区域/刻度/指示器引用。
- `scales`：圆弧或直线几何、量程、分度、刻度、印字和颜色带。
- `indicators`：指针、数显屏幕或液柱。

对已有数据手动运行校验和叠加复核：

```bash
python main.py validate --dataset data/high-quality/gauge
python main.py review-overlay --dataset data/high-quality/gauge
```

`validate` 检查 schema 版本、引用关系、几何、读数状态、图像存在性及图像尺寸，并写入 `validation_report.json`。`review-overlay` 另生成 `overlays/` 和 `contact_sheet.jpg`。

导出全部适用标签格式：

```bash
python main.py export-labels \
  --source data/high-quality/gauge \
  --out data/export/gauge
```

导出器支持 `detect`、`pose`、`obb`、`text`、`router`、`screen`、`thermo_pose` 和 `crnn`，实际内容按仪表读数方式生成。数显 unit 与温度计 range 分类数据可分别导出：

```bash
python main.py export-classify --task unit \
  --source data/high-quality/digital --out data/export/digital/unit
python main.py export-classify --task range \
  --source data/high-quality/thermo --out data/export/thermo/range
```

## 基本原理与限制

生成器由配置和种子确定读数、材质、布局及相机参数，在 Blender 中实例化具名资产并计算投影几何，随后保存图像与真值，执行光度退化和结构校验。多区域温湿度表按独立通道保存温度与湿度；双刻度压力表由同一指针关联两个单位通道。

- 方形左右式和矩形上下式温湿度模板不在当前生成范围内。
- 原始标注仅接受 schema v2；旧 `gauges/arcs/pointers` 或 v1 数据需要重新生成，不提供旧格式兼容写出。
- 压力表盘使用 Blender 内存中性图像，不依赖旧印字贴图或 `outputs/` 中间缓存。
- 生成成功不等于视觉质量验收完成；正式批次仍需检查校验报告、模型和抽检图像。

## 许可与第三方资产

项目代码采用 [MIT License](LICENSE)，版权主体为 `multi-synth-g contributors`。

`assets/` 与 `references/` 中的第三方或外部来源模型、字体、HDR、贴图和参考图不当然适用 MIT；当前未附完整第三方许可清单。复制、再分发或商用前应逐项核查授权，并保留原许可与署名文件。项目自建的参数化模型源码适用 MIT，但生成资产中如含第三方内容，仍须遵循对应第三方许可。
