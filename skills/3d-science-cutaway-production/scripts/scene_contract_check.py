#!/usr/bin/env python3
"""mechanism_spec.json 与场景扫检报告的机器校验。

只读输入，不改场景。两个子命令：

  spec   校验建模前的 mechanism_spec.json（零件 ID、事实编号、间隙预算、禁错项、几何来源）
  sweep  校验页面导出的 scene_sweep.json（非有限数值、单调量、声明间隙、锚点投影、锚点 ID 对齐）

退出码：0 无 ERROR；1 有 ERROR（--strict 时 WARN 也返回 1）；2 输入错误。
仅依赖 Python 3 标准库。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

GEOMETRY_SOURCES = {
    "procedural_threejs",
    "reference_overlay",
    "sculta_glb",
    "blender_glb",
    "blender_render",
    "external_asset",
}
ROUTES = {"A", "B", "C"}
STATUSES = {"verified", "inferred", "conceptual"}
SOURCE_ROUTE = {
    "procedural_threejs": "B",
    "reference_overlay": "A",
    "sculta_glb": "B",
    "blender_glb": "B",
    "external_asset": "B",
    "blender_render": "C",
}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def dump(self, path: str | None) -> None:
        payload = {
            "errors": self.errors,
            "warnings": self.warnings,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
        }
        if path:
            out = Path(path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_json(path: str):
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(path)
    return json.loads(p.read_text(encoding="utf-8"))


def is_finite_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def walk_numbers(obj, prefix: str, bad: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            walk_numbers(v, f"{prefix}.{k}" if prefix else str(k), bad)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            walk_numbers(v, f"{prefix}[{i}]", bad)
    elif obj is None:
        bad.append(prefix + "=null")
    elif isinstance(obj, float) and not math.isfinite(obj):
        bad.append(prefix)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return


def check_spec(spec: dict, ledger_ids: set[str] | None, rep: Report) -> None:
    if not isinstance(spec, dict):
        rep.err("mechanism_spec 顶层必须是对象")
        return
    if spec.get("schema") not in (None, "mechanism_spec/v1"):
        rep.warn(f"schema 不是 mechanism_spec/v1：{spec.get('schema')}")

    route = spec.get("route")
    if route not in ROUTES:
        rep.err(f"route 必须是 A/B/C，实际为 {route!r}")

    source = spec.get("geometry_source")
    if source not in GEOMETRY_SOURCES:
        rep.err(f"geometry_source 非法：{source!r}；允许 {sorted(GEOMETRY_SOURCES)}")
    elif route in ROUTES and SOURCE_ROUTE[source] != route:
        rep.err(f"geometry_source={source} 属于路线 {SOURCE_ROUTE[source]}，与 route={route} 不一致")

    reason = spec.get("geometry_source_reason")
    if not isinstance(reason, str) or not reason.strip():
        rep.warn("缺少 geometry_source_reason（应写选题相关的选择理由）")

    parts = spec.get("parts")
    if not isinstance(parts, list) or not parts:
        rep.err("parts 必须是非空数组")
        parts = []

    seen: set[str] = set()
    anchor_ids: list[str] = []
    for i, part in enumerate(parts):
        if not isinstance(part, dict):
            rep.err(f"parts[{i}] 必须是对象")
            continue
        pid = part.get("id")
        if not isinstance(pid, str) or not pid.strip():
            rep.err(f"parts[{i}] 缺少 id")
            continue
        if pid in seen:
            rep.err(f"零件 id 重复：{pid}")
        seen.add(pid)
        status = part.get("status")
        if status not in STATUSES:
            rep.err(f"零件 {pid} 的 status 必须是 verified/inferred/conceptual，实际为 {status!r}")
        claims = part.get("claim_ids")
        if not isinstance(claims, list) or not claims:
            rep.err(f"零件 {pid} 缺少 claim_ids（必须对应上游事实清单编号）")
            claims = []
        if ledger_ids is not None:
            for cid in claims:
                if cid not in ledger_ids:
                    rep.err(f"零件 {pid} 引用了清单中不存在的事实编号 {cid}")
        if part.get("anchor_required") is True:
            anchor_ids.append(pid)
        elif "anchor_required" in part and not isinstance(part.get("anchor_required"), bool):
            rep.err(f"零件 {pid} 的 anchor_required 必须是布尔值")

    declared = spec.get("anchors")
    if declared is not None:
        if not isinstance(declared, list):
            rep.err("anchors 必须是零件 id 数组")
        else:
            for aid in declared:
                if aid not in seen:
                    rep.err(f"anchors 引用了不存在的零件 id：{aid}")

    clearances = spec.get("clearances")
    if clearances is None:
        rep.warn("未写 clearances 间隙预算；有相对运动的零件应在建模前写明最小间隙")
        clearances = []
    if not isinstance(clearances, list):
        rep.err("clearances 必须是数组")
        clearances = []
    cids: set[str] = set()
    for i, item in enumerate(clearances):
        if not isinstance(item, dict):
            rep.err(f"clearances[{i}] 必须是对象")
            continue
        cid = item.get("id")
        if not isinstance(cid, str) or not cid.strip():
            rep.err(f"clearances[{i}] 缺少 id")
            continue
        if cid in cids:
            rep.err(f"间隙 id 重复：{cid}")
        cids.add(cid)
        gap = item.get("min_gap")
        if not is_finite_number(gap) or gap < 0:
            rep.err(f"间隙 {cid} 的 min_gap 必须是 >= 0 的有限数值")
        for key in ("a", "b"):
            ref = item.get(key)
            if ref is not None and ref not in seen:
                rep.err(f"间隙 {cid} 的 {key}={ref!r} 不是已声明零件")

    bans = spec.get("qa_do_not_do")
    if not isinstance(bans, list) or not any(isinstance(x, str) and x.strip() for x in bans):
        rep.err("qa_do_not_do 必须至少包含一条本题材的禁错项")

    invariants = spec.get("spatial_invariants")
    if not isinstance(invariants, list) or not invariants:
        rep.warn("未写 spatial_invariants（输入/输出、冷/热、高低压的空间侧别）")

    kin = spec.get("kinematics")
    if kin is not None and not isinstance(kin, dict):
        rep.err("kinematics 必须是对象")

    if len(anchor_ids) > 0 and spec.get("max_simultaneous_labels", 2) > 2:
        rep.err("max_simultaneous_labels 不得超过 2")


def ledger_id_set(path: str | None) -> set[str] | None:
    if not path:
        return None
    data = load_json(path)
    ids: set[str] = set()
    if isinstance(data, dict):
        claims = data.get("claims") or data.get("items") or []
    elif isinstance(data, list):
        claims = data
    else:
        claims = []
    for item in claims:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            ids.add(item["id"])
    if not ids:
        raise ValueError(f"事实清单 JSON 中没有 claims[].id：{path}")
    return ids


def safe_box(width: float, height: float, margin_ratio: float, subtitle_ratio: float) -> dict:
    mx = width * margin_ratio
    my = height * margin_ratio
    return {
        "left": mx,
        "top": my,
        "right": width - mx,
        "bottom": height * (1.0 - subtitle_ratio),
    }


def check_sweep(sweep: dict, spec: dict | None, rep: Report, min_samples: int) -> None:
    if not isinstance(sweep, dict):
        rep.err("scene_sweep 顶层必须是对象")
        return
    width = sweep.get("width")
    height = sweep.get("height")
    if not is_finite_number(width) or not is_finite_number(height) or width <= 0 or height <= 0:
        rep.err("width/height 必须是正数")
        return
    samples = sweep.get("samples")
    if not isinstance(samples, list) or not samples:
        rep.err("samples 必须是非空数组")
        return
    if len(samples) < min_samples:
        rep.warn(f"扫检样本 {len(samples)} < {min_samples}，短片建议覆盖全时长且不少于 {min_samples} 点")

    required = list(sweep.get("required_anchors") or [])
    spec_anchor_ids: list[str] = []
    clearance_min: dict[str, float] = {}
    if spec:
        for part in spec.get("parts") or []:
            if isinstance(part, dict) and part.get("anchor_required") is True and isinstance(part.get("id"), str):
                spec_anchor_ids.append(part["id"])
        for item in spec.get("clearances") or []:
            if isinstance(item, dict) and isinstance(item.get("id"), str) and is_finite_number(item.get("min_gap")):
                clearance_min[item["id"]] = float(item["min_gap"])
    for aid in spec_anchor_ids:
        if aid not in required:
            required.append(aid)
    for cid, gap in (sweep.get("clearance_min") or {}).items():
        if is_finite_number(gap):
            clearance_min[str(cid)] = float(gap)

    margin_ratio = sweep.get("margin_ratio", 0.03)
    subtitle_ratio = sweep.get("subtitle_safe_ratio", 0.12)
    if not is_finite_number(margin_ratio):
        margin_ratio = 0.03
    if not is_finite_number(subtitle_ratio):
        subtitle_ratio = 0.12
    box = safe_box(float(width), float(height), float(margin_ratio), float(subtitle_ratio))

    monotonic = list(sweep.get("monotonic") or [])
    last_mono: dict[str, float] = {}
    prev_t = None
    visible_counts: list[int] = []

    for i, sample in enumerate(samples):
        if not isinstance(sample, dict):
            rep.err(f"samples[{i}] 必须是对象")
            continue
        t = sample.get("t")
        if not is_finite_number(t):
            rep.err(f"samples[{i}].t 不是有限数值")
        elif prev_t is not None and t < prev_t:
            rep.err(f"samples[{i}].t={t} 早于前一样本 {prev_t}，扫检时间必须非递减")
        if is_finite_number(t):
            prev_t = t
        t_label = f"t={t}" if is_finite_number(t) else f"samples[{i}]"

        bad: list[str] = []
        walk_numbers(sample.get("telemetry"), "telemetry", bad)
        walk_numbers(sample.get("clearances"), "clearances", bad)
        walk_numbers(sample.get("anchors"), "anchors", bad)
        for name in bad:
            rep.err(f"{t_label} 非有限数值：{name}")

        telemetry = sample.get("telemetry") if isinstance(sample.get("telemetry"), dict) else {}
        for key in monotonic:
            value = telemetry.get(key)
            if value is None:
                rep.err(f"{t_label} 缺少单调量 {key}")
                continue
            if not is_finite_number(value):
                continue
            if key in last_mono and value + 1e-9 < last_mono[key]:
                rep.err(f"{t_label} 单调量 {key} 从 {last_mono[key]} 回退到 {value}")
            last_mono[key] = float(value)

        measured = sample.get("clearances") if isinstance(sample.get("clearances"), dict) else {}
        for cid, minimum in clearance_min.items():
            if cid not in measured:
                rep.err(f"{t_label} 未报告间隙 {cid}")
                continue
            gap = measured[cid]
            if is_finite_number(gap) and gap + 1e-9 < minimum:
                rep.err(f"{t_label} 间隙 {cid}={gap} 小于预算 {minimum}")

        anchors = sample.get("anchors") if isinstance(sample.get("anchors"), dict) else {}
        visible_now = 0
        for aid, info in anchors.items():
            if not isinstance(info, dict):
                rep.err(f"{t_label} 锚点 {aid} 报告必须是对象")
                continue
            if info.get("visible") is False:
                continue
            visible_now += 1
            if info.get("inFront") is False:
                rep.err(f"{t_label} 可见锚点 {aid} 在相机后方（inFront=false）")
            x, y = info.get("x"), info.get("y")
            if not is_finite_number(x) or not is_finite_number(y):
                rep.err(f"{t_label} 可见锚点 {aid} 缺少有限屏幕坐标")
                continue
            if not (box["left"] <= x <= box["right"] and box["top"] <= y <= box["bottom"]):
                rep.err(
                    f"{t_label} 可见锚点 {aid} 落在安全区外 "
                    f"(x={x:.1f}, y={y:.1f}; 安全区 x∈[{box['left']:.1f},{box['right']:.1f}], "
                    f"y∈[{box['top']:.1f},{box['bottom']:.1f}])"
                )
        visible_counts.append(visible_now)
        if visible_now > 2:
            rep.err(f"{t_label} 同屏可见标签 {visible_now} 个，超过 2")

        for aid in required:
            info = anchors.get(aid)
            # required anchors must appear in the report; they may be hidden outside their cue window
            if info is None:
                rep.err(f"{t_label} 缺少必需锚点报告 {aid}")

    if spec_anchor_ids:
        reported = set()
        for sample in samples:
            if isinstance(sample, dict) and isinstance(sample.get("anchors"), dict):
                reported.update(sample["anchors"].keys())
        for aid in spec_anchor_ids:
            if aid not in reported:
                rep.err(f"mechanism_spec 要求锚点 {aid}，扫检报告中从未出现")


def finish(rep: Report, args) -> int:
    rep.dump(args.report)
    for msg in rep.errors:
        print(f"ERROR {msg}")
    for msg in rep.warnings:
        print(f"WARN {msg}")
    print(f"ERROR={len(rep.errors)} WARN={len(rep.warnings)}")
    if rep.errors or (args.strict and rep.warnings):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验 mechanism_spec.json 与场景扫检报告")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_spec = sub.add_parser("spec", help="校验 mechanism_spec.json")
    p_spec.add_argument("spec")
    p_spec.add_argument("--ledger", help="上游事实清单 JSON（含 claims[].id），用于核对 claim_ids")
    p_spec.add_argument("--report")
    p_spec.add_argument("--strict", action="store_true")

    p_sweep = sub.add_parser("sweep", help="校验 scene_sweep.json")
    p_sweep.add_argument("sweep")
    p_sweep.add_argument("--spec", help="可选 mechanism_spec.json，用于对齐锚点与间隙预算")
    p_sweep.add_argument("--min-samples", type=int, default=200)
    p_sweep.add_argument("--report")
    p_sweep.add_argument("--strict", action="store_true")

    args = parser.parse_args(argv)
    rep = Report()
    try:
        if args.cmd == "spec":
            spec = load_json(args.spec)
            ids = ledger_id_set(args.ledger)
            check_spec(spec, ids, rep)
        else:
            sweep = load_json(args.sweep)
            spec = load_json(args.spec) if args.spec else None
            check_sweep(sweep, spec, rep, args.min_samples)
    except FileNotFoundError as exc:
        print(f"ERROR 找不到文件：{exc}", file=sys.stderr)
        return 2
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR 输入无法解析：{exc}", file=sys.stderr)
        return 2
    return finish(rep, args)


if __name__ == "__main__":
    sys.exit(main())
