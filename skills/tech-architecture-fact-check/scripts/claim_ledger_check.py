#!/usr/bin/env python3
"""claim_ledger_check.py — 三态事实清单完整性校验 + 来源快照 sha256 辅助计算。

支持输入：
  - Markdown 表格（识别表头含「状态」/status 的表；列名支持中英文别名）
  - JSON：{"claims":[...]} 或直接列表；字段支持 id/statement/status/source/sha256/recheckBy/coverage 等别名

检查项：
  ERROR  状态缺失或不属于 verified / inferred / conceptual（含「缺失」等其他写法）
         verified 条目无任何出处；--strict-sha 时 verified 缺 sha256；--check-files 时 sha256 与本地快照不符
         编号重复
  WARN   verified 缺来源快照 sha256（或格式非法）；recheckBy 缺失/格式非法/已过期（< 今天）/
         N 天内到期（--soon-days，默认 30）；conceptual 未写披露方案；coverage 缺失（--require-coverage 时）
  INFO   sha256 格式合法但未提供本地快照文件，无法比对

辅助：
  --hash FILE [FILE ...]         计算本地来源文本快照 sha256 并打印（可直接填入清单）
  --sources-dir DIR              按条目的 snapshot 字段（相对 DIR）或 <id>.* 自动比对/提示 sha256
  --emit-json OUT                把解析后的清单导出为标准 JSON

退出码：0=无 ERROR（WARN 允许）；1=存在 ERROR，或 --strict 时存在 WARN；2=输入错误。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path

TOOL = "claim_ledger_check.py"
VERSION = "1.0.0"
VALID = ("verified", "inferred", "conceptual")
SHA_RE = re.compile(r"\b[0-9a-fA-F]{64}\b")
TICK = chr(96)

ALIASES = {
    "id": ["id", "编号", "claim_id", "no"],
    "statement": ["statement", "主张", "主张内容", "主张内容与精确数字", "示意内容", "claim", "内容"],
    "status": ["status", "状态", "三态"],
    "source": ["source", "出处", "一手出处", "一手出处与定位", "一手出处与定位（url）", "来源", "url"],
    "sha256": ["sha256", "snapshot_sha256", "来源快照sha256", "来源快照 sha256", "快照sha256", "source_sha256"],
    "snapshot": ["snapshot", "snapshot_file", "快照文件", "来源快照文件", "快照路径"],
    "recheckBy": ["recheckby", "recheck_by", "复查日期", "复查期限", "recheck"],
    "coverage": ["coverage", "覆盖", "覆盖映射", "用于镜头", "used_in_stage", "used_in"],
    "disclosure": ["disclosure", "披露", "披露要求", "3d/旁白披露要求", "角标/旁白披露方案与视觉隔离", "visual_treatment"],
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canon_header(h: str) -> str | None:
    key = re.sub(r"[\s" + TICK + r"*]", "", h).lower()
    for canon, names in ALIASES.items():
        for n in names:
            if key == re.sub(r"\s", "", n).lower():
                return canon
    if "状态" in key or key == "status":
        return "status"
    if "sha256" in key:
        return "sha256"
    if "recheck" in key or "复查" in key:
        return "recheckBy"
    if "coverage" in key or "覆盖" in key:
        return "coverage"
    if "出处" in key or "来源" in key or key == "source":
        return "source"
    if "披露" in key:
        return "disclosure"
    if "编号" in key:
        return "id"
    if "主张" in key or "示意内容" in key:
        return "statement"
    return None


def split_md_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    parts = re.split(r"(?<!\\)\|", s)
    return [p.replace("\\|", "|").strip() for p in parts]


def parse_markdown(text: str) -> tuple[list[dict], list[str]]:
    lines = text.splitlines()
    claims, tables = [], []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            header = split_md_row(line)
            canon = [canon_header(h) for h in header]
            j = i + 2
            rows = []
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append(split_md_row(lines[j]))
                j += 1
            first = re.sub(r"\s", "", header[0]) if header else ""
            if "status" in canon and "id" in canon and first not in ("状态", "归类", "status"):
                tables.append(" | ".join(header))
                for r in rows:
                    rec = {}
                    for c, v in zip(canon, r):
                        if c and c not in rec:
                            rec[c] = v
                    claims.append(rec)
            i = j
            continue
        i += 1
    return claims, tables


def parse_json(data) -> list[dict]:
    items = data.get("claims") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("JSON 需要是列表或含 claims 列表的对象")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        rec = {}
        lower = {str(k).lower(): v for k, v in it.items()}
        for canon, names in ALIASES.items():
            for n in names + [canon.lower()]:
                if n.lower() in lower and canon not in rec:
                    rec[canon] = lower[n.lower()]
        out.append(rec)
    return out


def status_token(s) -> str:
    s = str(s or "").strip().strip(TICK)
    m = re.match(r"^[" + TICK + r"\s]*([A-Za-z]+)", s)
    return m.group(1).lower() if m else s


def parse_date(s):
    s = str(s or "").strip().strip(TICK)
    if not s or s in ("—", "-", "TBD", "tbd"):
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return "invalid"


def find_snapshot(rec, sources_dir: Path | None) -> Path | None:
    if sources_dir is None:
        return None
    snap = rec.get("snapshot")
    if snap:
        p = Path(str(snap))
        p = p if p.is_absolute() else sources_dir / p
        return p if p.is_file() else None
    cid = str(rec.get("id", "")).strip()
    if cid:
        hits = sorted(sources_dir.glob(cid + ".*")) + sorted(sources_dir.glob(cid.lower() + ".*"))
        if hits:
            return hits[0]
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="三态事实清单校验（状态 / 来源快照 sha256 / recheckBy / coverage）")
    ap.add_argument("ledger", nargs="?", help="事实清单 Markdown 或 JSON")
    ap.add_argument("--hash", nargs="+", metavar="FILE", help="计算本地来源文本快照 sha256")
    ap.add_argument("--sources-dir", help="来源快照目录，用于比对 sha256")
    ap.add_argument("--today", help="覆盖当前日期 YYYY-MM-DD（测试用）")
    ap.add_argument("--soon-days", type=int, default=30, help="recheckBy 在 N 天内到期则 WARN")
    ap.add_argument("--strict-sha", action="store_true", help="verified 缺 sha256 视为 ERROR")
    ap.add_argument("--check-files", action="store_true", help="sha256 与本地快照不符视为 ERROR")
    ap.add_argument("--require-coverage", action="store_true", help="coverage 缺失给出 WARN")
    ap.add_argument("--strict", action="store_true", help="存在 WARN 也返回 1")
    ap.add_argument("--emit-json", help="导出解析后的标准 JSON")
    ap.add_argument("--report", help="输出校验报告 JSON")
    a = ap.parse_args(argv)

    if a.hash:
        rc = 0
        for f in a.hash:
            p = Path(f)
            if not p.is_file():
                print("[ERROR] 文件不存在：" + f, file=sys.stderr)
                rc = 2
                continue
            print(sha256_file(p) + "  " + f)
        if not a.ledger:
            return rc
    if not a.ledger:
        ap.print_usage()
        return 2
    lp = Path(a.ledger)
    if not lp.is_file():
        print("[ERROR] 清单不存在：" + str(lp), file=sys.stderr)
        return 2
    try:
        if lp.suffix.lower() == ".json":
            claims = parse_json(json.loads(lp.read_text(encoding="utf-8")))
            tables = ["(json)"]
        else:
            claims, tables = parse_markdown(lp.read_text(encoding="utf-8"))
    except (ValueError, json.JSONDecodeError) as exc:
        print("[ERROR] 解析失败：" + str(exc), file=sys.stderr)
        return 2
    if not claims:
        print("[ERROR] 未找到含「编号 + 状态」列的事实清单表格", file=sys.stderr)
        return 2

    today = _dt.date.fromisoformat(a.today) if a.today else _dt.date.today()
    sdir = Path(a.sources_dir) if a.sources_dir else None
    findings = []

    def add(level, cid, code, msg):
        findings.append({"level": level, "id": cid, "code": code, "msg": msg})

    seen = {}
    stats = {k: 0 for k in VALID}
    stats["invalid"] = 0
    norm_claims = []
    for rec in claims:
        cid = str(rec.get("id", "")).strip() or "(无编号)"
        if cid in seen:
            add("ERROR", cid, "duplicate_id", "编号重复")
        seen[cid] = True
        st_raw = rec.get("status", "")
        st = status_token(st_raw)
        if st not in VALID:
            stats["invalid"] += 1
            add("ERROR", cid, "invalid_status", "状态非法：" + repr(str(st_raw).strip()) + "（须为 verified/inferred/conceptual）")
        else:
            stats[st] += 1
        src = str(rec.get("source", "") or "").strip()
        sha_field = str(rec.get("sha256", "") or "")
        m = SHA_RE.search(sha_field) or SHA_RE.search(src)
        sha = m.group(0).lower() if m else ""
        if st == "verified" and (not src or src in ("—", "-")) and not sha:
            add("ERROR", cid, "verified_no_source", "verified 条目没有任何一手出处")
        if st == "verified" and not sha:
            add("ERROR" if a.strict_sha else "WARN", cid, "missing_sha256", "verified 条目缺来源快照 sha256")
        elif sha_field.strip().strip(TICK) not in ("", "—", "-", "–") and not SHA_RE.search(sha_field):
            add("WARN", cid, "bad_sha256", "sha256 格式非法：" + repr(sha_field))
        snap = find_snapshot(rec, sdir)
        if sha and snap is not None:
            actual = sha256_file(snap)
            if actual != sha:
                add("ERROR" if a.check_files else "WARN", cid, "sha256_mismatch",
                    "快照 " + snap.name + " 实际 sha256 " + actual[:16] + "… 与清单 " + sha[:16] + "… 不符")
        elif sha and sdir is not None:
            add("INFO", cid, "snapshot_not_found", "未找到对应本地快照文件，无法比对 sha256")
        elif st == "verified" and snap is not None and not sha:
            add("INFO", cid, "sha256_suggested", "可用快照 " + snap.name + " 的 sha256=" + sha256_file(snap) + " 填入")

        rb = rec.get("recheckBy")
        d = parse_date(rb)
        if d is None:
            if st in ("verified", "inferred"):
                add("WARN", cid, "missing_recheckBy", "缺 recheckBy 复查日期")
        elif d == "invalid":
            add("WARN", cid, "bad_recheckBy", "recheckBy 格式非法：" + repr(rb))
        elif d < today:
            add("WARN", cid, "recheck_expired", "recheckBy " + d.isoformat() + " 已过期（今天 " + today.isoformat() + "），须复查来源")
        elif (d - today).days <= a.soon_days:
            add("WARN", cid, "recheck_soon", "recheckBy " + d.isoformat() + " 将在 " + str((d - today).days) + " 天内到期")

        if st == "conceptual":
            disc = str(rec.get("disclosure", "") or "").strip()
            if not disc or disc in ("—", "-"):
                add("WARN", cid, "conceptual_no_disclosure", "conceptual 条目未写披露方案")
        cov = rec.get("coverage")
        if a.require_coverage and (cov is None or cov == "" or cov == []):
            add("WARN", cid, "missing_coverage", "缺 coverage 覆盖映射")
        norm_claims.append({"id": cid, "statement": rec.get("statement", ""), "status": st, "status_raw": str(st_raw).strip(),
                            "source": src, "sha256": sha, "recheckBy": str(rb or "").strip(),
                            "coverage": cov if cov is not None else "", "disclosure": rec.get("disclosure", "")})

    counts = {lv: sum(1 for f in findings if f["level"] == lv) for lv in ("ERROR", "WARN", "INFO")}
    print("清单：" + str(lp) + "  识别表：" + str(len(tables)) + "  条目：" + str(len(claims)) + "  今天：" + today.isoformat())
    print("状态统计：verified=" + str(stats["verified"]) + " inferred=" + str(stats["inferred"]) +
          " conceptual=" + str(stats["conceptual"]) + " 非法/其他=" + str(stats["invalid"]))
    shown = {}
    for f in findings:
        k = f["code"]
        shown[k] = shown.get(k, 0) + 1
        if shown[k] <= 8:
            print("  [" + f["level"] + "] " + f["id"] + ": " + f["code"] + " — " + f["msg"])
        elif shown[k] == 9:
            print("  ... 其余 " + f["code"] + " 见 --report")
    by_code = {}
    for f in findings:
        by_code[f["code"]] = by_code.get(f["code"], 0) + 1
    print("按类型：" + json.dumps(by_code, ensure_ascii=False))
    verdict = "FAIL" if counts["ERROR"] else ("WARN" if counts["WARN"] else "PASS")
    print("结论：" + verdict + "  ERROR=" + str(counts["ERROR"]) + " WARN=" + str(counts["WARN"]) + " INFO=" + str(counts["INFO"]))

    if a.emit_json:
        Path(a.emit_json).write_text(json.dumps({"schema": "claim_ledger/v1", "source_file": str(lp), "claims": norm_claims},
                                                ensure_ascii=False, indent=2), encoding="utf-8")
    if a.report:
        Path(a.report).write_text(json.dumps({"ledger": str(lp), "today": today.isoformat(), "stats": stats,
                                              "counts": counts, "by_code": by_code, "verdict": verdict, "findings": findings},
                                             ensure_ascii=False, indent=2), encoding="utf-8")
    if counts["ERROR"] or (a.strict and counts["WARN"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
