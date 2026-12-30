#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全片时间扫描 temporal_scan.py

落实 3d-science-cutaway-production 技能的成片时间/构图规则：
  R1  黑场 / 灰空白 / 短闪切：计数必须为 0，任一处即 FAIL
  R4  近静止：相邻帧差 < 0.0008 且持续 >= 2 秒；单段全静止 > 3 秒 WARN；合计 > 25% WARN
  R6  黑边：上下或左右近黑带 > 画面高度 4% FAIL
  R11 码率：ffprobe 视频码率 < 8 Mbps WARN；< 6 Mbps 另提示须抽最细结构帧做细部检查
并检测镜头切点，可按 --sheets 为每个切点导出前后各 0.5 秒、>= 12fps 的加密接触表。

依赖：Python 3 + numpy + ffmpeg/ffprobe。Pillow 可选，仅用于在接触表上标注时间；没有 Pillow 时用 ffmpeg drawtext。

用法：
  python3 temporal_scan.py final.mp4 --out qa/temporal_scan.json
  python3 temporal_scan.py final.mp4 --out qa/temporal_scan.json --sheets qa/cut_sheets

退出码：0 PASS；1 WARN（无 FAIL）；2 FAIL；3 输入或运行错误。

检测设计（默认在 320 宽的缩小画面上逐帧流式解码，只保留每帧的标量指标，内存占用与片长无关）：
  灰度 = 0.299R + 0.587G + 0.114B，0–255。
  黑场：平均亮度 < 18 且 灰度标准差/255 < 0.04。
  低标准差空白：灰度标准差/255 < 0.025。
  灰空白（补充判据）：底部 12% 字幕区以上区域的平均相邻像素差（边缘能量，0–255）< 1.0。
      原因：平滑渐变背景上的灰空白，全局标准差会被上下渐变和字幕抬高（AI-003 v1 约 64.3–65.0 秒
      的灰空白标准差约 0.17），只看标准差会漏检；而平滑背景的局部边缘能量很低。
  以上任一条件连续 >= --min-frames（默认 2）帧即记为一处黑场/空白。
  短闪切：长度 1～8 帧的片段，进入和离开时的相邻帧差都 >= 0.06，片段内部相邻帧差
      <= 0.25 × 两侧较小的跳变（片段内部近似静止），且两侧跳变 >= 4 × 片段前后邻近帧差的中位数
      （前后镜头本身是稳定的，排除快速运镜和叠化过程中的局部峰值）。
      这覆盖两种情况：插入画面后回到原镜头（前后帧彼此相似），以及在两个不同镜头之间插入
      1～8 帧的异画面（AI-003 v1 约 105.46–105.67 秒的紫色闪切属于后者，前后镜头并不相同）。
  近静止：相邻帧平均绝对差/255 < 0.0008 的连续段，时长 = 连续帧差个数 / fps。
  黑边：从画面边缘向内数连续的“平黑”行/列。平黑 = 中位数 <= 20、亮度 <= 24 的像素占比 >= 95%、
      行内标准差 <= 4。允许跨越不超过画面高度 6% 的非平黑行（字幕压在黑边上），前提是跨过后
      仍是平黑行。黑边厚度按占画面高度的比例计算，左右黑边同样以画面高度为分母。
      全画面黑场/空白帧不计入黑边统计。某一侧黑边超限的帧累计 >= 0.5 秒即 FAIL。
  切点：相邻帧差 > 0.045，且 > 3 × 前后邻近帧差中位数，并且是局部峰值。
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

import numpy as np

SCHEMA = "temporal_scan/v1"


class InputError(Exception):
    pass


def parse_rate(s):
    try:
        if s and "/" in s:
            a, b = s.split("/")
            return float(a) / float(b) if float(b) else 0.0
        return float(s)
    except Exception:
        return 0.0


def probe(path):
    cmd = ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise InputError("ffprobe 失败：" + p.stderr.strip()[:400])
    info = json.loads(p.stdout)
    v = [s for s in info.get("streams", []) if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    if not v:
        raise InputError("没有视频流")
    v = v[0]
    a = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    fps = parse_rate(v.get("avg_frame_rate")) or parse_rate(v.get("r_frame_rate"))
    if not fps:
        raise InputError("无法读取帧率")
    fmt = info.get("format", {})
    duration = float(v.get("duration") or fmt.get("duration") or 0.0)
    vb = v.get("bit_rate")
    source = "stream.bit_rate"
    if vb in (None, "N/A", "0"):
        vb = None
        # 退回：逐包累加视频包大小
        q = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=size",
                            "-of", "csv=p=0", path], capture_output=True, text=True)
        if q.returncode == 0 and duration > 0:
            total = 0
            for line in q.stdout.splitlines():
                line = line.strip().rstrip(",")
                if line.isdigit():
                    total += int(line)
            if total:
                vb = total * 8.0 / duration
                source = "packet_sum/duration"
    if vb is None and fmt.get("bit_rate") and duration > 0:
        fb = float(fmt["bit_rate"])
        ab = sum(float(s.get("bit_rate") or 0) for s in a)
        vb = fb - ab if ab else fb
        source = "format.bit_rate-audio" if ab else "format.bit_rate"
    return {
        "width": int(v["width"]),
        "height": int(v["height"]),
        "fps": fps,
        "r_frame_rate": v.get("r_frame_rate"),
        "avg_frame_rate": v.get("avg_frame_rate"),
        "codec": v.get("codec_name"),
        "pix_fmt": v.get("pix_fmt"),
        "duration": duration,
        "nb_frames": int(v["nb_frames"]) if str(v.get("nb_frames", "")).isdigit() else None,
        "video_bit_rate": float(vb) if vb is not None else None,
        "video_bit_rate_source": source if vb is not None else None,
    }


def runs_of(mask, min_len=1):
    out = []
    n = len(mask)
    i = 0
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            if j - i >= min_len:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


def band_thickness(lines, gap):
    """lines: 从边缘开始排列的行（或列），返回连续黑边厚度（行数）。"""
    med = np.median(lines, axis=1)
    frac = (lines <= 24).mean(axis=1)
    sd = lines.std(axis=1)
    flat = (med <= 20) & (frac >= 0.95) & (sd <= 4.0)
    n = len(flat)
    j = 0
    while True:
        while j < n and flat[j]:
            j += 1
        k = j
        found = -1
        while k < min(n, j + gap):
            if flat[k]:
                found = k
                break
            k += 1
        if found >= 0:
            j = found
            continue
        break
    return j


def decode_metrics(path, width, subtitle_ratio, bar_gap_ratio):
    pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        sw, sh = [int(x) for x in pr.stdout.strip().split(",")[:2]]
    except Exception:
        raise InputError("无法读取分辨率")
    W = int(width)
    H = int(round(sh * W / sw))
    if H % 2:
        H += 1
    H = max(H, 16)
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0", "-vf", f"scale={W}:{H}:flags=area,format=rgb24",
           "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    fs = W * H * 3
    sub = int(round(H * subtitle_ratio))
    gap = max(2, int(round(H * bar_gap_ratio)))
    means, stds, edges, diffs = [], [], [], []
    bars = []
    prev = None
    while True:
        buf = proc.stdout.read(fs)
        if len(buf) < fs:
            break
        f = np.frombuffer(buf, dtype=np.uint8).reshape(H, W, 3).astype(np.float32)
        g = f[..., 0] * 0.299 + f[..., 1] * 0.587 + f[..., 2] * 0.114
        means.append(float(g.mean()))
        stds.append(float(g.std()) / 255.0)
        top = g[: H - sub] if H - sub >= 4 else g
        e = (np.abs(np.diff(top, axis=1)).mean() + np.abs(np.diff(top, axis=0)).mean()) / 2.0
        edges.append(float(e))
        if prev is not None:
            diffs.append(float(np.abs(g - prev).mean()) / 255.0)
        prev = g
        bars.append((band_thickness(g, gap) / H, band_thickness(g[::-1], gap) / H,
                     band_thickness(g.T, gap) / H, band_thickness(g.T[::-1], gap) / H))
    proc.stdout.close()
    err = proc.stderr.read().decode("utf-8", "replace")
    rc = proc.wait()
    if rc != 0 and not means:
        raise InputError("ffmpeg 解码失败：" + err.strip()[:400])
    return {
        "W": W, "H": H,
        "mean": np.array(means), "std": np.array(stds), "edge": np.array(edges),
        "diff": np.array(diffs), "bars": np.array(bars).reshape(-1, 4),
        "decode_warning": err.strip()[:400] if rc != 0 else "",
    }


def iv(a, b, fps, **extra):
    d = {"start": round(a / fps, 3), "end": round(b / fps, 3), "frames": int(b - a),
         "duration": round((b - a) / fps, 3), "start_frame": int(a), "end_frame_exclusive": int(b)}
    d.update(extra)
    return d


def detect_flashes(diff, fps, args):
    n = len(diff) + 1
    hits = []
    for w in range(args.flash_min_frames, args.flash_max_frames + 1):
        for s in range(1, n - w):
            jin = diff[s - 1]
            jout = diff[s + w - 1]
            if jin < args.flash_jump or jout < args.flash_jump:
                continue
            inner = diff[s: s + w - 1]
            innermax = float(inner.max()) if len(inner) else 0.0
            if innermax > args.flash_inner_ratio * min(jin, jout):
                continue
            pre = diff[max(0, s - 6): s - 1]
            post = diff[s + w: min(len(diff), s + w + 5)]
            ctx = max(float(np.median(pre)) if len(pre) else 0.0, float(np.median(post)) if len(post) else 0.0)
            if min(jin, jout) < args.flash_context_ratio * max(ctx, 0.002):
                continue
            hits.append({"s": s, "e": s + w, "w": w, "jin": float(jin), "jout": float(jout),
                         "inner": innermax, "ctx": ctx})
    # 合并重叠窗口，保留最长的
    hits.sort(key=lambda h: (h["s"], -h["w"]))
    merged = []
    for h in hits:
        if merged and h["s"] < merged[-1]["e"]:
            if h["w"] > merged[-1]["w"]:
                merged[-1] = h
            continue
        merged.append(h)
    return merged


def detect_cuts(diff, fps, args):
    cuts = []
    L = len(diff)
    for i in range(L):
        lo = max(0, i - 6)
        hi = min(L, i + 7)
        nb = np.concatenate([diff[lo:max(lo, i - 1)], diff[i + 2:hi]])
        base = float(np.median(nb)) if len(nb) else 0.0
        if (diff[i] > args.cut_min_diff and diff[i] > args.cut_ratio * max(base, 0.0015)
                and diff[i] >= diff[max(0, i - 1)] and diff[i] >= diff[min(L - 1, i + 1)]):
            cuts.append(i + 1)
    merged = []
    for c in cuts:
        if merged and c - merged[-1] <= 2:
            continue
        merged.append(c)
    return merged


def make_sheets(path, cuts, fps, outdir, half=0.5, sheet_fps=12.0, cols=6, nframes=None):
    """每个切点一张接触表：前后各 half 秒、sheet_fps 采样。

    所有切点需要的帧合并成一次顺序解码（select 按帧号取帧），避免对每一格都从片头重新解码。
    """
    os.makedirs(outdir, exist_ok=True)
    try:
        from PIL import Image, ImageDraw, ImageFont
        have_pil = True
    except Exception:
        have_pil = False
    font = None
    if have_pil:
        for fp in ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, 18)
                    break
                except Exception:
                    pass
    step = 1.0 / sheet_fps
    kmax = int(round(half * sheet_fps))
    plans = []
    wanted = set()
    for ci, c in enumerate(cuts):
        tc = c / fps
        frames = []
        for k in range(-kmax, kmax + 1):
            t = tc + k * step
            if t < 0:
                continue
            fr = int(math.floor(t * fps + 1e-6))
            if nframes is not None and fr >= nframes:
                continue
            frames.append(fr)
        plans.append((ci, c, frames))
        wanted.update(frames)
    if not wanted:
        return []
    # 每个切点取窗口首尾帧为一个区间，再合并重叠/相邻区间；逐帧 eq() 相加在帧数多时会超出 ffmpeg 表达式长度限制
    spans = sorted([min(f), max(f)] for _, _, f in plans if f)
    ranges = []
    for a, b in spans:
        if ranges and a <= ranges[-1][1] + 1:
            ranges[-1][1] = max(ranges[-1][1], b)
        else:
            ranges.append([a, b])
    seq = [fr for a, b in ranges for fr in range(a, b + 1)]
    tmp = tempfile.mkdtemp(prefix="tscan_")
    sheets = []
    try:
        expr = "+".join(f"between(n\\,{a}\\,{b})" for a, b in ranges)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-map", "0:v:0",
                        "-vf", f"select='{expr}',scale=320:-2", "-vsync", "0",
                        "-start_number", "0", os.path.join(tmp, "s_%05d.png")], capture_output=True)
        got = {}
        for j, fr in enumerate(seq):
            fp = os.path.join(tmp, f"s_{j:05d}.png")
            if os.path.exists(fp):
                got[fr] = fp
        for ci, c, frames in plans:
            tc = c / fps
            files = [(got[fr], fr / fps) for fr in frames if fr in got]
            if not files:
                continue
            out = os.path.join(outdir, f"cut_{ci:03d}_{tc:08.3f}s.png")
            if have_pil:
                ims = [Image.open(fp).convert("RGB") for fp, _ in files]
                tw, th = ims[0].size
                rows = int(math.ceil(len(ims) / cols))
                sheet = Image.new("RGB", (cols * tw, rows * th), (0, 0, 0))
                dr = ImageDraw.Draw(sheet)
                for j, (im, (_, tt)) in enumerate(zip(ims, files)):
                    x = (j % cols) * tw
                    y = (j // cols) * th
                    sheet.paste(im, (x, y))
                    label = f"{tt:.3f}s" + ("  CUT" if abs(tt - tc) < 0.5 / fps else "")
                    dr.rectangle([x, y, x + 8 * len(label) + 8, y + 24], fill=(0, 0, 0))
                    dr.text((x + 4, y + 2), label, fill=(255, 255, 0) if "CUT" in label else (255, 255, 255), font=font)
                sheet.save(out)
            else:
                lst = os.path.join(tmp, "list.txt")
                with open(lst, "w") as fh:
                    for fp, _ in files:
                        fh.write(f"file '{fp}'\n")
                rows = int(math.ceil(len(files) / cols))
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst,
                                "-vf", f"tile={cols}x{rows}", "-frames:v", "1", out], capture_output=True)
            if os.path.exists(out):
                sheets.append({"cut_time": round(tc, 3), "path": out, "frames": len(files),
                               "sample_fps": sheet_fps, "labeled": have_pil})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return sheets


def main():
    ap = argparse.ArgumentParser(description="3D 剖面成片全片时间扫描（R1/R4/R6/R11）")
    ap.add_argument("video")
    ap.add_argument("--out", default="qa/temporal_scan.json")
    ap.add_argument("--sheets", default=None, help="切点加密接触表输出目录（不给则不导出）")
    ap.add_argument("--width", type=int, default=320, help="分析用缩小宽度，默认 320")
    ap.add_argument("--min-frames", type=int, default=2, help="黑场/空白最少连续帧数，默认 2")
    ap.add_argument("--black-mean", type=float, default=18.0)
    ap.add_argument("--black-std", type=float, default=0.04)
    ap.add_argument("--blank-std", type=float, default=0.025)
    ap.add_argument("--gray-edge", type=float, default=1.0, help="灰空白边缘能量阈值（0–255），默认 1.0；<=0 关闭")
    ap.add_argument("--subtitle-ratio", type=float, default=0.12, help="边缘能量计算时排除的底部字幕区比例")
    ap.add_argument("--flash-min-frames", type=int, default=1)
    ap.add_argument("--flash-max-frames", type=int, default=8)
    ap.add_argument("--flash-jump", type=float, default=0.06)
    ap.add_argument("--flash-inner-ratio", type=float, default=0.25)
    ap.add_argument("--flash-context-ratio", type=float, default=4.0)
    ap.add_argument("--static-diff", type=float, default=0.0008)
    ap.add_argument("--static-min-sec", type=float, default=2.0)
    ap.add_argument("--static-hold-sec", type=float, default=3.0)
    ap.add_argument("--static-ratio", type=float, default=0.25)
    ap.add_argument("--bar-ratio", type=float, default=0.04)
    ap.add_argument("--bar-gap-ratio", type=float, default=0.06, help="黑边内允许跨越的字幕行高度比例")
    ap.add_argument("--bar-min-sec", type=float, default=0.5, help="某侧黑边超限累计达到该秒数才 FAIL")
    ap.add_argument("--bitrate-warn-mbps", type=float, default=8.0)
    ap.add_argument("--bitrate-detail-mbps", type=float, default=6.0)
    ap.add_argument("--cut-min-diff", type=float, default=0.045)
    ap.add_argument("--cut-ratio", type=float, default=3.0)
    ap.add_argument("--sheet-fps", type=float, default=12.0)
    args = ap.parse_args()

    try:
        if not os.path.isfile(args.video):
            raise InputError("找不到输入文件：" + args.video)
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise InputError("缺少 ffmpeg/ffprobe")
        meta = probe(args.video)
        m = decode_metrics(args.video, args.width, args.subtitle_ratio, args.bar_gap_ratio)
    except InputError as e:
        print("错误：" + str(e), file=sys.stderr)
        return 3

    fps = meta["fps"]
    n = len(m["mean"])
    if n < 2:
        print("错误：解码帧数不足", file=sys.stderr)
        return 3
    duration = n / fps
    mean, std, edge, diff, bars = m["mean"], m["std"], m["edge"], m["diff"], m["bars"]

    # R1 黑场 / 空白
    black = (mean < args.black_mean) & (std < args.black_std)
    lowstd = std < args.blank_std
    gray = edge < args.gray_edge if args.gray_edge > 0 else np.zeros(n, dtype=bool)
    blank_mask = black | lowstd | gray
    blanks = []
    for a, b in runs_of(blank_mask, max(1, args.min_frames)):
        kinds = []
        if black[a:b].any():
            kinds.append("black")
        if lowstd[a:b].any():
            kinds.append("low_std_blank")
        if gray[a:b].any() and not (black[a:b].any() or lowstd[a:b].any()):
            kinds.append("gray_blank")
        elif gray[a:b].any():
            kinds.append("gray_blank")
        blanks.append(iv(a, b, fps, kinds=kinds, min_mean=round(float(mean[a:b].min()), 2),
                         min_std=round(float(std[a:b].min()), 4), min_edge=round(float(edge[a:b].min()), 3)))

    # R1 短闪切
    flashes = []
    for h in detect_flashes(diff, fps, args):
        flashes.append(iv(h["s"], h["e"], fps, jump_in=round(h["jin"], 4), jump_out=round(h["jout"], 4),
                          inner_max_diff=round(h["inner"], 5), context_diff=round(h["ctx"], 5)))

    # R4 近静止
    st = diff < args.static_diff
    static_runs = []
    static_total = 0.0
    longest = 0.0
    for a, b in runs_of(st, 1):
        dur = (b - a) / fps
        longest = max(longest, dur)
        if dur >= args.static_min_sec:
            static_runs.append(iv(a, b + 1, fps, static_duration=round(dur, 3), over_hold=bool(dur > args.static_hold_sec)))
            static_total += dur
    # 修正区间：帧差 a..b-1 覆盖帧 a..b，时长 (b-a)/fps
    for r, (a, b) in zip(static_runs, [x for x in runs_of(st, 1) if (x[1] - x[0]) / fps >= args.static_min_sec]):
        r["end"] = round(b / fps, 3)
        r["duration"] = round((b - a) / fps, 3)
        r["frames"] = int(b - a)
        r["end_frame_exclusive"] = int(b)
    ratio = static_total / duration if duration else 0.0
    holds = [r for r in static_runs if r["over_hold"]]

    # R6 黑边
    bar_valid = ~blank_mask
    sides = ["top", "bottom", "left", "right"]
    bar_report = {}
    bar_fail = False
    for j, name in enumerate(sides):
        v = bars[:, j]
        over = (v > args.bar_ratio) & bar_valid
        secs = float(over.sum()) / fps
        groups = []
        for a, b in runs_of(over, 1):
            groups.append(iv(a, b, fps, max_ratio=round(float(v[a:b].max()), 4)))
        fail = secs >= args.bar_min_sec
        bar_fail = bar_fail or fail
        bar_report[name] = {"frames_over": int(over.sum()), "seconds_over": round(secs, 3),
                            "fraction_over": round(float(over.sum()) / n, 4),
                            "median_ratio": round(float(np.median(v)), 4), "max_ratio": round(float(v.max()), 4),
                            "intervals": groups, "fail": fail}

    # R11 码率
    vb = meta["video_bit_rate"]
    mbps = vb / 1e6 if vb else None
    bitrate = {"video_bit_rate_bps": round(vb) if vb else None, "video_mbps": round(mbps, 3) if mbps else None,
               "source": meta["video_bit_rate_source"], "warn_below_mbps": args.bitrate_warn_mbps,
               "detail_check_below_mbps": args.bitrate_detail_mbps}
    br_warn = False
    if mbps is None:
        bitrate["status"] = "UNKNOWN"
        bitrate["note"] = "无法读取视频码率"
        br_warn = True
    elif mbps < args.bitrate_detail_mbps:
        bitrate["status"] = "WARN"
        bitrate["note"] = f"视频码率 {mbps:.2f} Mbps < {args.bitrate_detail_mbps:g} Mbps，须抽最细结构帧做 100% 细部检查，块效应或细线断裂则重编码"
        br_warn = True
    elif mbps < args.bitrate_warn_mbps:
        bitrate["status"] = "WARN"
        bitrate["note"] = f"视频码率 {mbps:.2f} Mbps < {args.bitrate_warn_mbps:g} Mbps"
        br_warn = True
    else:
        bitrate["status"] = "PASS"
        bitrate["note"] = ""

    cuts = detect_cuts(diff, fps, args)
    cut_list = [{"time": round(c / fps, 3), "frame": int(c), "diff": round(float(diff[c - 1]), 4)} for c in cuts]

    sheets = []
    if args.sheets:
        sheets = make_sheets(args.video, cuts, fps, args.sheets, sheet_fps=max(12.0, args.sheet_fps), nframes=n)

    fails, warns = [], []
    if blanks:
        fails.append(f"R1 黑场/空白 {len(blanks)} 处")
    if flashes:
        fails.append(f"R1 短闪切 {len(flashes)} 处")
    if ratio > args.static_ratio:
        warns.append(f"R4 近静止合计 {ratio * 100:.1f}% > {args.static_ratio * 100:g}%")
    if holds:
        warns.append(f"R4 单段全静止 > {args.static_hold_sec:g} 秒：{len(holds)} 段")
    if bar_fail:
        fails.append("R6 黑边超过画面高度 " + f"{args.bar_ratio * 100:g}%")
    if br_warn:
        warns.append("R11 " + bitrate["note"])
    verdict = "FAIL" if fails else ("WARN" if warns else "PASS")

    report = {
        "schema": SCHEMA,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "input": os.path.abspath(args.video),
        "video": {k: meta[k] for k in ["width", "height", "fps", "codec", "pix_fmt", "duration", "nb_frames"]},
        "decoded_frames": n,
        "analysis_size": [m["W"], m["H"]],
        "decode_warning": m["decode_warning"],
        "thresholds": {k: getattr(args, k) for k in vars(args) if k not in ("video", "out", "sheets")},
        "verdict": verdict,
        "fail_reasons": fails,
        "warn_reasons": warns,
        "black_blank": {"count": len(blanks), "intervals": blanks,
                        "rule": "连续 >= min_frames 帧：mean<black_mean 且 std<black_std；或 std<blank_std；或字幕区以上边缘能量 < gray_edge"},
        "flash": {"count": len(flashes), "intervals": flashes,
                  "rule": "1～8 帧稳定插入段，两侧相邻帧差 >= flash_jump，内部帧差 <= flash_inner_ratio×较小跳变，跳变 >= flash_context_ratio×邻近帧差中位数"},
        "near_static": {"count": len(static_runs), "total_seconds": round(static_total, 3),
                        "ratio": round(ratio, 4), "longest_seconds": round(longest, 3),
                        "holds_over_limit": len(holds), "intervals": static_runs},
        "letterbox": {"fail": bar_fail, "sides": bar_report},
        "bitrate": bitrate,
        "cuts": {"count": len(cut_list), "list": cut_list},
        "sheets": sheets,
        "limitations": [
            "灰空白补充判据依赖缩小画面的局部边缘能量，阈值按 320 宽标定；改变 --width 需重新核对。",
            "短闪切要求插入段内部近似静止、前后镜头稳定；快速运动中的闪切或叠化中的插入可能漏检。",
            "黑边检测识别平黑带；渐变暗角或非黑色边框不算黑边。",
            "主体在画（R2）、引导线进字幕区（R7）、材质与立体感不在本脚本范围内。",
        ],
    }
    outdir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(outdir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    print(f"verdict {verdict}  frames {n}  duration {duration:.3f}s")
    print(f"  黑场/空白 {len(blanks)}：" + ", ".join(f"{b['start']}-{b['end']}s({'/'.join(b['kinds'])})" for b in blanks))
    print(f"  短闪切 {len(flashes)}：" + ", ".join(f"{b['start']}-{b['end']}s" for b in flashes))
    print(f"  近静止 >= {args.static_min_sec:g}s：{len(static_runs)} 段，合计 {static_total:.1f}s（{ratio * 100:.1f}%），最长 {longest:.2f}s，> {args.static_hold_sec:g}s {len(holds)} 段")
    print("  黑边：" + ", ".join(f"{s} {bar_report[s]['seconds_over']}s" for s in sides) + ("  FAIL" if bar_fail else "  OK"))
    print(f"  码率：{bitrate['video_mbps']} Mbps  {bitrate['status']} {bitrate['note']}")
    print(f"  切点 {len(cut_list)}，接触表 {len(sheets)}")
    print("  报告：" + os.path.abspath(args.out))
    return {"PASS": 0, "WARN": 1, "FAIL": 2}[verdict]


if __name__ == "__main__":
    sys.exit(main())
