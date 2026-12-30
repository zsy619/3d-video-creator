# 场景契约：建模蓝图、几何来源、3D 锚点与运动扫检

> 配套脚本：`scripts/scene_contract_check.py`。事实是否成立仍以上游三态清单为准；本契约只把已核验事实落成可建模、可扫检的零件与间隙，不新增参数。
> 来源方法：从开源技能 `cyfcyfff/3d-cutaway-explainer`（MIT）萃取并改写，已去掉其固定暗色棚拍、外部 SRT 字符权重切分和竖屏专用 HUD。

## 1. 何时写 `mechanism_spec.json`

在写 3D 代码之前、上游事实清单校验通过之后。它是分镜、模型、标签锚点和扫检共用的一份契约。

```json
{
  "schema": "mechanism_spec/v1",
  "project": "AI-00X",
  "route": "B",
  "geometry_source": "procedural_threejs",
  "geometry_source_reason": "规则硬表面与可参数化间隙，程序化几何迭代最快",
  "parts": [
    {
      "id": "cold_plate",
      "label_zh": "冷板",
      "status": "verified",
      "claim_ids": ["C12"],
      "anchor_required": true
    }
  ],
  "kinematics": {
    "master": "主运动量名称",
    "ratios": "从动量相对主运动量的比例，必须能回溯到事实清单或标明示意",
    "monotonic": ["masterAngle"]
  },
  "clearances": [
    {"id": "plate_to_lid", "a": "cold_plate", "b": "lid", "min_gap": 0.02, "unit": "scene"}
  ],
  "spatial_invariants": [
    "冷却液入口与出口侧别全片保持一致，不因镜头环绕改口"
  ],
  "qa_do_not_do": [
    "不要把已核验的流向画反",
    "引导线必须从零件上的 Object3D 锚点投影，禁止手写固定屏幕坐标",
    "旁白说到剖开之前，外壳保持闭合"
  ],
  "max_simultaneous_labels": 2
}
```

| 字段 | 要求 |
| --- | --- |
| route | `A` / `B` / `C`，沿用现有三路线，不另起一套后端编号 |
| geometry_source | 见 §2。必须与 route 匹配 |
| parts[].id | 全片唯一，模型节点、锚点报告、标签共用这个 id |
| parts[].claim_ids | 至少一个上游清单编号。清单里没有的结构不得写成零件 |
| parts[].status | `verified` / `inferred` / `conceptual`，与清单一致 |
| clearances | 有相对运动或剖切的零件，建模前写下最小间隙。单位在同一场景内一致即可 |
| spatial_invariants | 输入/输出、冷/热、高低压的空间侧别。旁白不要改写成「左边蓝色」这类屏幕方位 |
| qa_do_not_do | 至少一条本题材禁错项 |

```bash
python3 scripts/scene_contract_check.py spec research/mechanism_spec.json \
  --ledger research/fact_sheet.json --report qa/mechanism_spec_check.json
```

`--ledger` 只接受含 `claims[].id` 的 JSON。Markdown 清单先导出为该 JSON，或省略 `--ledger`，再人工核对编号。

## 2. 几何来源（挂在既有三路线之下）

先探测本机，再推荐一个来源，由用户确认后写入 `geometry_source`。不得因为某个工具「更 3D」就静默切换。工具缺失时停下说明，改用已可用的来源，不用静图冒充。

```bash
command -v sculta || echo "sculta: not found"
command -v blender || ls /Applications/Blender.app/Contents/MacOS/Blender 2>/dev/null || echo "blender: not found"
```

| geometry_source | 路线 | 何时推荐 | 约束 |
| --- | --- | --- | --- |
| `reference_overlay` | A | 复杂曲面难以重建，参考图 + Three.js 叠层足够讲清 | 参考图只作画面层，图内禁字 |
| `procedural_threejs` | B | 规则硬表面、管路、风扇、阀门、可参数化剖面 | 默认推荐。参考图只作蓝图 |
| `sculta_glb` | B | 精密齿轮、擒纵、螺纹、需要水密布尔剖切的壳体，且本机有 Sculta 或可用其 WASM | 多零件分别导出，不要把会动的零件布尔并成一体。导入后核对 Z-up 到 Y-up |
| `blender_glb` | B | 有机剖面、曲面外壳、细分倒角，且 Blender 可用 | `blender --background` 导出 glb，`export_yup=True`，节点按零件 id 命名，动画仍由 Three.js 的 `seekTo` 驱动 |
| `external_asset` | B | 用户已提供 `glb` / `gltf` / `obj` / `stl` | 先查层级、轴心、比例和许可。实体外壳可用 `renderer.localClippingEnabled` 加动画裁剪平面剖开 |
| `blender_render` | C | 流体、焦散、体积烟等 WebGL 只能示意的题材，且用户点名并实测 Blender 可用 | 关键帧仍对齐已解析的 cue 绝对秒。标签、字幕作为叠加层合成，不把字做进模型贴图 |

A/B/C 的选择原则不变：C 路线先实测可用；未点名时不默认切到 Blender 原生渲染。

## 3. 运动必须是时间的纯函数

- 所有零件状态由 `computeState(t)` 一类纯函数给出，禁止用 `dt` 积分或跨帧累加。同一个 `t` 多次 `seekTo` 必须得到同一画面。
- 从动量由主运动量按声明比例算出，不单独积分。
- 连杆两端用两端点坐标每帧重算朝向，避免关节在某些时刻脱开。
- 接触件（凸轮与挺杆、盖板与密封面）在应当接触的相位不得留可见缝，也不得互相穿透。

这些规则写进 `qa_do_not_do` 或 `clearances`，再由扫检报告核对数值。

## 4. 剖切可读性（按题材选用，不改变主题灯光）

- 可拆前壳跟随真实外轮廓，用倒角而不是未处理的方盒。闭合阶段只保留细缝，剖开时前移并淡出。旁白说到剖开之前保持闭合。
- 剖开的实体壁面补一层平整切面，让壁厚读成切开的实体，而不是纸片。
- 会挡住连杆、轴、触点的次要零件放到主机构后方，保证讲解角度下内部运动可见。
- 需要看清内部流动的管路，用朝向镜头的半剖通道，而不是整根不透明或磨砂发光管。
- 腔内示意体积收在壁面以内，不穿出外壳或阀杆。
- 选择性辉光只给火花、电弧和明确的高亮流核。阈值保持偏高，避免陶瓷、拉丝金属整片发白。背景和色温仍按主题物理语境，不套固定暗色棚拍。

程序化拉丝、切面斜纹可以作为材质细节，但必须确定性生成（固定种子），不能每帧重新随机。

## 5. 3D 锚点投影

标签锚点是运动零件的子 `Object3D`，不是屏幕上的固定像素。

```js
// anchor 已作为子节点挂到对应零件上
const tmp = new THREE.Vector3();
function projectAnchor(anchor, camera, width, height) {
  anchor.getWorldPosition(tmp);
  const inFront = tmp.clone().applyMatrix4(camera.matrixWorldInverse).z < 0;
  tmp.project(camera);
  return {
    x: (tmp.x * 0.5 + 0.5) * width,
    y: (-tmp.y * 0.5 + 0.5) * height,
    inFront,
  };
}
```

- 每次 `seekTo(t)` 后重新投影。零件运动或相机运动时，引导线跟着走。
- 标签矩形仍用 `contracts.md` §5 的纯函数分离；同屏可见标签 ≤ 2。
- 页面可暴露 `window.__getAnchorReport__()`，返回 `{ [partId]: { x, y, inFront, visible } }`。`visible: false` 表示该时刻标签按分镜隐藏，不参加安全区和同屏计数。
- `window.seekTo(t)` 建议返回紧凑 telemetry（至少包含要扫检的单调量和间隙），供导出扫检报告。

## 6. 扫检报告 `scene_sweep.json`

在预览关键帧之外，沿 `[0, duration]` 均匀取样。短片建议不少于 200 个时刻；主片按时长加密，但不少于 200。

```json
{
  "schema": "scene_sweep/v1",
  "width": 1920,
  "height": 1080,
  "duration": 367.75,
  "required_anchors": ["cold_plate"],
  "monotonic": ["masterAngle"],
  "clearance_min": {"plate_to_lid": 0.02},
  "margin_ratio": 0.03,
  "subtitle_safe_ratio": 0.12,
  "samples": [
    {
      "t": 12.5,
      "telemetry": {"masterAngle": 40.0},
      "clearances": {"plate_to_lid": 0.08},
      "anchors": {
        "cold_plate": {"x": 960, "y": 500, "inFront": true, "visible": true}
      }
    }
  ]
}
```

每个样本都要带上全部必需锚点的键。该时刻不显示的标签写 `"visible": false`。

```bash
python3 scripts/scene_contract_check.py sweep qa/scene_sweep.json \
  --spec research/mechanism_spec.json --min-samples 200 --report qa/scene_sweep_check.json
```

脚本检查：

- telemetry、间隙、锚点坐标中的非有限值；JavaScript `JSON.stringify` 会把 `NaN` 写成 `null`，`null` 同样判失败。
- `monotonic` 列出的量随时间回退。
- 声明过的间隙低于 `min_gap`，或样本没有报告该间隙。
- 可见锚点在相机后方，或落在安全区外（默认左右/上边距 3%，底部扣除 12% 字幕安全区）。
- 同一时刻可见标签超过 2 个。
- `mechanism_spec` 里 `anchor_required: true` 的零件从未出现在报告中。

每个样本增加当前主体 `hero_id`、主体屏幕占比 `hero_screen_ratio` 和主体中心是否在画内 `hero_center_in_frame`。主体占比 < 0.12 或中心出画即失败。标签可见时记录引导线是否进入底部 12% 字幕安全区，进入即失败。

扫检通过不等于画面合格。标签互相重叠、标签压住主体、材质和事实错误，仍按视觉自评和人工联系表处理。扫检也不能替代预览确认哈希锁。

## 7. 明确不从该开源技能搬入的做法

- 不把外部 `.srt` 的字符权重切分当作动作 cue 时间。动作时间仍只取同时间基 ASR。
- 不把默认成片改成 9:16、30fps 草稿或对方的 CRF 18。主片仍是 16:9 24fps，Shorts 仍是 9:16 60fps。
- 不加入常驻标题 HUD、阶段读数卡或画面内比例徽章。
- 不把参考图和渲染背景锁成同一套暗色棚拍色。
