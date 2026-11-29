# 可编辑资产说明

## 压力表

主模板为 `blender_project/pointer-gauge.blend`。生成器通过具名对象复制实例：

- `biaopan`：表盘底面与材质；
- `pointer1`、`pointer2`、`pointer3`：可选指针网格；
- `waike`：外壳材质；
- `boli_waike`：玻璃材质。

刻度、数值、单位和颜色带由代码创建为独立对象，不固化到原始贴图。修改模板后应保留上述对象名，或同步修改 `gauge_dataset/synth/constants.py` 中的对象映射。

## 数显表

`configs/synth_assets.json` 的 `assets.digital` 定义模型、具名对象、屏幕玻璃对象、尺寸和坐标轴。数字、符号与单位由 `DigitalSpec` 和屏幕生成器创建，可直接修改采样范围、文本位数、LCD/LED 模式和材质。

## 液柱温度计

`assets.mercury` 定义模板、刻度板、液柱和刻度对象。量程、分度与液柱高度由解析规范生成。

## 第二阶段生成模板

`generated/` 下的五套模板由 `gauge_dataset/modeling/` 中的同名脚本生成，不是从单张图片黑盒转换的模型。每套模板使用 `MODEL_<template-id>` 集合和永久 `template_object_name` 对象标识；加载时不要依赖 Blender 自动添加的 `.001` 后缀。

温湿度模板包含独立的 `CASE`、`GLASS`、`PANEL`，以及每通道的 `TICK_*`、`LABEL_*`、`UNIT_*`、`BAND_*`、`POINTER_*` 和 `HUB_*` 对象。温度与湿度指针分别驱动，量程和布局元数据保存在 `MODEL_ROOT.phase2_spec`。

数显模板包含 `SCREEN_GLASS`、独立按钮、探杆和材质槽。运行时的七段码字符与单位由 `DigitalIndicatorSpec` 和同一屏幕几何生成，字符框不从渲染像素反推。`digital_indicator_holdout` 是独立几何模板，不是主模板的随机种子变体。

字体在保存时打包。修改脚本后可重新生成对应 `.blend`；手动编辑时应保留集合名、永久对象标识和通道元数据。

## 编辑验证

编辑 `.blend` 后先运行两张 `gauge`／`digital`／`thermometer` 冒烟生成，再检查标注中的屏幕角点、指针端点、刻度和单位。第二阶段模板使用 `thermo_hygrometer`／`digital_indicator` 模式和显式 `--template`，并检查每个区域的单应矩阵和通道真值。第三方资产应保留原有许可文件。
