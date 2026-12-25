#!/usr/bin/env python3
"""visual_critique_gate.py — 3D 剖面科普预览静帧机器测量 + 预览确认哈希锁。

子命令：
  measure      对若干关键静帧 PNG 做机器测量（曝光 / 相邻帧差分 / 底部字幕安全区 /
               主体活跃占比），输出 JSON + PASS/WARN/FAIL 汇总表；--prev-json 对比上一轮。
  lock         把当版核心源码 + 关键静帧的 sha256 写入 review_lock.json。
  verify-lock  终渲前校验 review_lock.json；任一文件改动/缺失/新增即非零退出并列出。

依赖：Python 3 标准库 + Pillow + numpy（箱内已装）。只读输入文件，不修改项目目录。
退出码：measure 0=无 FAIL，1=存在 FAIL，2=输入/用法错误；
        lock 0=成功，2=错误；verify-lock 0=一致，1=不一致，2=错误。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob as _glob
import hashlib
import json
import os
import sys
from pathlib import Path

try:
    import numpy as np
    from PIL import Image
except Exception as exc:  # pragma: no cover
    print(f"[ERROR] 需要 Pillow 与 numpy：{exc}", file=sys.stderr)
    sys.exit(2)

TOOL = "visual_critique_gate.py"
VERSION = "1.0.0"

# ---- 默认阈值（1080p 标定；比例类指标与分辨率无关，像素阈值按亮度 0–255）----
DEFAULTS = {
    "dark_px": 10,                 # 亮度 < 10 视为死黑
    "bright_px": 250,              # 亮度 > 250 视为过曝
    "dark_warn": 0.35, "dark_fail": 0.60,
    "bright_warn": 0.10, "bright_fail": 0.25,
    "mean_low_warn": 25.0, "mean_high_warn": 230.0,
    "adj_diff_fail": 0.004,        # 相邻帧归一化 MAE < 0.004 → 画面几乎无变化
    "adj_changed_warn": 0.010,     # 变化像素占比 < 1% → WARN
    "changed_px_delta": 8,         # 单像素亮度差 > 8/255 记为变化像素
    "subtitle_band": 0.12,         # 底部 12% 为字幕安全区
    "subtitle_bright_warn": 200.0, # 安全区平均亮度 > 200 → 白字字幕对比不足风险
    "subtitle_bright_fail": 235.0,
    "subtitle_busy_warn": 60.0,    # 安全区亮度标准差 > 60 → 背景杂乱
    "subtitle_lowcontrast_warn": 3.0,  # 白字(235) 与安全区的 WCAG 对比度 < 3.0 → WARN
    "subject_min_fail": 0.12,      # 非背景像素占比 < 12% → 主体过小
    "subject_min_warn": 0.18,
    "bg_dist": 28.0,               # 与背景色欧氏距离 > 28 视为非背景
    "prev_improve_min": 0.002,     # 上一轮最弱帧前后差分 < 0.002 → 未实质修改
}

RANK = {"PASS": 0, "WARN": 1, "FAIL": 2}


def worst(*levels: str) -> str:
    return max(levels, key=lambda s: RANK[s])


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def expand_inputs(items: list[str]) -> list[Path]:
    out: list[Path] = []
    for it in items:
        p = Path(it)
        if p.is_dir():
            out.extend(sorted(q for q in p.iterdir() if q.suffix.lower() == ".png"))
        elif any(ch in it for ch in "*?["):
            out.extend(Path(x) for x in sorted(_glob.glob(it)))
        else:
            out.append(p)
    seen, uniq = set(), []
    for p in out:
        rp = str(p.resolve())
        if rp not in seen:
            seen.add(rp)
            uniq.append(p)
    return uniq


def luma(rgb: "np.ndarray") -> "np.ndarray":
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


def rel_luminance(rgb: "np.ndarray") -> "np.ndarray":
    c = rgb / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]


def load_rgb(p: Path) -> "np.ndarray":
    with Image.open(p) as im:
        return np.asarray(im.convert("RGB")).astype(np.float32)


def measure_frame(p: Path, th: dict) -> dict:
    rgb = load_rgb(p)
    h, w = rgb.shape[:2]
    y = luma(rgb)
    issues: list[dict] = []

    def add(level, code, msg):
        issues.append({"level": level, "code": code, "msg": msg})

    aspect = w / h
    if (w, h) == (1920, 1080):
        spec = "16:9 1080p"
    elif (w, h) == (1080, 1920):
        spec = "9:16 竖屏"
    elif abs(aspect - 16 / 9) < 0.02:
        spec = f"16:9 非 1080p（{w}x{h}）"
    elif abs(aspect - 9 / 16) < 0.02:
        spec = f"9:16 非标准（{w}x{h}）"
    else:
        spec = f"非单帧画幅（{w}x{h}，疑似联系表/对比拼图）"
        add("WARN", "not_single_frame", f"{spec}：比例类指标仅供参考，请改用单帧 PNG")

    # 1. 曝光
    dark = float((y < th["dark_px"]).mean())
    bright = float((y > th["bright_px"]).mean())
    mean_y = float(y.mean())
    if dark >= th["dark_fail"]:
        add("FAIL", "dead_black", f"死黑像素占比 {dark:.3f} ≥ {th['dark_fail']}")
    elif dark >= th["dark_warn"]:
        add("WARN", "dead_black", f"死黑像素占比 {dark:.3f} ≥ {th['dark_warn']}")
    if bright >= th["bright_fail"]:
        add("FAIL", "overexposed", f"过曝像素占比 {bright:.3f} ≥ {th['bright_fail']}")
    elif bright >= th["bright_warn"]:
        add("WARN", "overexposed", f"过曝像素占比 {bright:.3f} ≥ {th['bright_warn']}")
    if mean_y < th["mean_low_warn"]:
        add("WARN", "too_dark", f"平均亮度 {mean_y:.1f} < {th['mean_low_warn']}")
    elif mean_y > th["mean_high_warn"]:
        add("WARN", "too_bright", f"平均亮度 {mean_y:.1f} > {th['mean_high_warn']}")

    # 3. 底部字幕安全区
    band_h = max(1, int(round(h * th["subtitle_band"])))
    band = rgb[h - band_h:]
    band_y = y[h - band_h:]
    band_mean = float(band_y.mean())
    band_std = float(band_y.std())
    l_band = float(rel_luminance(band).mean())
    white_lin = float(rel_luminance(np.array([[[235.0, 235.0, 235.0]]], dtype=np.float32))[0, 0])
    contrast_white = (max(white_lin, l_band) + 0.05) / (min(white_lin, l_band) + 0.05)
    if band_mean >= th["subtitle_bright_fail"]:
        add("FAIL", "subtitle_zone_bright", f"底部安全区平均亮度 {band_mean:.1f} ≥ {th['subtitle_bright_fail']}")
    elif band_mean >= th["subtitle_bright_warn"]:
        add("WARN", "subtitle_zone_bright", f"底部安全区平均亮度 {band_mean:.1f} ≥ {th['subtitle_bright_warn']}，白字字幕对比不足风险")
    if contrast_white < th["subtitle_lowcontrast_warn"] and band_mean < th["subtitle_bright_warn"]:
        add("WARN", "subtitle_zone_contrast", f"白字与底部安全区对比度 {contrast_white:.2f} < {th['subtitle_lowcontrast_warn']}")
    if band_std > th["subtitle_busy_warn"]:
        add("WARN", "subtitle_zone_busy", f"底部安全区亮度标准差 {band_std:.1f} > {th['subtitle_busy_warn']}，背景杂乱")

    # 4. 主体活跃区：以四边 4% 边框像素的中位色为背景估计
    b = max(1, int(round(min(h, w) * 0.04)))
    border = np.concatenate([
        rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3),
        rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(-1))
    active = float((dist > th["bg_dist"]).mean())
    if active < th["subject_min_fail"]:
        add("FAIL", "subject_too_small", f"非背景像素占比 {active:.3f} < {th['subject_min_fail']}")
    elif active < th["subject_min_warn"]:
        add("WARN", "subject_small", f"非背景像素占比 {active:.3f} < {th['subject_min_warn']}")

    level = "PASS"
    for it in issues:
        level = worst(level, it["level"])
    return {
        "file": str(p),
        "name": p.name,
        "sha256": sha256_file(p),
        "width": w, "height": h, "spec": spec,
        "exposure": {"mean_luma": round(mean_y, 2), "dark_ratio": round(dark, 5), "bright_ratio": round(bright, 5)},
        "subtitle_zone": {"band_ratio": th["subtitle_band"], "mean_luma": round(band_mean, 2),
                          "std_luma": round(band_std, 2), "contrast_vs_white": round(contrast_white, 2)},
        "subject": {"bg_rgb": [round(float(v), 1) for v in bg], "active_ratio": round(active, 5)},
        "issues": issues,
        "level": level,
    }


def pair_diff(a: Path, b: Path, th: dict) -> dict:
    ya, yb = luma(load_rgb(a)), luma(load_rgb(b))
    if ya.shape != yb.shape:
        return {"a": a.name, "b": b.name, "error": "尺寸不一致，无法差分", "level": "WARN"}
    d = np.abs(ya - yb) / 255.0
    return {"mae": float(d.mean()), "changed_ratio": float((d > th["changed_px_delta"] / 255.0).mean())}


def severity(fr: dict) -> float:
    """越大越弱。FAIL 权重最高，其次 WARN，再按主体占比不足程度。"""
    s = 0.0
    for it in fr["issues"]:
        s += 100.0 if it["level"] == "FAIL" else 10.0 if it["level"] == "WARN" else 0.0
    s += max(0.0, 0.5 - fr["subject"]["active_ratio"])
    return s


def cmd_measure(a) -> int:
    th = dict(DEFAULTS)
    if a.thresholds:
        th.update(json.loads(Path(a.thresholds).read_text(encoding="utf-8")))
    frames = expand_inputs(a.frames)
    if not frames:
        print("[ERROR] 未找到输入 PNG", file=sys.stderr)
        return 2
    missing = [str(p) for p in frames if not p.is_file()]
    if missing:
        print("[ERROR] 文件不存在：" + ", ".join(missing), file=sys.stderr)
        return 2

    results = [measure_frame(p, th) for p in frames]

    pairs = []
    if not a.no_adjacent:
        for i in range(len(frames) - 1):
            d = pair_diff(frames[i], frames[i + 1], th)
            d.update({"a": frames[i].name, "b": frames[i + 1].name, "kind": "adjacent"})
            pairs.append(d)
    for grp in a.triplet or []:
        names = [x.strip() for x in grp.split(",")]
        if len(names) != 3:
            print(f"[ERROR] --triplet 需要 3 个文件，用逗号分隔：{grp}", file=sys.stderr)
            return 2
        ps = [Path(n) for n in names]
        for p in ps:
            if not p.is_file():
                print(f"[ERROR] 三联帧文件不存在：{p}", file=sys.stderr)
                return 2
        for i in range(2):
            d = pair_diff(ps[i], ps[i + 1], th)
            d.update({"a": ps[i].name, "b": ps[i + 1].name, "kind": "triplet"})
            pairs.append(d)
        d = pair_diff(ps[0], ps[2], th)
        d.update({"a": ps[0].name, "b": ps[2].name, "kind": "triplet_in_out"})
        pairs.append(d)

    by_name = {r["name"]: r for r in results}
    for d in pairs:
        if "error" in d:
            d["level"] = "WARN"
            continue
        d["mae"] = round(d["mae"], 6)
        d["changed_ratio"] = round(d["changed_ratio"], 5)
        if d["mae"] < th["adj_diff_fail"]:
            d["level"] = "FAIL"
            d["msg"] = f"画面几乎无变化：MAE {d['mae']:.5f} < {th['adj_diff_fail']}"
        elif d["changed_ratio"] < th["adj_changed_warn"]:
            d["level"] = "WARN"
            d["msg"] = f"变化像素占比 {d['changed_ratio']:.4f} < {th['adj_changed_warn']}"
        else:
            d["level"] = "PASS"
        if d["level"] != "PASS":
            tgt = by_name.get(d["b"])
            if tgt is not None:
                tgt["issues"].append({"level": d["level"], "code": "no_change", "msg": f"{d['a']}→{d['b']} {d['msg']}"})
                tgt["level"] = worst(tgt["level"], d["level"])

    weakest = max(results, key=severity)
    overall = "PASS"
    for r in results:
        overall = worst(overall, r["level"])
    for d in pairs:
        overall = worst(overall, d.get("level", "PASS"))

    report = {
        "tool": TOOL, "version": VERSION,
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "thresholds": th,
        "frames": results,
        "pairs": pairs,
        "weakest_frame": {"name": weakest["name"], "file": weakest["file"], "sha256": weakest["sha256"],
                          "level": weakest["level"], "severity": round(severity(weakest), 4)},
        "overall": overall,
        "counts": {lv: sum(1 for r in results if r["level"] == lv) for lv in ("PASS", "WARN", "FAIL")},
        "limitations": "像素级代理测量：不能识别 3D 标签互相重叠/标签压主体，需人工看联系表或在渲染端导出标签包围盒。",
    }

    # 上一轮对比
    if a.prev_json:
        prev = json.loads(Path(a.prev_json).read_text(encoding="utf-8"))
        pw = prev.get("weakest_frame", {})
        cmp = {"prev_weakest": pw.get("name"), "prev_overall": prev.get("overall")}
        cur = by_name.get(pw.get("name"))
        prev_path = Path(pw.get("file", ""))
        if cur is None:
            cmp["status"] = "MISSING"
            cmp["msg"] = "本轮输入中找不到上一轮最弱帧同名文件"
            overall = worst(overall, "WARN")
        elif not prev_path.is_file():
            cmp["status"] = "PREV_FILE_MISSING"
            cmp["msg"] = f"上一轮最弱帧文件已不存在：{prev_path}（建议 lock 时保留副本）"
            overall = worst(overall, "WARN")
        else:
            d = pair_diff(prev_path, Path(cur["file"]), th)
            if "error" in d:
                cmp["status"] = "SIZE_MISMATCH"
                cmp["msg"] = d["error"]
            else:
                cmp["pixel_mae_vs_prev"] = round(d["mae"], 6)
                cmp["changed_ratio_vs_prev"] = round(d["changed_ratio"], 5)
                prev_fr = next((f for f in prev.get("frames", []) if f.get("name") == pw.get("name")), None)
                if prev_fr:
                    cmp["prev_level"] = prev_fr.get("level")
                    cmp["prev_issues"] = [i["code"] for i in prev_fr.get("issues", [])]
                cmp["cur_level"] = cur["level"]
                cmp["cur_issues"] = [i["code"] for i in cur["issues"]]
                if d["mae"] < th["prev_improve_min"]:
                    cmp["status"] = "NOT_SUBSTANTIVELY_CHANGED"
                    cmp["msg"] = f"上一轮最弱帧前后差分 {d['mae']:.6f} < {th['prev_improve_min']}，视为未实质修改"
                    overall = worst(overall, "WARN")
                elif RANK[cur["level"]] < RANK.get(cmp.get("prev_level", "PASS"), 0):
                    cmp["status"] = "IMPROVED"
                elif RANK[cur["level"]] > RANK.get(cmp.get("prev_level", "PASS"), 0):
                    cmp["status"] = "REGRESSED"
                    overall = worst(overall, "WARN")
                else:
                    cmp["status"] = "CHANGED_SAME_LEVEL"
        prev_names = {f.get("name"): f.get("level") for f in prev.get("frames", [])}
        cmp["new_issues_elsewhere"] = [
            r["name"] for r in results
            if r["name"] != pw.get("name") and r["name"] in prev_names
            and RANK[r["level"]] > RANK.get(prev_names[r["name"]], 0)]
        if cmp["new_issues_elsewhere"]:
            overall = worst(overall, "WARN")
        report["prev_compare"] = cmp
    report["overall"] = overall

    # 汇总表
    print(f"{'帧':<34} {'尺寸':<10} {'均值':>6} {'死黑':>7} {'过曝':>7} {'底亮':>6} {'主体':>6}  结果  问题")
    for r in results:
        codes = ",".join(sorted({i['code'] for i in r['issues']})) or "-"
        print(f"{r['name'][:34]:<34} {str(r['width'])+'x'+str(r['height']):<10} "
              f"{r['exposure']['mean_luma']:>6.1f} {r['exposure']['dark_ratio']:>7.3f} {r['exposure']['bright_ratio']:>7.4f} "
              f"{r['subtitle_zone']['mean_luma']:>6.1f} {r['subject']['active_ratio']:>6.3f}  {r['level']:<4}  {codes}")
    if pairs:
        print("\n相邻/三联帧差分：")
        for d in pairs:
            if "error" in d:
                print(f"  [{d['kind']}] {d['a']} → {d['b']}  {d['error']}")
            else:
                print(f"  [{d['kind']}] {d['a']} → {d['b']}  MAE={d['mae']:.5f}  变化占比={d['changed_ratio']:.4f}  {d['level']}"
                      + (f"  {d.get('msg','')}" if d['level'] != 'PASS' else ""))
    print(f"\n最弱帧：{weakest['name']}（{weakest['level']}）")
    if "prev_compare" in report:
        c = report["prev_compare"]
        print(f"上一轮对比：{c.get('prev_weakest')} → {c.get('status')}  {c.get('msg','')}"
              + (f"  其他帧新增问题：{c['new_issues_elsewhere']}" if c.get("new_issues_elsewhere") else ""))
    print(f"总体：{overall}  PASS={report['counts']['PASS']} WARN={report['counts']['WARN']} FAIL={report['counts']['FAIL']}")

    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON 已写入：{a.out}")
    if a.strict_warn and overall == "WARN":
        return 1
    return 1 if overall == "FAIL" else 0


# ---------------- lock / verify-lock ----------------

def collect_lock_files(sources: list[str], frames: list[str], base: Path) -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    flat = lambda xs: [y for x in xs for y in (x if isinstance(x, list) else [x])]
    for kind, lst in (("source", flat(sources)), ("frame", flat(frames))):
        for it in lst:
            p = Path(it)
            if p.is_dir():
                files = sorted(q for q in p.rglob("*") if q.is_file())
                if kind == "frame":
                    files = [q for q in files if q.suffix.lower() == ".png"]
            elif any(ch in it for ch in "*?["):
                files = [Path(x) for x in sorted(_glob.glob(it, recursive=True)) if Path(x).is_file()]
            else:
                files = [p]
            for f in files:
                items.append((kind, f))
    return items


def rel_to(p: Path, base: Path) -> str:
    try:
        return os.path.relpath(p.resolve(), base.resolve())
    except ValueError:
        return str(p.resolve())


def cmd_lock(a) -> int:
    out = Path(a.out)
    base = Path(a.base) if a.base else out.parent
    items = collect_lock_files(a.source or [], a.frame or [], base)
    if not items:
        print("[ERROR] 至少指定 --source 或 --frame", file=sys.stderr)
        return 2
    entries, seen = [], set()
    for kind, f in items:
        if not f.is_file():
            print(f"[ERROR] 文件不存在：{f}", file=sys.stderr)
            return 2
        key = str(f.resolve())
        if key in seen:
            continue
        seen.add(key)
        entries.append({"kind": kind, "path": rel_to(f, base), "sha256": sha256_file(f), "bytes": f.stat().st_size})
    manifest = hashlib.sha256("\n".join(f"{e['kind']}|{e['path']}|{e['sha256']}" for e in entries).encode()).hexdigest()
    lock = {
        "schema": "review_lock/v1",
        "tool": TOOL, "version": VERSION,
        "project": a.project or "",
        "locked_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "base_dir": str(base.resolve()),
        "approval": {
            "status": a.status,
            "approved_by": a.approved_by or "",
            "note": a.note or "",
        },
        "files": entries,
        "manifest_sha256": manifest,
        "rule": "终渲前必须 verify-lock；任一文件 changed/missing 或锁定目录新增同类文件即旧确认失效，须重新预览确认并重新 lock。",
        "track_dirs": sorted({str(Path(e["path"]).parent) for e in entries}),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(lock, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已锁定 {len(entries)} 个文件 → {out}")
    for e in entries:
        print(f"  [{e['kind']}] {e['path']}  {e['sha256'][:16]}…")
    print(f"manifest_sha256={manifest}")
    return 0


def cmd_verify(a) -> int:
    lp = Path(a.lock)
    if not lp.is_file():
        print(f"[ERROR] 锁文件不存在：{lp}", file=sys.stderr)
        return 2
    lock = json.loads(lp.read_text(encoding="utf-8"))
    base = Path(a.base) if a.base else Path(lock.get("base_dir") or lp.parent)
    changed, missing, ok = [], [], []
    for e in lock.get("files", []):
        f = Path(e["path"])
        if not f.is_absolute():
            f = base / f
        if not f.is_file():
            missing.append(e["path"])
        elif sha256_file(f) != e["sha256"]:
            changed.append(e["path"])
        else:
            ok.append(e["path"])
    added = []
    if not a.no_added:
        locked = {e["path"] for e in lock.get("files", [])}
        kinds_by_dir: dict[str, set] = {}
        for e in lock.get("files", []):
            kinds_by_dir.setdefault(str(Path(e["path"]).parent), set()).add(e["kind"])
        for d, kinds in kinds_by_dir.items():
            dd = Path(d) if Path(d).is_absolute() else base / d
            if not dd.is_dir():
                continue
            for q in sorted(dd.iterdir()):
                if not q.is_file():
                    continue
                r = rel_to(q, base)
                if r in locked:
                    continue
                if ("source" in kinds and q.suffix.lower() in (".js", ".mjs", ".ts", ".html", ".css", ".py")) or \
                   ("frame" in kinds and q.suffix.lower() == ".png"):
                    added.append(r)
    manifest = hashlib.sha256("\n".join(f"{e['kind']}|{e['path']}|{e['sha256']}" for e in lock.get("files", [])).encode()).hexdigest()
    tampered = manifest != lock.get("manifest_sha256")
    status = lock.get("approval", {}).get("status", "")
    print(f"锁文件：{lp}  approval.status={status or '(空)'}  base={base}")
    print(f"一致 {len(ok)} / 改动 {len(changed)} / 缺失 {len(missing)} / 新增 {len(added)}" + ("  [锁文件清单本身被改动]" if tampered else ""))
    for x in changed:
        print(f"  CHANGED  {x}")
    for x in missing:
        print(f"  MISSING  {x}")
    for x in added:
        print(f"  ADDED    {x}")
    bad = bool(changed or missing or added or tampered)
    if a.require_approved and status != "approved":
        print(f"  NOT_APPROVED  approval.status={status!r}，要求 approved")
        bad = True
    if added and not a.fail_on_added:
        print("  注：新增文件默认仅提示；加 --fail-on-added 时视为失效")
        bad = bool(changed or missing or tampered)
        if a.require_approved and status != "approved":
            bad = True
    print("verify-lock：" + ("FAIL（旧预览确认失效，须重新确认）" if bad else "PASS（与预览确认版本一致）"))
    if a.report:
        Path(a.report).write_text(json.dumps({"lock": str(lp), "ok": ok, "changed": changed, "missing": missing,
                                              "added": added, "manifest_tampered": tampered, "pass": not bad},
                                             ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="预览静帧机器测量 + 预览确认 sha256 哈希锁")
    sub = ap.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("measure", help="机器测量关键静帧")
    m.add_argument("frames", nargs="+", help="PNG 文件 / 目录 / 通配符（按给定顺序做相邻帧差分）")
    m.add_argument("--triplet", action="append", help="动效三联帧 in,mid,out（可重复）")
    m.add_argument("--no-adjacent", action="store_true", help="不做按输入顺序的相邻帧差分")
    m.add_argument("--prev-json", help="上一轮 measure JSON，用于最弱帧前后对比")
    m.add_argument("--thresholds", help="覆盖默认阈值的 JSON")
    m.add_argument("--strict-warn", action="store_true", help="WARN 也返回 1")
    m.add_argument("--out", help="输出 JSON 路径")

    l = sub.add_parser("lock", help="生成 review_lock.json")
    l.add_argument("--source", action="append", nargs="+", help="源码文件/目录/通配（目录递归收录全部文件），可重复")
    l.add_argument("--frame", action="append", nargs="+", help="关键静帧 PNG 文件/目录/通配，可重复")
    l.add_argument("--out", required=True, help="review_lock.json 输出路径")
    l.add_argument("--base", help="相对路径基准目录（默认锁文件所在目录）")
    l.add_argument("--project", help="项目名")
    l.add_argument("--status", default="pending", choices=["pending", "approved", "rejected"])
    l.add_argument("--approved-by")
    l.add_argument("--note")

    v = sub.add_parser("verify-lock", help="校验 review_lock.json")
    v.add_argument("lock")
    v.add_argument("--base", help="覆盖锁文件记录的基准目录")
    v.add_argument("--no-added", action="store_true", help="不列出锁定目录中的新增文件")
    v.add_argument("--fail-on-added", action="store_true", help="锁定目录出现新增同类文件时也判失败")
    v.add_argument("--require-approved", action="store_true", help="approval.status 必须为 approved")
    v.add_argument("--report", help="输出校验 JSON")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "measure":
            return cmd_measure(a)
        if a.cmd == "lock":
            return cmd_lock(a)
        return cmd_verify(a)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
