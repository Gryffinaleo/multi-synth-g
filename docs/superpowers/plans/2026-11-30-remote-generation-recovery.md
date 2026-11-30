# Remote Generation Recovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 冻结远程生成任务，用完整提交验证并修复残余故障，发布必要改动，然后清除已批准的远程产出。

**Architecture:** 先保存证据并停止全部项目生成进程，再在独立 detached worktree 中验证完整 `86f9d39`。只有当前提交仍失败时才修改本地源码；验证补丁后提交推送。最后在原远程项目中执行路径 guarded 删除，不使用混合源码树归因验证结果。

**Tech Stack:** 本地 Python 3.12、远程 Blender 4.5.15 / OptiX、Git/Git LFS、OpenSSH、Bash。

**Spec:** `docs/superpowers/specs/2026-11-30-remote-generation-recovery-design.md`

## Global Constraints

- 新原始数据仅使用 `dataset/raw/<表型>`；新验证输出仅使用 `dataset/validation/<案例>`，不得新建 `data/raw` 输出。
- 不创建或保留测试、冒烟、长期验证程序；只使用一次性命令和现有生产 CLI/validate。
- 不放宽缺失检查、相机约束或标注校验，不替换失败种子，不跑完整批次。
- 不修改 `.tools`、模型资产或无关配置；不将密码写入文件、日志、计划或报告。
- 仅停止五个项目 screen 和经身份复核的项目 Blender 进程，不处理系统服务。
- 最终仅删除原远程项目中的旧 `data/raw`、`data/validation` 与本次 `dataset/raw`、`dataset/validation`，以及临时 worktree。
- 无残余源码问题时不制造空提交；有修复时提交并推送 `feat/fix-lfs-asset-loading`。

## Review Focus

- 旧进程失败与当前提交故障混淆：Task 2 必须用完整 `86f9d39` 重放相同种子。
- 输出目录被外部删除导致 `FileNotFoundError`：Task 1 保存 deleted-fd 证据，Task 2 验证完整目录下的 multi 种子。
- PID 复用或误停非项目进程：Task 1 必须在 TERM 前核对 executable 和命令行。
- 符号链接或路径变化导致越界删除：Task 5 必须逐个 resolve 并与四个允许路径精确比较。
- 路径回退到 `data/raw` 或残留测试程序：Task 2、4、5 分别检查新输出、源码树和最终目录。

---

### Task 1: 保存证据并冻结项目生成

**Files:**
- Create locally: `dataset/validation/remote-recovery-20261130/` 中的证据归档与 screen 文本（忽略目录，不是测试代码）。
- No product source changes.

**Interfaces:**
- Consumes: 已确认的五个 screen 名称和候选孤儿 PID `125187`。
- Produces: 本地证据目录；远程不再运行项目生成进程。

- [ ] **Step 1: 保存仓库状态、stats/progress/render.log 和 screen 文本**

使用 SSH/SCP 将远程各表型的 `stats.json`、`progress.json`、可用 `render.log`、`git status/diff` 和五个 screen 的 hardcopy 归档到本地证据目录；同时记录 `/proc/125187/cmdline`、executable 及 fd 1/2 指向已删除 `render.log` 的证据。临时远程 tar/hardcopy 文件传输后删除。密码只通过进程环境提供给 askpass。

Expected: 本地证据目录包含归档，远程没有遗留临时证据文件；缺失的 multi 日志记录为缺失，不伪造。

- [ ] **Step 2: 停止五个项目 screen**

逐个执行 `screen -S <name> -X quit`，名称为 `multi-dataset-gen`、`gauge-dataset-gen`、`digital-dataset-gen`、`thermo-dataset-gen`、`round-hygro-dataset-gen`。

Expected: `screen -ls` 中五个名称均不存在。

- [ ] **Step 3: 终止孤儿 Blender 并核验冻结结果**

仅当 `/proc/125187/exe` 仍指向项目 Blender 且 cmdline 仍包含本项目 `_blender_entry.py` 与 multi 输出时执行 `kill -TERM 125187`；等待退出，仍在运行才升级 KILL。随后用 `ps` 检查项目 Blender 和 `main.py export-*` 进程。

Expected: 五个 screen、候选孤儿及其他项目生成进程均消失；SSH/Jupyter/TensorBoard 不受影响。

### Task 2: 用完整 86f9d39 重放原始失败种子

**Files:**
- Create remotely: `/root/autodl-tmp/multi-synth-g-validation-86f9` 临时 detached worktree。
- Create remotely: worktree 内 `dataset/validation/` 最小生成结果。
- No product source changes.

**Interfaces:**
- Consumes: 本地/GitHub 提交 `86f9d3933044cfbca670a9443e0c2fced5f669f1`。
- Produces: 每个表型“当前提交已通过”或“需要 Task 3”的明确结论及日志。

- [ ] **Step 1: 创建完整提交工作树**

在原远程仓库 fetch 当前任务分支后执行：

```bash
git worktree add --detach /root/autodl-tmp/multi-synth-g-validation-86f9 86f9d3933044cfbca670a9443e0c2fced5f669f1
```

Expected: worktree HEAD 精确等于上述 SHA；原仓库工作区未被 checkout/reset。

- [ ] **Step 2: 重放 gauge、digital、round-hygro 原始失败种子**

在临时 worktree 中，使用 `/root/miniconda3/envs/gauge-reader/bin/python` 和 `/autodl-fs/data/blender-4.5.15-linux-x64/blender`，分别运行公开 CLI：`gauge` 种子 5247、`digital` 种子 6587、`round_hygro` 种子 3120。每次 `count=1`，输出分别为 `dataset/validation/gauge-5247`、`digital-6587`、`round-hygro-3120`，显式 `--device optix`。

Expected: 每条命令退出码 0，`render.log` 包含 `selected=optix cycles=GPU`，图像/标注各一个，生产 validate 为 `ok=1 failed=0`。任何失败都保留原日志并进入 Task 3，不放宽检查。

- [ ] **Step 3: 在完整输出目录下重放 multi 原始失败种子**

运行 `main.py export-multi --count 1 --start 5519 --out dataset/validation/multi-5519 --device optix`，使用相同 Python 和 Blender 路径。

Expected: 退出码 0、OptiX 实际选中、validate 通过，annotations 目录和 manifest 存在。若仍出现 `FileNotFoundError`，记录完整路径和调用栈后进入 Task 3。

### Task 3: 条件性修复当前提交仍存在的故障

**Files:**
- Modify only when evidence implicates them: `gauge_dataset/synth/pipeline.py`、`gauge_dataset/synth/camera.py`、`gauge_dataset/synth/assets/composition.py`、`gauge_dataset/synth/annotate.py` 或实际异常所属的现有模块。
- Update: 受影响代码的现有注释/docstring。
- No test or smoke files.

**Interfaces:**
- Consumes: Task 2 的原始失败日志；现有 `generate(cfg)`、`run_image(...)`、`solve_camera(...)`、`sample_mode_composition(...)` 和生产 validate。
- Produces: 本地最小源码补丁；若 Task 2 全部通过，则产生空补丁并直接跳到 Task 4，不新增接口。

- [ ] **Step 1: 为一个残余失败建立一次性失败复现**

选择 Task 2 的一个失败命令或使用现有 `SYNTH_DEBUG_CAM=1`/一次性 Python 断言，确认异常来自当前完整提交而非旧进程或缺失目录。不得先改代码试探。

Expected: 同一原始种子、同一异常稳定复现，并定位到具体输入、约束和源码调用链。

- [ ] **Step 2: 在本地实施单一最小修复**

只修改根因所属现有模块，保留设备链、LFS、断点、统计和资产合并行为。每类新故障先有一次性失败复现；不得创建测试文件。

Expected: 本地 diff 只包含根因修复及必要的注释更新。

- [ ] **Step 3: 静态检查并在临时 worktree 应用本地补丁**

运行 `python -m compileall -q gauge_dataset main.py` 和可用的一次性配置/纯函数断言；将 `git diff -- <修复文件>` 通过 SSH 管道应用到完整 `86f9d39` 临时 worktree，而非原 `1f917a8` 混合树。

Expected: 编译/断言通过，worktree `git diff --check` 通过，基线之外仅含本任务补丁。

- [ ] **Step 4: 用相同原始种子做 OptiX 真实验证**

重跑 Task 2 失败时的完全相同公开 CLI，仅替换输出为新的 `dataset/validation/<case>-fixed`。修复多个独立根因时一次只验证一个。

Expected: 退出码 0、实际 OptiX、图像/标注和生产 validate 全部通过；失败则回到 Step 1，不叠加猜测性修改。

### Task 4: 清理测试并发布必要改动

**Files:**
- Delete: 本地项目中实际发现的测试/冒烟程序，不包括 `.tools` 和模型资产。
- Modify when a source fix exists: `docs/superpowers/specs/2026-11-30-remote-generation-recovery-design.md`、本计划及修复源码。
- No temporary dependencies retained.

**Interfaces:**
- Consumes: Task 3 已验证补丁，或“现有提交已全部通过”的结论。
- Produces: 已推送修复提交，或确认无需新提交；本地无测试/冒烟残留。

- [ ] **Step 1: 删除并搜索测试/冒烟程序和临时依赖**

搜索项目源码、`tests/` 和常见 smoke 命名，删除实际存在的项目测试/冒烟程序及本任务临时依赖；不得删除第三方或资产文件。

Expected: 搜索结果为空，无临时依赖目录。

- [ ] **Step 2: 检查最终 diff**

运行 `git diff --check`、`git status --short` 和 `git diff --stat`。

Expected: 无 whitespace 错误；变更只含根因修复、设计/计划和批准的测试删除。若无源码修复，仅保留本地忽略的设计/计划，不创建提交。

- [ ] **Step 3: 有源码修复时提交并推送**

暂存修复源码；设计与计划位于忽略的 `docs/` 下，仅在随源码修复发布时用 `git add -f` 显式加入。提交 `fix: recover remaining generation seeds`，推送 `origin feat/fix-lfs-asset-loading`。

Expected: `git ls-remote origin refs/heads/feat/fix-lfs-asset-loading` 等于本地 HEAD。若无需修复，远端应保持 `86f9d39`，不执行空提交或推送。

- [ ] **Step 4: 核对远程临时树与发布提交一致**

有源码修复时，在原远程仓库 fetch 当前任务分支，并在临时 worktree checkout 新提交；比较修复文件的 blob 与本地 HEAD。若无需修复，临时 worktree 保持完整 `86f9d39`。

Expected: 临时树 HEAD 等于发布提交，修复文件无差异；不把验证结果归因于原 `1f917a8` 混合树。

### Task 5: 保存验证日志并删除批准的远程产出

**Files:**
- Create locally: `dataset/validation/remote-recovery-20261130/` 中的最终验证日志归档。
- Delete remotely: 临时 worktree 和四个明确批准的新旧数据路径。
- No product source changes.

**Interfaces:**
- Consumes: Task 2/4 的验证结果和发布结论。
- Produces: 无项目生成任务、无指定远程数据目录、可审计的本地日志与最终状态。

- [ ] **Step 1: 保存验证日志并移除临时 worktree**

将 worktree 中 `dataset/validation/` 的 `render.log`、`stats.json`、`validation_report.json` 和命令结果归档到本地证据目录，然后执行 `git worktree remove --force /root/autodl-tmp/multi-synth-g-validation-86f9` 与 `git worktree prune`。

Expected: 本地日志可读，临时 worktree 路径不存在，原远程仓库未被重置。

- [ ] **Step 2: 再次确认无生成任务后 guarded 删除**

确认五个 screen 和项目生成进程不存在。对每个候选路径，只有 `Path.resolve(strict=True)` 精确等于 `/root/autodl-tmp/multi-synth-g/` 下的 `data/raw`、`data/validation`、`dataset/raw`、`dataset/validation` 时才删除；不存在则记录并跳过，解析为其他位置则中止。

Expected: 删除操作只命中这四个允许路径，不涉及 `assets/`、`configs/`、源码或系统目录。

- [ ] **Step 3: 最终核验**

检查四个路径均不存在、五个 screen 和项目生成进程均不存在；本地运行 `git diff --check/status`，并用 `git ls-remote` 核对当前任务分支。

Expected: 所有清理条件满足，报告最终 SHA、真实验证种子与结果、日志位置、是否存在未提交设计文档，以及任何未完成项。
