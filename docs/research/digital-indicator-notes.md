# 数显指示表调研记录

## 结论边界

数显指示表的测量量是位移。当前证据支持 mm/inch 显示、正负相对读数、小数位与分辨力关联、清零／原点设置、计数方向切换和异常状态显示；外壳形状、按钮数量、屏幕颜色和品牌属于厂商设计。模板不宣称复刻特定型号，也不把某一厂商的报警文本当作统一标准。

## 证据：标准与检定规程

### GB/T 18761-2007《电子数显指示表》

- 证据类别：推荐性国家标准。
- 状态：国家标准全文公开系统标记为“现行”；2007-04-30 发布，2007-10-01 实施，代替 GB/T 18761-2002。
- 英文名称：Dial indicator with electronic digital display。
- 本次只据官方元数据确认标准编号、名称、状态和适用对象；未从网页提取显示布局条款，因此不对其具体条款作额外断言。
- 来源：[国家标准全文公开系统](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=5A505BE6305D448647E2600DEE6FAE94)。

### JJG 34-2022《指示表检定规程》

- 证据类别：国家计量技术规范。
- 状态：中国标准在线服务网标记为“现行”；2022-12-07 发布，2023-06-07 实施。
- 市场监管总局公告明确其代替 JJG 34-2008 和 JJG 379-2009，因此不能继续把 JJG 34-2008 写成现行依据。
- 适用范围包括：0.001 mm 分辨力、量程上限不大于 30 mm 的数显式指示表；0.005 mm、量程上限不大于 50 mm；以及 0.01／0.1 mm、量程上限不大于 100 mm 的指示表。
- 该规程约束检定适用对象和计量性能，不提供统一外壳或屏幕布局。
- 来源：[中国标准在线服务网](https://www.spc.org.cn/online/3e2ec88712dc82914c4cc7ca2cff2752.html)、[市场监管总局发布公告](https://www.samr.gov.cn/cms_files/filemanager/samr/www/samrnew/jls/kxjl/zxdt/202301/t20230105_352688.html)。

## 证据：厂商规格与单位定义

### Mitutoyo ABSOLUTE Digimatic Indicator ID-S／543 系列

- 厂商资料列出 12.7 mm／0.5 inch 量程，以及 0.01 mm、0.001 mm 和对应 inch 分辨力规格。
- 功能包括 Origin-set、Zeroset、计数方向切换、inch/mm 转换（限 inch/metric 型号）以及低电压、计数合成错误和 overflow 错误报警。
- 这支持模板提供正负相对位移、清零／原点按钮外观、单位切换和过载状态；具体屏幕文本仍按模板状态显式标注。
- 来源：[Mitutoyo ID-S 官方规格书](https://www.mitutoyo.com/Images/CatalogUS-1003/resources/_pdfs_/US-1003_Catalog_251.pdf)。

### mm 与 inch 换算

- NIST 明确 1 inch 精确等于 25.4 mm。
- 单位切换必须保持同一物理位移，不得分别随机生成 mm 和 inch 数值。
- 来源：[NIST SI Units – Length](https://www.nist.gov/pml/owm/si-units-length)。

## 显示与真值规则

- 正常显示：`display_text` 只保存数值字符，单位由独立可编辑文本对象和 `unit_text` 标注；`value` 等于当前单位下屏幕实际显示的数值。
- 同时保存 `value_mm`、`resolution_mm` 和小数位数。单位换算先保持物理值，再按当前显示精度格式化；允许屏幕舍入，不允许独立随机拼接数值和单位。
- 正负号表示相对计数方向；有符号相对读数不能直接当作探头绝对行程。
- 过载：模板采用 `OL`，`status = overload`、`value = null`；它是厂商风格模板选择，不宣称所有设备都显示同一字符串。
- 空屏：`status = blank`、`value = null`，不伪造数显读数。
- 清零、原点和计数方向按钮只建立可编辑外观及状态语义；本项目不模拟内部编码器或精密机械结构。
- LCD／LED 颜色、外壳、按钮、探杆、品牌及装饰文字均为可编辑厂商样式字段。

## 结构化模板需求

| template_id | 结构与用途 | 量程／分辨力 | 显示精度 | 可编辑字段 |
|---|---|---|---|---|
| digital_indicator | 圆形金属表头、横向 LCD、三按钮、下置探杆；训练模板 | 12.7 mm／0.001 mm | mm 3 位小数；inch 5 位小数 | 数值、正负号、单位、屏幕、按钮、探杆、材质、字体 |
| digital_holdout | 矩形长表头、不同屏幕比例和分离按钮区、下置探杆；仅验证／OOD | 25.4 mm／0.01 mm | mm 2 位小数；inch 4 位小数 | 同上，但几何拓扑和外观参数独立 |

两个模板均为单通道 `digital_display`，`instrument_class = digital_indicator`，不使用模拟刻度，`scale_id = null`。留出模板与训练模板同时渲染本机样张，但其数据划分保持独立，不能通过同模板不同随机种子替代。
