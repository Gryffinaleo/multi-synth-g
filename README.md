# gauge-dataset

独立的可编辑仪表合成数据工程。Blender 模型、材质、字体和 HDR 位于 `assets/`；生成、标注、导出和校验代码位于 `gauge_dataset/`。本项目不导入 `gauge-reader`。

## 环境与生成

宿主 Python 需要 3.10+ 和项目依赖，但不需要 `bpy`；`bpy` 只存在于 Blender 自带的 Python 中。

```bash
conda create -n gauge-dataset python=3.10
pip install -r requirements.txt

python build_dataset.py --mode gauge --engine blender --count 2 --out data/smoke-gauge
python main.py validate --dataset data/smoke-gauge
```

`python build_dataset.py` 是唯一推荐的完整生成入口，依次执行资产准备、Blender 无头渲染、光度退化和标注校验。安装项目后也可使用等价的 `gauge-dataset-build` 命令。`build_dataset.sh` 仅保留为转发包装，兼容已有自动化；可用 `PYTHON=/path/to/python bash build_dataset.sh ...` 显式选择宿主解释器。

支持 `gauge`、`digital`、`thermometer`、`multi`、`thermo_hygrometer` 和 `digital_indicator` 模式；省略 `--mode` 时使用旧的混合生成管线。后两种资产模式可用 `--template` 选择第二阶段的可编辑模板。

### Windows 本地 Blender

```bash
python build_dataset.py --mode gauge --engine blender --blender "C:\Program Files\Blender Foundation\Blender 4.1\blender.exe" --device cuda --count 2 --out data/smoke-gauge
```

`--blender` 会自动选择本地 Blender，因此也可省略 `--engine blender`。需要 Blender 4.1+。`--engine auto` 按 WSLc、Docker、本地 Blender 的顺序探测；也可显式指定 `wslc`、`docker` 或 `blender`。Docker/WSLc 将项目目录挂载为 `/work`，因此输出目录必须位于项目内；本地 Blender 使用原生绝对路径，含空格的 Windows 路径无需额外转义。

### 参数、默认值与续产

公开生成参数仅包括：

- `--mode`、`--template`：资产模式和模板；
- `--config`：生成 JSON；未指定时，旧管线使用 `configs/synth.json`，资产模式使用 `configs/synth_assets.json`；
- `--count`、`--start`：覆盖配置的 `count` 和 `start_seed`；
- `--out`：覆盖配置的 `mode_outputs` 或 `output`；
- `--engine`、`--blender`、`--device`：后端和 Cycles 设备；
- `--variant`：压力表盘变体，默认 `main`；
- `--no-validate`：跳过最终校验。

容器镜像和标注提交号通过 `SYNTH_IMAGE`、`SYNTH_GIT_COMMIT` 覆盖；后端默认值也可由 `SYNTH_ENGINE`、`SYNTH_BLENDER` 设置。Blender 内部 CLI 的 `--git-commit` 仍然兼容。

输出包含 `images/*.jpg`、`annotations/*.json`、`manifest.jsonl`、`progress.json`、`stats.json`、`render.log` 和 `validation_report.json`。重复执行相同命令会复用当前结构版本且已完整写出的场景，从缺失种子继续，不会重渲染已完成场景。退化结果记录在标注中并保持幂等。渲染失败会返回非零状态并附带日志尾部；校验失败会指向 JSON 报告。

## 当前标注结构

原始标注采用 `schema_version = 2`，不保留旧 `gauges/arcs/pointers` 或 v1 兼容写出；旧原始数据需要重新生成：

- `instruments`：设备框、设备类别、读数方式、模板 ID／版本和视场；
- `regions`：通道区域框、轮廓、区域单应矩阵及该区域的几何；
- `channels`：测量量、规范单位、真值、主通道、区域／刻度／指示器引用；
- `scales`：圆弧/直线几何、量程、分度、刻度、印字和颜色带；
- `indicators`：指针、数显屏幕或液柱。

每个刻度都保存解析值，并通过 `tick_level` 与 `has_label` 区分层级和印字。双刻度压力表由同一指针对应两个通道；多区域温湿度表则由独立指针对应温度、湿度通道。校验器检查通道、区域、刻度和指示器引用是否一致。router 导出仍按读数方式分类，具体设备类别由原始标注的 `instrument_class` 和 `template_id` 区分。

## 第二阶段模板与样张

调研依据和冻结参数见 `docs/research/`。模板脚本位于 `gauge_dataset/modeling/`，生成的五套模型位于 `assets/generated/`：

- `split_square_hygrometer`、`circular_subdial_hygrometer`、`vertical_dual_hygrometer`；
- `digital_indicator` 和独立的 `digital_indicator_holdout`。后者只进入验证／OOD 划分，不用同模板不同种子冒充模板级留出。

可用 Blender 直接重建模型，例如：

```bash
blender -b -P gauge_dataset/modeling/thermo_hygrometer.py -- \
  --template split_square_hygrometer --out assets/generated
blender -b -P gauge_dataset/modeling/digital_indicator.py -- \
  --template digital_indicator --out assets/generated
```

`configs/phase2_review.json` 固定了种子 2101～2103、读数、材质和正面／中等透视视角。每套模板生成三张样张：

```bash
python build_dataset.py --mode thermo_hygrometer --template split_square_hygrometer \
  --config configs/phase2_review.json --engine wslc --count 3 --start 2101 \
  --out data/sample-review/split_square_hygrometer
python build_dataset.py --mode digital_indicator --template digital_indicator \
  --config configs/phase2_review.json --engine wslc --count 3 --start 2101 \
  --out data/sample-review/digital_indicator
```

将其中的 `--template` 和 `--out` 换成其余模板 ID 即可。运行 `python main.py review-overlay --dataset data/sample-review/<template-id>` 可生成标注叠加图和三图联系表。样张认可前不使用远程主机，也不进行批量生成。

## 压力表可编辑扩展

`configs/synth.json` 的 `analog` 支持：

- `dual_scale_prob` 与 `secondary_units`；
- `color_band_prob`、颜色带半径；
- `label_tangent_prob`；
- 指针颜色与颜色带调色板。

支持 MPa、kPa、bar、psi、kgf/cm²。主单位从 MPa 目录换算，双刻度通过同一物理映射生成，不随机拼接数值和单位。

## 数显内容编辑

数显文本由 `DigitalSpec` 和 `configs/synth_assets.json` 驱动，可修改数字、负数、小数、位数、LCD/LED 模式、单位与屏幕材质。资产对象映射和编辑方法见 `assets/README.md`。

## 代码职责边界

- `gauge_dataset/synth/`：程序化场景、相机、解析标注、进度与种子级断点；管线模块只在 Blender 内运行。
- `gauge_dataset/synth_assets/`：六种模式与模板组合、可编辑资产实例，复用 `synth` 的标注和断点契约。
- `gauge_dataset/modeling/`：第二阶段 `.blend` 模板建模，不承担数据集编排。
- `gauge_dataset/host/`：Python 生成编排、后端命令、资产清理、退化与复核；OpenCV 仅在对应阶段延迟导入。
- `gauge_dataset/schema.py`：唯一原始标注结构与语义校验；`export.py` 负责训练格式导出，两者均不依赖 Blender。

## 标签导出

```bash
python main.py export-labels --source data/raw/synth-gauge --out data/export/gauge
python main.py export-labels --source data/raw/synth-digital --out data/export/digital
python main.py export-labels --source data/raw/synth-thermometer --out data/export/thermometer

python main.py export-classify --task unit \
  --source data/raw/synth-digital --out data/export/digital/unit
python main.py export-classify --task range \
  --source data/raw/synth-thermometer --out data/export/thermometer/range
```

数显 unit 分类训练和推理均使用整台仪表裁剪。CRNN 字符集保持旧字符前缀不变，仅追加新字符，完整写入 `charset.txt`。

OBB 导出保持 `scale/center/pointer` 三类。单区域压力表仍使用主刻度；多区域设备按区域分别生成裁剪、关键点和 OBB，文件名带区域标识。全部刻度和通道仍保留在原始标注中。

## 测试

```bash
python -m unittest discover -s tests -v
python build_dataset.py --help
bash build_dataset.sh --help
```

构建入口和后端测试不需要 Blender，也不会批量渲染。图像退化、导出等测试需要 `requirements.txt` 中的依赖。

## 与读数工程交互

在 `gauge-reader` 中设置 `GAUGE_DATASET_ROOT` 为本项目绝对路径，训练与评测通过显式文件路径消费结果。两个项目只通过数据文件交互。

`migration_backup/` 保存拆分前的原始目录，供审查与回滚；它不是当前运行包的一部分。
