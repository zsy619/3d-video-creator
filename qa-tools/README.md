# qa-tools（v1.3 新增）

- `verify_output_vertical.py`：成片结构 QA（1080×1920/60fps/H.264 avc1/yuv420p/tv+bt709/AAC 48k/时长/帧数/全量解码/真峰值≤-1.4 dBTP）。
  `python3 verify_output_vertical.py final.mp4 --expected-duration 64 --report qa.json`
  已在样片（3840×2160@30 H.264）上以对应参数实测通过；改编自 sunxiayi/make-blender-education-video-skill（MIT）的 verify_output.py。
- `motion_qa.template.json`：5 阶段入/中/出三联帧动效自检表。
- `claim_ledger.template.json`：事实清单（verified/inferred/conceptual）模板。
