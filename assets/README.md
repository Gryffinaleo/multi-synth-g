# 可编辑资产说明

## 压力表

主模板为 `generated/gauge/template.blend`，由 `gauge_dataset/modeling/pressure_gauge.py` 参数化生成；`configs/generation.json` 的 `base_scene` 显式定位该文件。模型包含可编辑的金属外壳、布尔内腔、表圈、底部接头与螺纹、中性表盘、抗反射玻璃、三种指针和轮毂，不依赖旧外部字体、旧印字贴图或中间缓存。

生成器通过具名对象复制实例：

- `biaopan`：表盘底面与中性图像材质；
- `pointer1`、`pointer2`、`pointer3`：可选指针网格，静止方向均为局部 `+X`；
- `waike`：带 `Cylinder.001` 布尔裁切体的外壳；
- `boli_waike`：抗反射玻璃；
- `trim_*`、`connector_*`、`pointer_hub*`：独立装配部件。

刻度、数值、单位和颜色带由代码创建为独立对象，不固化到原始贴图。修改模板后应保留 `gauge_dataset/synth/constants.py` 中的对象名及表盘平面 `z=0`，或同步修改映射与相关几何配置。

重新生成模型：

```bash
blender -b -P gauge_dataset/modeling/pressure_gauge.py --
```

## 数显表

`configs/generation.json` 的 `assets.digital` 定义模型、具名对象、屏幕玻璃对象、尺寸和坐标轴。数字、符号与单位由 `DigitalSpec` 和屏幕生成器创建，可直接修改采样范围、文本位数、LCD/LED 模式和材质。

## 液柱温度计

`assets.mercury` 定义模板、刻度板、液柱和刻度对象。量程、分度与液柱高度由解析规范生成。数据目录、场景文件名和标注 `template_id` 使用 `thermo`；`python main.py export-single --mode thermometer` 仅作为 `thermo` 的兼容别名，设备类别仍为 `liquid_thermometer`。

## 第二阶段生成模板

`generated/` 下的当前模板由 `gauge_dataset/modeling/` 中的同名脚本生成，不是从单张图片黑盒转换的模型。新批次包含 `round_hygro`、`circular_hygro`、`digital_indicator` 和 `digital_holdout`；方形左右式及矩形上下式温湿度模板已排除。每套模板使用 `MODEL_<template-id>` 集合和永久 `template_object_name` 对象标识；加载时不要依赖 Blender 自动添加的 `.001` 后缀。

温湿度模板包含独立的 `CASE`、`GLASS`、`PANEL`，以及每通道的 `TICK_*`、`LABEL_*`、`UNIT_*`、`BAND_*`、`POINTER_*` 和 `HUB_*` 对象。温度与湿度指针分别驱动，量程和布局元数据保存在 `MODEL_ROOT.phase2_spec`。单位字号不小于主刻度数字；指针真值按表盘法线投影计算，检测点保留实际针尖像素。

数显模板包含 `SCREEN_GLASS`、独立屏幕框、按钮、探杆套筒和接触头。运行时的七段码字符与单位由 `DigitalIndicatorSpec` 和同一屏幕几何生成，字符框不从渲染像素反推。`digital_holdout` 是独立几何模板，不是主模板的随机种子变体。

字体在保存时打包。修改脚本后可重新生成对应 `.blend`；手动编辑时应保留集合名、永久对象标识和通道元数据。Blender 5.1 中追加资产后必须先更新视图层再读取世界变换，避免部件位置折叠到原点。

## 编辑验证

编辑 `.blend` 后先分别运行 `python main.py export-single --mode gauge`／`digital`／`thermo` 生成两张结果，再检查标注中的屏幕角点、指针端点、刻度和单位。第二阶段模板直接以 `round_hygro`、`circular_hygro`、`digital_indicator` 或 `digital_holdout` 作为 `--mode`，并检查每个区域的单应矩阵和通道真值。第三方资产应保留原有许可文件。

压力表使用 Blender 内存中的中性表盘底图，不读取旧印字贴图，也不写入 `outputs/` 预处理缓存。刻度、数值、单位和颜色带均在渲染时生成并标注。
