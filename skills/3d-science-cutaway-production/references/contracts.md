# 工程契约：Schema、阈值与参考片段

> 配套脚本：`scripts/visual_critique_gate.py`、`scripts/asr_cue_resolver.py`。事实清单校验脚本在 tech-architecture-fact-check 技能的 `scripts/claim_ledger_check.py`。
> 依赖：Python 3 标准库 + Pillow + numpy。所有脚本只读输入，输出写到调用方指定路径（建议项目 `qa/` 目录）。

## 1. cues.json（声明式短语锚点）

```json
{
  "schema": "cues/v1",
  "project": "AI-00X",
  "cues": [
    {"id": "lidOpen", "phrase": "打开上盖", "action": "lid_open", "target": "serverLid", "coverage": ["C19"]},
    {"id": "serverOut", "phrase": "抽出来", "action": "pull_out", "target": "heroServer", "sentence": 17},
    {"id": "oob", "phrase": "带外管理网", "aliases": ["待外管理网"], "action": "highlight", "target": "oobNetwork"},
    {"id": "rackBack", "phrase": "机柜回到阵列", "action": "push_back", "target": "heroRack", "offset_s": 0.2, "anchor": "start"}
  ]
}
```

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| id | 是 | 唯一；重复即 error |
| phrase | 是 | 旁白中的关键短语，按旁白稿写法 |
| action / target | 是 | 触发的动作与目标部件/图层 |
| offset_s | 否 | 在命中时间上加减的秒数（如提前 0.2s 起势用负值） |
| aliases | 否 | ASR 同音/数字写法差异（如「十二个风扇」↔「12个风扇」、「带外」↔「待外」） |
| occurrence | 否 | 短语多次出现时取第几处（1 起） |
| sentence | 否 | 限定在带句编号 `i` 的 ASR 的第几句；Whisper segments 无 `i` 时该限定被忽略并告警，改用 occurrence |
| anchor | 否 | `start`（默认，短语首字所在词的开始）或 `end`（短语末字所在词的结束） |
| coverage | 否 | 关联事实清单编号 |

调用：

```bash
python3 scripts/asr_cue_resolver.py --cues cues.json --asr timeline/asr_sentences_round1.json \
  --out timeline/timeline_cues.json --report qa/cue_report.json
# ASR 若基于变速前音频：加 --speed 1.25（输出 t = t_asr / 1.25 + offset_s）
# 多命中必须人工指定时：加 --strict-multi
```

## 2. timeline_cues.json（输出，供 window.seekTo 消费）

```json
{
  "schema": "timeline_cues/v1",
  "asr_basis": "asr_same_timebase_round1",
  "asr_word_level": true,
  "speed": 1.0,
  "timebase": "final_audio_seconds (t_asr / speed + offset_s)",
  "cues": [
    {"id": "lidOpen", "phrase": "打开上盖", "action": "lid_open", "target": "serverLid",
     "status": "resolved", "t": 93.12, "t_asr": 93.12, "sentence": 19, "timing_source": "word", "anchor": "start"}
  ],
  "by_id": {"lidOpen": 93.12},
  "summary": {"total": 1, "resolved": 1, "unresolved": 0, "warnings": 0}
}
```

解析规则（硬性）：
- 只用真实 ASR 时间戳。词级命中取短语首字所在词的 `start`。
- 仅句级 ASR：只接受短语位于句首的命中（取句 `start`）；短语在句中 → `unresolved_no_word_timing`，**禁止按字符比例估算**。
- 状态：`resolved` / `unresolved`（not_found、occurrence_out_of_range、unresolved_no_word_timing）/ `ambiguous`（--strict-multi 下多命中）。
- 退出码：0 全部解析且无告警；1 有未命中/多义/顺序倒退；2 输入错误。

## 3. review_lock.json（预览确认哈希锁）

```json
{
  "schema": "review_lock/v1",
  "project": "AI-00X",
  "locked_at": "2026-12-25T02:10:00-08:00",
  "base_dir": "/workspace/outputs/video-team/<project>/video-project",
  "approval": {"status": "approved", "approved_by": "老朱", "note": "6 帧联系表已确认"},
  "files": [
    {"kind": "source", "path": "src/main.js", "sha256": "<64 hex>", "bytes": 47932},
    {"kind": "frame", "path": "qa/preview_v3/01_frame0_campus_closed.png", "sha256": "<64 hex>", "bytes": 1127271}
  ],
  "manifest_sha256": "<对全部 kind|path|sha256 行再做一次 sha256>",
  "track_dirs": ["src", "qa/preview_v3"]
}
```

```bash
# 预览确认时锁定（approval 先 pending，用户确认后改为 approved 或重新 lock --status approved）
python3 scripts/visual_critique_gate.py lock --source video-project/src video-project/index.html \
  --frame video-project/qa/preview_v3/0*.png --base video-project --project AI-00X \
  --status approved --approved-by 老朱 --out video-project/qa/review_lock.json
# 终渲前校验：改动/缺失 → 退出码 1，旧确认失效
python3 scripts/visual_critique_gate.py verify-lock video-project/qa/review_lock.json --require-approved
```

- 路径相对 `base_dir` 保存，项目整体搬迁后用 `--base` 指定新根目录。
- 锁定目录里出现的新增同类文件默认只列出提示；`--fail-on-added` 时也判失败。
- `--require-approved`：`approval.status` 不是 `approved` 即失败。

## 4. 1080p 视觉自评阈值表（measure 默认值）

| 检查 | 指标 | WARN | FAIL |
| --- | --- | --- | --- |
| 死黑 | 亮度 < 10 的像素占比 | ≥ 0.35 | ≥ 0.60 |
| 过曝 | 亮度 > 250 的像素占比 | ≥ 0.10 | ≥ 0.25 |
| 整体曝光 | 平均亮度 | < 25 或 > 230 | — |
| 画面几乎无变化 | 相邻帧 / 三联帧归一化 MAE（0–1） | 变化像素占比 < 0.01 | MAE < 0.004 |
| 底部字幕安全区 | 底部 12% 区域平均亮度 | ≥ 200（白字对比不足） | ≥ 235 |
| 底部字幕安全区 | 白字(235) 与该区域平均相对亮度的 WCAG 对比度 | < 3.0 | — |
| 底部字幕安全区 | 该区域亮度标准差 | > 60（背景杂乱） | — |
| 主体过小 | 非背景像素占比（四边 4% 边框中位色为背景，色距 > 28） | < 0.18 | < 0.12 |
| 非单帧 | 画幅不是 16:9 / 9:16（联系表、对比拼图） | 提示 | — |
| 上一轮最弱帧 | 同名帧前后差分 MAE | < 0.002 视为未实质修改 | — |
| 全片黑场/空白（R1） | 连续 ≥ 2 帧平均亮度 < 18 且标准差 < 0.04，或标准差 < 0.025 | — | 计数 > 0 |
| 短闪切（R1） | 1～8 帧插入与前后镜头都明显不同的画面 | — | 计数 > 0 |
| 黑边（R6） | 上下或左右近黑边 > 画面高度 4% | — | 是 |
| 近静止（R4） | 帧差 < 0.0008 且持续 ≥ 2 秒 | 单段全静止 > 3 秒，或合计 > 25% | — |
| 主体在画（R2） | 当前主体屏幕占比 | — | < 0.12 |
| 引导线（R7） | 引导线进入底部 12% | — | 是 |
| 视频码率（R11） | 1080p 主片视频码率 | < 8 Mbps | < 6 Mbps 且细部检查失败 |

```bash
python3 scripts/visual_critique_gate.py measure qa/preview_v3/0*.png --out qa/measure_r1.json
python3 scripts/visual_critique_gate.py measure qa/preview_v3_probe7 --triplet "in.png,mid.png,out.png" --out qa/measure_motion.json
python3 scripts/visual_critique_gate.py measure qa/preview_r2/0*.png --prev-json qa/measure_r1.json --out qa/measure_r2.json
```

退出码：0 无 FAIL；1 有 FAIL（`--strict-warn` 时 WARN 也返回 1）；2 输入错误。阈值可用 `--thresholds file.json` 覆盖。

局限：像素测量不能判断 3D 标签互相重叠或标签压住主体，这两项仍需人工看联系表，或由渲染端导出标签屏幕包围盒后另行比对。每轮只修最弱 1 帧，最多 3 轮。

## 5. 3D 标签碰撞分离（纯函数参考）

输入为当帧各标签的屏幕矩形，输出分离后的位置；不读写跨帧状态，因此任意 `seekTo(t)` 结果一致。

```js
// labels: [{id, x, y, w, h, ax, ay}]  x,y 为矩形左上角；ax,ay 为锚点屏幕坐标
// safe: {left, top, right, bottom}  bottom 已扣除底部字幕安全区（画面高 × 12%）
function separateLabels(labels, safe, iterations = 8, gap = 8) {
  const out = labels.map(l => ({ ...l }));
  for (let k = 0; k < iterations; k++) {
    for (let i = 0; i < out.length; i++) {
      for (let j = i + 1; j < out.length; j++) {
        const a = out[i], b = out[j];
        const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x) + gap;
        const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y) + gap;
        if (ox > gap && oy > gap) {            // 有重叠
          if (oy <= ox) {                       // 沿较小重叠方向推开
            const s = oy / 2, dir = a.y <= b.y ? -1 : 1;
            a.y += dir * s; b.y -= dir * s;
          } else {
            const s = ox / 2, dir = a.x <= b.x ? -1 : 1;
            a.x += dir * s; b.x -= dir * s;
          }
        }
      }
    }
    for (const l of out) {                      // 夹回安全区，避开底部字幕
      l.x = Math.min(Math.max(l.x, safe.left), safe.right - l.w);
      l.y = Math.min(Math.max(l.y, safe.top), safe.bottom - l.h);
    }
  }
  // 引导线接到标签离锚点最近的边中点
  for (const l of out) {
    const mids = [[l.x, l.y + l.h / 2], [l.x + l.w, l.y + l.h / 2], [l.x + l.w / 2, l.y], [l.x + l.w / 2, l.y + l.h]];
    l.leaderEnd = mids.reduce((p, q) =>
      Math.hypot(q[0] - l.ax, q[1] - l.ay) < Math.hypot(p[0] - l.ax, p[1] - l.ay) ? q : p);
  }
  return out;
}
```

同屏标签仍 ≤ 2；分离只移动标签与引导线端点，不改场景几何与相机主轨迹。

## 6. WebGL 渲染器启动诊断（只打印，不降画质）

```js
function diagnoseRenderer(renderer) {
  const gl = renderer.getContext();
  const ext = gl.getExtension("WEBGL_debug_renderer_info");
  const name = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
  const software = /swiftshader|llvmpipe|software|microsoft basic render/i.test(String(name));
  console.info("[renderer]", name, software ? "→ 软件渲染：预计显著变慢，建议改用本机 GPU（如 Mac GPU）渲染" : "→ 硬件渲染");
  return { name: String(name), software };
}
// 只用于日志与选择渲染机器；不得据此关闭阴影、后处理或降低分辨率。
```
