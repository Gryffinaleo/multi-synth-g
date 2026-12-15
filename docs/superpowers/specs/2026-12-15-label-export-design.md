# 标签导出统一设计

## 目标

标签导出只保留一个面向用户的命令：

```bash
python main.py export-labels --source <原始数据集> --output <导出目录>
```

用户不需要理解 YOLO、CRNN、分类裁剪或 router 的内部实现。命令根据原始标注中的 `variant` 和训练用途自动选择任务。

## 固定任务协议

| 表型 | 训练标签 | 分类裁剪 |
|---|---|---|
| `gauge` | `pose`、`obb`、`text`、`crnn` | 无 |
| `round_hygro` / `circular_hygro` | `pose`、`obb`、`text`、`crnn` | 无 |
| `digital` / `digital_indicator` / `digital_holdout` | `screen`、`crnn` | `classify/unit` |
| `thermo` / `thermometer` | `thermo_pose` | `classify/range` |
| `multi` | `router` | 无 |

单表型数据训练对应读数模型。multi 只训练路由器，不重复生成读数或分类训练数据。router 直接写入 multi 的导出目录，不执行旧的多来源合并。

## 外部变更

- 删除 `export-classify` 和 `merge-router` 子命令。
- 删除对应的公开 Python 调用入口。
- 保留现有 YOLO、CRNN 和分类裁剪的标签内容与图像处理规则。
- 分类输出固定为导出根目录下的 `classify/unit` 或 `classify/range`。

## 内部结构

导出流程依次为：

1. `_load_scenes()` 读取图像与 canonical JSON 标注。
2. 根据 `variant` 计算训练任务集合。
3. 分别调用 YOLO、CRNN 和分类裁剪写出器。
4. 写出各格式统计和元数据。

所有需要遍历场景的读取与导出阶段统一使用同一个 tqdm 辅助函数。最终统计可以继续使用普通文本输出。

重跑时只清理当前命令负责的已知任务目录和元数据，不删除导出根目录中的其他文件。缺少输入、图像不可读、未知表型或无效标注仍然立即报错。

## 文档

README 说明固定任务分配、分类输出目录、multi 只训练路由的原因，以及重跑的清理边界。用户文档不再出现已经删除的子命令。

## 验证

- 全部 Python 文件通过语法编译。
- CLI 帮助只显示保留的导出命令。
- 使用代表性场景验证 YOLO、CRNN、unit、range 和 router 导出。
- 重复执行保持输出一致，并清理本次协议已移除的旧任务目录。
- 所有场景遍历阶段均显示 tqdm 进度。
- 不新增测试或冒烟代码文件。
- 在 `fix` 分支提交并推送，不直接提交到 `master`。
