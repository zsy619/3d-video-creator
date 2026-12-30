# qa-tools（v1.3 新增）

- `verify_output_vertical.py`：成片结构 QA（1080×1920/60fps/H.264 avc1/yuv420p/tv+bt709/AAC 48k/时长/帧数/全量解码/真峰值≤-1.5 dBTP）。
  `python3 verify_output_vertical.py final.mp4 --expected-duration 64 --report qa.json`
  已在样片（3840×2160@30 H.264）上以对应参数实测通过；改编自 sunxiayi/make-blender-education-video-skill（MIT）的 verify_output.py。
- `motion_qa.template.json`：5 阶段入/中/出三联帧动效自检表。
- `claim_ledger.template.json`：事实清单（verified/inferred/conceptual）模板。
- `temporal_scan.py`：全片时间扫描（R1 黑场/灰空白/1～8 帧短闪切，R4 近静止，R6 黑边，R11 视频码率），并列出镜头切点。依赖 Python 3 + numpy + ffmpeg/ffprobe，Pillow 可选（接触表标注时间）。
  `python3 temporal_scan.py final.mp4 --out qa/temporal_scan.json`
  `python3 temporal_scan.py final.mp4 --out qa/temporal_scan.json --sheets qa/cut_sheets`（为每个切点导出前后各 0.5 秒、12fps 的加密接触表，供人工查看）
  退出码：0 PASS；1 WARN（无 FAIL）；2 FAIL；3 输入或运行错误。结果写入 `--out` 指定的 JSON。
  已在 AI-003 v1/v2、AI-002 v3、AI-001 v8 四部主片上验证：v1 检出 64.292–65.042s 灰空白与 105.458–105.667s 紫色闪切，v2 两处均为 0；AI-002 检出 91.75–92.208s 与 153.375–153.833s 黑场过渡；AI-001 检出上下黑边与近静止合计 71.8%。
