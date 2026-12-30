---
name: "tech-architecture-fact-check"
description: "做 AI 硬件、GPU/芯片、数据中心、Agent 与开源代码库软件架构或现代工程类 3D/架构科普视频前期调研、SKU/版本隔离、三态事实清单（verified/inferred/conceptual + 来源快照 sha256）、代码库流水线映射、因果四问与长片+Shorts 双轨脚本及专名等价表立项时使用。"
---
# 科技架构调研与三态事实核验

> 下游是 `3d-science-cutaway-production`：它消费本技能交付的清单、流水线映射表与专名等价表，负责分镜、cue 绝对秒、渲染与质检。本技能不规定画面工艺。
> 工程资产：`scripts/claim_ledger_check.py`、`references/templates.md`（三份模板）。

## P0 硬门禁
1. 开工先锁定唯一对象：硬件锁定型号与封装（如 H100 SXM 不与 PCIe / NVL / H200 混写）；软件锁定仓库、版本或 Commit。
2. 每条用于旁白或画面的事实都进入三态清单，状态只能是 `verified` / `inferred` / `conceptual`；查不到的不填空，删除或改为披露过的示意。
3. `verified` 必须有一手出处；新项目同时填写来源文本快照 `sha256` 与 `recheckBy`。
4. `inferred` 旁白用限定措辞；`conceptual` 必须写披露方案。
5. 交付前运行 `claim_ledger_check.py`，ERROR 必须清零；过期 `recheckBy` 必须复查。
6. 先查 `/workspace/cache/` 24 小时内缓存；X 调研用内置 X 工具；同一来源连败 2 次即停并汇报。

## 1. 来源优先级
1. 官方白皮书、数据手册、架构博客、仓库真实源码与调用链、Die Shot / 剖面图、标准、专利、原始论文。
2. 权威拆解或同行评审资料只作交叉印证。
3. 营销稿、二手自媒体、模型猜测不作数字来源。
4. 来源文本保存到项目 `research/sources/`，用 `python3 scripts/claim_ledger_check.py --hash research/sources/*` 计算 sha256。

## 2. 三态事实清单
按 `references/templates.md` §1 建表，字段：编号 / 主张 / 空间位置或代码路径 / 运动或流向 / 一手出处与定位 / 来源快照 sha256 / 快照文件 / recheckBy / coverage / 状态 / 披露要求。

`python3 scripts/claim_ledger_check.py research/fact_sheet.md --sources-dir research/sources --check-files --report qa/ledger_check.json`

- 支持 Markdown 表格与 JSON；自动跳过统计表。
- ERROR：状态非法、编号重复、verified 无出处、`--check-files` 下 sha256 与快照不符。
- WARN：verified 缺 sha256、recheckBy 缺失或过期、conceptual 无披露。新项目可加 `--strict-sha`。

## 3. 因果四问与反常识误解
每个核心部件回答：是什么、什么在动或变化、为什么、解决什么系统瓶颈。另提炼 1 条大众常见误解，供脚本前段先呈现再反转。

## 4. 软件/Agent 选题：代码库流水线映射表
按 `references/templates.md` §2 交付：仓库与 Commit、一句话本质、真实输入/输出样例、阶段顺序、源码路径、每阶段样例的原地变形、关联 Claim 与状态。阶段与路径必须来自实查源码。

## 5. 脚本交付
- 主片 16:9 约 5 分 30 秒，5～6 章；`display` 与 `tts` 双轨；不用「官方称/据称/自称」等转述词；控制单句长度。
- 口播稿不写目标时长，也不写「左边蓝色」这类屏幕方位或颜色指令，避免把后续镜头和配色锁死。空间侧别写进清单的「空间位置」和因果说明，不写进口播。
- 在脚本中标出短语锚点 cue（短语、动作、目标、关联 coverage），绝对秒由下游用 ASR 解析，本技能不估算时间。
- 附专名与单位等价表（`references/templates.md` §3），其中 ASR 等价写法可直接作为 cue 的 `aliases`。
- 3 条 Shorts 各给钩子、核心画面与收束；软件选题可用 15～45 秒流水线快讲。

## 6. 移交
把清单（及流水线映射表）、因果四问、脚本、等价表和 `ledger_check` 报告交给制作环节，用于逐镜核对 coverage、流向、比例、型号与源码路径。清单中的空间位置、运动或流向，是下游 `mechanism_spec.json` 零件、侧别和禁错项的唯一事实来源；本技能不编写该建模蓝图。凡 `conceptual` 且会做成独立示意镜头的条目，移交时注明建议的披露角标文字，并写明该示意不得被画成写实结构。本技能仍不规定镜头、材质和转场工艺。
