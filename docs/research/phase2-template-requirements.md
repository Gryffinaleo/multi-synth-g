# 第二阶段模板需求冻结表

本表依据 `thermo-hygrometer-notes.md` 和 `digital-indicator-notes.md` 编制，用于本机样张阶段。模板只近似目标外观与读数结构，不作工业复刻或标准符合性声明。

## 统一标注要求

- `schema_version = 2`。
- 每台设备保存 `instrument_class`、`reading_method`、`template_id` 和 `template_version`。
- 每个通道通过 `region_id` 关联独立区域；区域保存框、轮廓和 `homo_region`。
- 圆弧刻度在所属区域保存中心、半径、椭圆和单应矩阵；数显指示器保存屏幕四角与字符框。
- 通道保存 `quantity`、`unit`、`value`、`scale_id`、`indicator_id` 和主通道标志。
- 温湿度表为两个测量通道、两个指针；数显指示表为单通道、无数显以外的模拟刻度。
- 主数显模板进入训练划分；`digital_holdout` 仅进入验证／OOD 划分。

## 模板参数

| template_id | instrument_class | reading_method | 通道与量程 | 分度／分辨力 | 布局 |
|---|---|---|---|---|---|
| round_hygro | thermo_hygrometer | analog_pointer | 温度 -30…50 ℃；湿度 0…100 %RH | 2 ℃；2 %RH | 圆形，共轴双指针 |
| circular_hygro | thermo_hygrometer | analog_pointer | 同上 | 同上 | 圆形，主温度盘嵌套湿度子盘 |
| digital_indicator | digital_indicator | digital_display | 位移，mm／inch；物理量程 12.7 mm | 0.001 mm | 圆形表头、横屏、三按钮 |
| digital_holdout | digital_indicator | digital_display | 位移，mm／inch；物理量程 25.4 mm | 0.01 mm | 矩形长表头、不同屏幕与按钮布局 |

## 可编辑对象

温湿度模板至少包含独立的外壳、玻璃、面板、每通道刻度、数值、单位、颜色带、指针和转轴对象。数显模板至少包含外壳、屏幕、字符显示区域、单位、按钮和探杆。所有模板使用独立材质槽和可替换字体，并同时保存参数化脚本及生成的 `.blend`。

## 本机样张清单

每个模板输出 `frontal`、`medium`、`alternate_material` 三个固定案例；共五套模板、十五张图像。每个案例使用明确种子、读数、材质和视角，输出图像、原始标注、清单和校验报告。样张认可前不启用远程主机、不扩大数据量。
