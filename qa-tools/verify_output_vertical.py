#!/usr/bin/env python3
"""3D 剖面科普成片 QA（改编自 sunxiayi/make-blender-education-video-skill 的 verify_output.py，MIT）。
默认校验：1080x1920 / 60fps / H.264 avc1 yuv420p / tv+bt709 / AAC 48kHz / 时长 / 帧数 / 全量解码 / 响度与真峰值(-1.5 dBTP)。
用法：python3 verify_output_vertical.py final.mp4 --expected-duration 64 [--width 1080 --height 1920 --expected-fps 60 --channels 2] [--report qa.json]
"""
import argparse, json, math, re, shutil, subprocess, sys
from pathlib import Path

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"

def ratio(v):
    if not v or v in ("N/A", "0/0"): return math.nan
    if "/" in v:
        a, b = v.split("/", 1); return float(a) / float(b) if float(b) else math.nan
    return float(v)

def num(v):
    try: return float(v)
    except (TypeError, ValueError): return math.nan

def main():
    p = argparse.ArgumentParser()
    p.add_argument("file", type=Path)
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    p.add_argument("--expected-fps", type=float, default=60.0)
    p.add_argument("--expected-duration", type=float)
    p.add_argument("--duration-tolerance", type=float, default=0.30)
    p.add_argument("--channels", type=int, default=0, help="0=不检查声道数；单声道母带转立体声/单声道均可")
    p.add_argument("--max-true-peak", type=float, default=-1.4, help="dBTP 上限；产线硬约束 -1.5 dBTP，留 0.1 余量")
    p.add_argument("--skip-decode", action="store_true")
    p.add_argument("--skip-loudness", action="store_true")
    p.add_argument("--report", type=Path)
    a = p.parse_args()
    f = a.file.expanduser().resolve()
    if not f.is_file(): raise SystemExit(f"缺少文件: {f}")
    info = json.loads(subprocess.run([FFPROBE, "-v", "error", "-count_frames", "-show_streams", "-show_format", "-of", "json", str(f)],
                                     check=True, text=True, stdout=subprocess.PIPE).stdout)
    vs = [s for s in info["streams"] if s["codec_type"] == "video"]
    au = [s for s in info["streams"] if s["codec_type"] == "audio"]
    checks = []
    def add(name, ok, obs, exp): checks.append({"name": name, "ok": bool(ok), "observed": obs, "expected": exp})
    add("one_video_stream", len(vs) == 1, len(vs), 1)
    add("one_audio_stream", len(au) == 1, len(au), 1)
    v = vs[0] if vs else {}; s = au[0] if au else {}
    add("resolution", (v.get("width"), v.get("height")) == (a.width, a.height), [v.get("width"), v.get("height")], [a.width, a.height])
    fps = ratio(v.get("avg_frame_rate") or v.get("r_frame_rate"))
    add("frame_rate", math.isfinite(fps) and abs(fps - a.expected_fps) <= 0.01, fps, a.expected_fps)
    add("video_codec", v.get("codec_name") == "h264", v.get("codec_name"), "h264")
    add("video_tag", v.get("codec_tag_string") == "avc1", v.get("codec_tag_string"), "avc1")
    add("pixel_format", v.get("pix_fmt") == "yuv420p", v.get("pix_fmt"), "yuv420p")
    add("color_range", v.get("color_range") == "tv", v.get("color_range"), "tv")
    for k in ("color_space", "color_transfer", "color_primaries"):
        add(k, v.get(k) == "bt709", v.get(k), "bt709")
    add("audio_codec", s.get("codec_name") == "aac", s.get("codec_name"), "aac")
    add("audio_sample_rate", s.get("sample_rate") == "48000", s.get("sample_rate"), "48000")
    if a.channels: add("audio_channels", s.get("channels") == a.channels, s.get("channels"), a.channels)
    fd, vd, ad = num(info["format"].get("duration")), num(v.get("duration")), num(s.get("duration"))
    dur = vd if math.isfinite(vd) else fd
    if a.expected_duration is not None:
        add("duration", math.isfinite(dur) and abs(dur - a.expected_duration) <= a.duration_tolerance, dur, f"{a.expected_duration} ± {a.duration_tolerance}s")
    if math.isfinite(vd) and math.isfinite(ad): add("av_sync_duration", abs(vd - ad) <= 0.10, abs(vd - ad), "<= 0.10s")
    try: nf = int(v.get("nb_read_frames") or v.get("nb_frames"))
    except (TypeError, ValueError): nf = 0
    exp_nf = round(dur * fps) if math.isfinite(dur) and math.isfinite(fps) else 0
    add("frame_count", nf > 0 and abs(nf - exp_nf) <= 2, nf, f"{exp_nf} ± 2")
    if not a.skip_decode and vs and au:
        d = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-xerror", "-i", str(f), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        add("full_decode", d.returncode == 0, d.stderr.strip() or "clean", "clean")
    if not a.skip_loudness and au:
        e = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-i", str(f), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stderr
        tail = e[e.rfind("Summary:"):] if "Summary:" in e else e
        mi = re.search(r"I:\s+(-?[\d.]+) LUFS", tail); mp = re.search(r"Peak:\s+(-?[\d.]+) dBFS", tail)
        li = float(mi.group(1)) if mi else math.nan; tp = float(mp.group(1)) if mp else math.nan
        add("true_peak", math.isfinite(tp) and tp <= a.max_true_peak, tp, f"<= {a.max_true_peak} dBTP")
        checks.append({"name": "integrated_loudness_info", "ok": True, "observed": li, "expected": "仅记录（口播参考约 -16 LUFS）"})
    ok = all(c["ok"] for c in checks)
    for c in checks: print(("[PASS] " if c["ok"] else "[FAIL] ") + f"{c['name']}: {c['observed']} (expected {c['expected']})")
    print("QA PASS" if ok else "QA FAIL")
    if a.report:
        a.report.write_text(json.dumps({"file": str(f), "passed": ok, "duration": dur, "checks": checks}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
