# 3d-video-creator

3D 剖面科普与科技架构讲解视频的技能、产线规则与质检工具仓库。用于版本管理两项 Agent 技能、频道硬约束，以及配套的事实核验与成片验收脚本。

频道定位见 `rules/CHANNEL_RULES.md`：Inside AI & Technology，覆盖 AI 基础设施与硬件、Agent 与软件原理、现代工程。

## 目录结构

```text
.
├── README.md
├── .gitignore
├── skills/
│   ├── 3d-science-cutaway-production/   # 下游：制作与质检
│   │   ├── SKILL.md
│   │   ├── scripts/
│   │   │   ├── visual_critique_gate.py
│   │   │   ├── asr_cue_resolver.py
│   │   │   ├── scene_contract_check.py
│   │   │   └── temporal_scan.py
│   │   └── references/
│   │       ├── contracts.md
│   │       └── scene-contract.md
│   └── tech-architecture-fact-check/    # 上游：调研与事实核验
│       ├── SKILL.md
│       ├── scripts/
│       │   └── claim_ledger_check.py
│       └── references/
│           └── templates.md
├── rules/
│   ├── CHANNEL_RULES.md                 # 频道定位与产线硬约束
│   ├── global/                          # 2026-12-30 追加到全局规则的 3D 剖面条款
│   │   ├── scene-transition-smooth-20261214.md
│   │   └── 3d-blender-refinement-20261226.md
│   ├── SOP.md                           # 一条龙制作流程
│   └── PROMPTS.md                       # 版本化提示词库
└── qa-tools/
    ├── verify_output_vertical.py        # 成片结构 / 编码 / 响度验收
    ├── temporal_scan.py                 # 全片时间扫描：黑场 / 空白 / 闪切 / 近静止 / 黑边 / 码率
    ├── motion_qa.template.json          # 动效三联帧自检表
    ├── claim_ledger.template.json       # 三态事实清单模板
    └── README.md
```

## 两项技能的上下游分工

1. **上游 `tech-architecture-fact-check`**  
   锁定唯一对象（硬件型号或软件仓库/版本），产出三态事实清单（`verified` / `inferred` / `conceptual`）、因果四问、软件选题的代码库流水线映射表、专名等价表，以及双轨脚本。本技能不规定画面工艺。

2. **下游 `3d-science-cutaway-production`**  
   消费上游清单与映射表，负责分镜、短语锚点 cue 的 ASR 绝对秒、确定性 `window.seekTo` 时间轴、预览确认哈希锁、渲染与成片验收。清单缺失或未核验时退回上游，不自行补参数。

产线硬约束与提示词版本分别维护在 `rules/`；成片与动效模板放在 `qa-tools/`。

## 脚本快速使用

依赖：Python 3；`visual_critique_gate.py` 另需 Pillow 与 numpy；`verify_output_vertical.py` 需要本机 `ffmpeg` / `ffprobe`；`temporal_scan.py` 需要 numpy 与 `ffmpeg` / `ffprobe`，Pillow 可选。

```bash
# 上游：计算来源快照 sha256，并校验三态事实清单
python3 skills/tech-architecture-fact-check/scripts/claim_ledger_check.py --hash research/sources/*.txt
python3 skills/tech-architecture-fact-check/scripts/claim_ledger_check.py \
  research/fact_sheet.md --sources-dir research/sources --check-files \
  --report qa/ledger_check.json

# 下游：短语锚点 cue → 同时间基 ASR 绝对秒（禁止字符权重估算）
python3 skills/3d-science-cutaway-production/scripts/asr_cue_resolver.py \
  --cues cues.json --asr timeline/asr.json \
  --out timeline/timeline_cues.json --report qa/cue_report.json
# ASR 基于变速前音频时加 --speed 1.25

# 下游：预览静帧机器测量、预览确认锁定、终渲前校验
python3 skills/3d-science-cutaway-production/scripts/visual_critique_gate.py \
  measure qa/preview/0*.png --out qa/measure_r1.json
python3 skills/3d-science-cutaway-production/scripts/visual_critique_gate.py lock \
  --source video-project/src video-project/index.html \
  --frame video-project/qa/preview/0*.png --base video-project \
  --status approved --approved-by <确认人> --out video-project/qa/review_lock.json
python3 skills/3d-science-cutaway-production/scripts/visual_critique_gate.py \
  verify-lock video-project/qa/review_lock.json --require-approved

# 成片验收（默认 1080×1920 / 60fps；主片可改分辨率与帧率）
python3 qa-tools/verify_output_vertical.py final.mp4 --expected-duration 64 --report qa.json
python3 qa-tools/verify_output_vertical.py final.mp4 \
  --width 1920 --height 1080 --expected-fps 24 --expected-duration 330 --report qa.json

# 下游：建模蓝图与全时长运动/锚点扫检
python3 skills/3d-science-cutaway-production/scripts/scene_contract_check.py \
  spec research/mechanism_spec.json --ledger research/fact_sheet.json --report qa/mechanism_spec_check.json
python3 skills/3d-science-cutaway-production/scripts/scene_contract_check.py \
  sweep qa/scene_sweep.json --spec research/mechanism_spec.json --report qa/scene_sweep_check.json

# 成片：全片时间扫描（黑场 / 灰空白 / 短闪切计数须为 0）与切点加密接触表
python3 qa-tools/temporal_scan.py final.mp4 --out qa/temporal_scan.json --sheets qa/cut_sheets
```

各脚本可用 `--help` 查看完整参数。Schema、阈值与模板见对应 `references/` 与 `qa-tools/`。

## 版本管理说明

- 默认分支为 `main`。技能、规则、脚本与模板的变更通过功能分支提交，经 Pull Request 合入。
- `rules/PROMPTS.md` 自带提示词版本号与变更记录；技能正文与脚本以 Git 提交为准。
- 仓库只收录技能、规则、脚本与模板。成片、配音、中间渲染产物由 `.gitignore` 排除，不进入版本库。
- 不要把密钥、访问令牌、个人凭证或本地隐私路径写入本仓库。
