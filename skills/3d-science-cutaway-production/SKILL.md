---
name: "3d-science-cutaway-production"
description: "制作或质检 3D 剖面科普与代码库/软件架构讲解视频时使用（支持 16:9 横屏长片 + 9:16 竖屏 Shorts + 15–45 秒代码库流水线快讲，覆盖参考图叠层、Three.js 程序化真 3D 与 Blender 真 3D 三路线）：涵盖瓶颈先行双遍螺旋叙事、主题适配 PBR 材质与灯光、旁白-剖切零错位与 ASR 短语锚点 cue、确定性 window.seekTo 时间轴、真实样例原地变形与底部阶段进度条、参数化基元与跨片资产复用、标签碰撞分离、配音同时间基 ASR 与 3 层轻拟音、视觉自评机器测量闭环与预览确认哈希绑定、WebGL 渲染器诊断与分段断点终渲、双色语义字幕、bt709/-16 LUFS 成片验收，以及学术溯源、封面互补降维与系列知识网包装。"
---
# 3D 剖面科普制作与质检

> 上游输入来自 `tech-architecture-fact-check`：三态事实清单（含 sha256 / recheckBy / coverage）、因果四问、软件选题的代码库流水线映射表、专名等价表。本技能不重新做事实调研，只消费并逐镜核对。
> 工程资产：`scripts/visual_critique_gate.py`、`scripts/asr_cue_resolver.py`、`scripts/scene_contract_check.py`、`references/contracts.md`（Schema、阈值表、标签分离与渲染器诊断片段）、`references/scene-contract.md`（建模蓝图、几何来源、3D 锚点与运动扫检）。

## P0 硬门禁（不可绕过）
1. **事实**：画面中的结构、参数、流向、源码路径必须能对应上游清单编号；`conceptual` 必须有「示意」披露；SKU/版本不得混写。清单缺失或未核验时退回上游，不自行补参数。
2. **确定性时间轴**：相机、剖切、零件运动、标签、字幕全部由纯函数 `window.seekTo(seconds)` 驱动，零逐帧累积；禁用 `rAF + dt` 作为导出时间源。
3. **旁白-剖切零错位**：旁白说出剖开类动作之前主体保持闭合；cue 时间只取同时间基 ASR 时间戳，由 `asr_cue_resolver.py` 生成，**禁止字符权重估算**；解析出现未命中/多义必须先处理。
4. **预览确认哈希绑定**：预览以 6 帧关键静帧联系表 + 可拖动本地预览确认；确认后用 `visual_critique_gate.py lock` 锁定源码与静帧，终渲前 `verify-lock --require-approved` 必须通过。**未获预览确认严禁终渲。**
5. **图内禁字**：生成图/参考图内不出现文字；视频层标签同屏 ≤ 2。
6. **成片规格**：1 路视频 + 1 路音频，恒定帧率（主片 24fps / Shorts 60fps），H.264 `avc1` + `yuv420p` + `tv`/`bt709`，AAC 48kHz，约 `-16 LUFS`、真峰值 `≤ -1.5 dBTP`，音视频时长差 ≤ 0.1s，全量解码无错。可用套件 `qa-tools/verify_output_vertical.py` 按对应分辨率/帧率参数验收。
7. **渲染诊断不降画质**：检测到软件渲染器只提示换机器，不得据此关阴影、关后处理或降分辨率。
8. **发布**：只交付成片与封面文案草稿，用户明确批准后才发布；不私自发布或定时。

## 1. 规格与路线
- 主片 16:9 `1920×1080` 24fps，约 5 分 30 秒；每期拆 3 条 9:16 `1080×1920` 60fps Shorts（45～65 秒）。软件/代码库快讲可做 15～45 秒。
- A 路线：参考图 + Three.js 叠层，适合难重建的复杂曲面。
- B 路线（推荐）：参考图只作蓝图，Vite + Three.js 程序化真 3D，Playwright + FFmpeg 导出；预览页带 `H` 键 HUD，截图超时 120000ms。
- C 路线：Blender 真 3D，先实测 `blender --version`、Python、FFmpeg（含 libass）；缺失则停下汇报，不用静图冒充。
- 几何来源挂在上述路线之下，不另起路线编号：B 可用程序化 Three.js，也可把 Sculta / Blender 导出的 `.glb` 或用户提供的 `.glb/.gltf/.obj/.stl` 放进同一套 `seekTo` 舞台；C 仅指 Blender 原生渲染。建模前探测本机工具，给出一个带理由的推荐，等用户确认后写入 `mechanism_spec.json` 的 `geometry_source`。细则见 `references/scene-contract.md` §2。

## 2. 叙事与分镜
- 主片节奏：0:00–0:20 尺度/反常识钩子 → 0:20–1:10 宏观定位与旧方案痛点 → 1:10–4:30 闭合→掀盖→分层深潜（每 60～90 秒最多 1 个新概念，术语随视觉实体出场；复杂主题用「类比 → 简化闭环 → 工程细节」双遍螺旋）→ 4:30–5:30 装回并回到宏观，回答开头悬念，并标出 3 段 Shorts 区间。
- 情境微缩箱：主体先处于使用语境，切入内部时淡出环境，结尾拉远回归。
- 分镜逐镜写：学习目标、事实状态与 `coverage`、短语 cue、起/中/终三态、一个主动作（不含运镜）、相机运动、写实或示意。

## 3. 短语锚点 cue → 绝对秒
1. 分镜阶段写 `cues.json`（`id`、`phrase`、`action`、`target`，可选 `offset_s`、`aliases`、`occurrence`、`sentence`），格式见 `references/contracts.md` §1。
2. 配音定稿后，对成片同时间基 ASR 运行：
   `python3 scripts/asr_cue_resolver.py --cues cues.json --asr <asr.json> --out timeline/timeline_cues.json --report qa/cue_report.json`
   ASR 基于变速前音频时加 `--speed <倍率>`。
3. 退出码非 0 时按报告处理：未命中补 `aliases`（参考上游专名等价表）；多命中补 `occurrence`/`sentence`；仅句级 ASR 且短语不在句首时补词级 ASR。
4. 把 `timeline_cues.json` 的 `by_id` 写入场景时间轴，由 `seekTo` 读取。

## 3.5 建模蓝图（写几何之前）
1. 上游清单校验通过后，写 `mechanism_spec.json`：零件唯一 id、对应事实编号与三态、需要跟随的锚点、运动比例、间隙预算、空间侧别和本题材 `qa_do_not_do`。格式见 `references/scene-contract.md` §1。
2. 运行 `python3 scripts/scene_contract_check.py spec research/mechanism_spec.json --ledger research/fact_sheet.json --report qa/mechanism_spec_check.json`。ERROR 清零后再建模。清单若只有 Markdown，省略 `--ledger` 并人工核对编号。
3. 零件 id 同时用于模型节点、锚点报告和标签，避免各写一套名字。

## 4. 视觉系统
- 主题适配物理语境与灯光，不套统一暗黑模板；主体标配主柔光 + 冷暖轮廓光 + 棚拍 HDRI，全片色温连贯。
- PBR 材质诚实：硬边微倒角、接缝与接触阴影、金属粗糙度噪点、PCB 阻焊与丝印；剖切面平整统一；`inferred` 结构可用克制半透明与 `verified` 区分并说明。
- 功能色全片唯一语义表，高饱和功能色约 10%–25%。
- 不可见现象用独立放大示意插镜或半透明 3D 流带，配「示意」角标；比例放大须注明。
- 连续缓动运镜，跨数量级缩放保留 ≥ 0.5 秒参照锚点。
- 标签：3D 锚点 + 细白引导线 + 无框白字；重叠时用 `references/contracts.md` §5 的纯函数分离，给底部字幕留出 12% 安全区。
- 锚点必须是对应运动零件的子 `Object3D`，每次 `seekTo` 用 `getWorldPosition` 投影到屏幕；禁止手写固定 2D 坐标。投影约定见 `references/scene-contract.md` §5。
- 剖切可读性按题材选用：前壳跟随真实轮廓并保留细缝、实体剖切面补平整切面、遮挡连杆的次要零件放到后方、要看清内部流动的管路用半剖通道。辉光只给火花和明确高亮，不把金属或陶瓷整片打亮。不因此改成统一暗色棚拍。
- 复用已验证的 3D 硬件资产与参数化剖面基元，同系列优先复用 ≥ 50%。

## 5. 软件/代码库架构快讲模式
以上游「代码库流水线映射表」为唯一阶段来源：
1. 2 秒冷开场：一句话本质 + 输入/输出并排。
2. 同一份真实样例在同一焦点逐阶段原地变形。
3. 底部常驻阶段进度条；副区显示阶段名 + 真实源码路径 + 一句动作说明。
4. 输入 / 中间 / 输出三种数据形态用高对比背景色域区分。
5. 每阶段 1～3 秒，核心动词经短语 cue 绑定一次变形。

## 6. 配音与声音
- 单路固定人声；变速后 ASR 必须换算到同一时间基。
- 单句异常拖长只换种子局部重录；差异仅为同音误识或写法差异时停止自动重录，出对齐报告人工抽听。
- 3 层轻拟音（机械开合、数据脉冲、标注提示）+ 低于人声 18～24 dB 的底乐。
- 字幕：底部安全区，中文 6～12 字短句、≤ 2 行，指定中文字体；暖橙 = 热/高压/高负载，冷青 = 冷/低压/数据流。

## 7. 视觉自评闭环与预览确认
1. 出 6 帧联系表后运行：
   `python3 scripts/visual_critique_gate.py measure <6 帧 PNG...> --triplet "in.png,mid.png,out.png" --out qa/measure_r1.json`
   阈值见 `references/contracts.md` §4：死黑/过曝、相邻帧几乎无变化（MAE < 0.004）、底部字幕安全区亮度与对比、主体占比 < 12%。
2. 每轮只修报告中的最弱 1 帧；下一轮加 `--prev-json qa/measure_r1.json`，最弱帧前后差分 < 0.002 视为未实质修改。最多 3 轮。
3. 机器测量不覆盖标签重叠与标签压主体，这两项人工看联系表。重要版本分开做「证据/物理审计」与「只看静帧的视觉审计」。
4. 终渲前审最难一帧（最硬材质、最暗、最亮、最细）。
5. 锁定与校验：
   `python3 scripts/visual_critique_gate.py lock --source video-project/src video-project/index.html --frame <确认用静帧...> --base video-project --status approved --approved-by <确认人> --out video-project/qa/review_lock.json`
   `python3 scripts/visual_critique_gate.py verify-lock video-project/qa/review_lock.json --require-approved`
   返回非 0 即旧确认失效，重新预览确认后再锁。
6. 渲染启动打印 WebGL 渲染器名称（片段见 `references/contracts.md` §6）；终渲用分段渲染与断点续跑，换捕获方案前先做 30 秒基准。
7. 预览阶段另导出全时长运动扫检 `qa/scene_sweep.json`（短片不少于 200 个时刻），运行：
   `python3 scripts/scene_contract_check.py sweep qa/scene_sweep.json --spec research/mechanism_spec.json --report qa/scene_sweep_check.json`
   检查非有限数值、单调量回退、间隙低于预算、可见锚点在相机后方或越出安全区、同屏标签超过 2。扫检不替代联系表人工检查，也不替代预览确认哈希锁。

## 8. 包装（建议）
- 简介附 3～5 条一手出处（对应清单 sha256 / recheckBy）与示意/简化说明。
- 标题保留型号词，封面用互补的反常识短句，主体设 1 个单点异常色。
- 系列第 2 期起回链前序基石视频。
