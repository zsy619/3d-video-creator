#!/usr/bin/env python3
"""asr_cue_resolver.py — 声明式短语锚点 cue → 同时间基 ASR 绝对秒。

输入：
  cues.json  {"cues":[{"id","phrase","action","target","offset_s"?,"aliases"?,"occurrence"?,"sentence"?,"anchor"?}]}
             也接受直接的 cue 列表。
  ASR JSON   兼容：
             - {"sentences":[{"i","text","start","end","words":[{"w","start","end"}]}]}   （项目句级+词级）
             - {"segments":[{"start","end","text","words":[{"w"/"word","start","end"}]}]}  （Whisper / faster-whisper）
             - {"sentences":[{"text","start","end"}]} 或 [{"text","start","end"}]          （仅句级）
             - FunASR 风格 {"sentences":[{"text","start","end","timestamp":[[ms,ms],...]}]}
             - 顶层词列表 {"words":[...]}

规则：
  - 只用真实 ASR 时间戳：词级命中取短语首字所在词的 start；仅句级时只接受「短语位于句首」的命中，
    短语在句中而无词级时间戳 → 记为 unresolved_no_word_timing，绝不按字符权重估算。
  - --speed：ASR 时间戳若来自变速前音频，输出 t = t_asr / speed（默认 1.0 表示 ASR 已是成片同时间基）。
  - 多命中：未指定 occurrence/sentence 时默认取第一处并 WARN；--strict-multi 时视为失败。
  - 退出码：0=全部解析成功且无告警；1=存在未命中/多义/顺序异常（或 --strict-multi 下多命中）；2=输入错误。
    --allow-warnings 时仅告警仍返回 0。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
import unicodedata
from pathlib import Path

TOOL = "asr_cue_resolver.py"
VERSION = "1.0.0"

_PUNCT_RE = re.compile(r"[\s\W_]+", re.UNICODE)


def norm_char_keep(ch: str) -> str:
    ch = unicodedata.normalize("NFKC", ch).lower()
    if _PUNCT_RE.fullmatch(ch):
        return ""
    return ch


def normalize(text: str) -> str:
    return "".join(norm_char_keep(c) for c in str(text))


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _word_text(w: dict) -> str:
    for k in ("w", "word", "text", "token"):
        if k in w and w[k] is not None:
            return str(w[k])
    return ""


def load_asr(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    units = []  # 每个 unit：sentence/segment，含 start/end/text/words
    top_words = None
    if isinstance(data, list):
        units = data
    elif isinstance(data, dict):
        if isinstance(data.get("sentences"), list):
            units = data["sentences"]
        elif isinstance(data.get("segments"), list):
            units = data["segments"]
        elif isinstance(data.get("words"), list):
            top_words = data["words"]
        else:
            raise ValueError("无法识别 ASR 格式：需要 sentences / segments / words")
    else:
        raise ValueError("ASR JSON 顶层必须是对象或数组")

    words = []      # {text, start, end, unit}
    sentences = []  # {idx, text, start, end, has_words}
    if top_words is not None:
        units = [{"text": "".join(_word_text(w) for w in top_words), "words": top_words,
                  "start": top_words[0].get("start") if top_words else 0,
                  "end": top_words[-1].get("end") if top_words else 0}]

    for ui, u in enumerate(units):
        if not isinstance(u, dict):
            continue
        s_start, s_end = _num(u.get("start")), _num(u.get("end"))
        uw = u.get("words")
        if not uw and isinstance(u.get("timestamp"), list):  # FunASR：毫秒，逐字
            chars = [c for c in str(u.get("text", "")) if norm_char_keep(c)]
            ts = u["timestamp"]
            uw = []
            for ci, pair in enumerate(ts):
                if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                    uw.append({"w": chars[ci] if ci < len(chars) else "", "start": float(pair[0]) / 1000.0,
                               "end": float(pair[1]) / 1000.0})
        has_words = bool(uw)
        if has_words:
            for w in uw:
                ws, we = _num(w.get("start")), _num(w.get("end"))
                if ws is None:
                    continue
                words.append({"text": _word_text(w), "start": ws, "end": we if we is not None else ws, "unit": ui})
        text = u.get("text") or ("".join(_word_text(w) for w in uw) if uw else "")
        sentences.append({"idx": u.get("i", ui + 1), "explicit_idx": "i" in u, "text": str(text), "start": s_start, "end": s_end,
                          "has_words": has_words, "unit": ui})
    words.sort(key=lambda w: w["start"])
    explicit = bool(sentences) and all(s.get("explicit_idx") for s in sentences)
    return {"words": words, "sentences": sentences, "explicit_sentence_ids": explicit,
            "basis": data.get("basis") if isinstance(data, dict) else None,
            "duration_s": data.get("duration_s") if isinstance(data, dict) else None,
            "has_word_level": bool(words)}


def build_char_index(asr: dict):
    """字符流：优先词级（每字映射到所属词的 start/end）；无词级的句子按句加入（字映射到 None）。"""
    chars, owner = [], []
    units_with_words = {w["unit"] for w in asr["words"]}
    # 合并：按时间顺序遍历句子
    words_by_unit: dict = {}
    for w in asr["words"]:
        words_by_unit.setdefault(w["unit"], []).append(w)
    stream_units = []
    for s in asr["sentences"]:
        stream_units.append(s)
    for s in stream_units:
        if s["unit"] in units_with_words:
            for wi, w in enumerate(words_by_unit[s["unit"]]):
                for c in normalize(w["text"]):
                    chars.append(c)
                    owner.append({"kind": "word", "start": w["start"], "end": w["end"], "sentence": s["idx"],
                                  "unit": s["unit"]})
        else:
            txt = normalize(s["text"])
            for ci, c in enumerate(txt):
                chars.append(c)
                owner.append({"kind": "sentence", "start": s["start"], "sentence_start": ci == 0,
                              "sentence": s["idx"], "unit": s["unit"]})
    return "".join(chars), owner


def find_all(hay: str, needle: str) -> list[int]:
    out, i = [], hay.find(needle)
    while i != -1 and needle:
        out.append(i)
        i = hay.find(needle, i + 1)
    return out


def load_cues(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        cues = data.get("cues")
    else:
        cues = data
    if not isinstance(cues, list):
        raise ValueError("cues.json 需要是列表或含 cues 列表的对象")
    return cues


def resolve(cues, asr, speed: float, strict_multi: bool):
    stream, owner = build_char_index(asr)
    results, warnings = [], []
    ids = set()
    for n, cue in enumerate(cues):
        cid = str(cue.get("id") or f"cue_{n+1}")
        rec = {"id": cid, "phrase": cue.get("phrase", ""), "action": cue.get("action"), "target": cue.get("target"),
               "offset_s": float(cue.get("offset_s", 0.0) or 0.0)}
        for k in ("coverage", "note"):
            if k in cue:
                rec[k] = cue[k]
        if cid in ids:
            rec.update(status="error", reason="duplicate_id")
            warnings.append({"id": cid, "type": "duplicate_id", "msg": "cue id 重复"})
            results.append(rec)
            continue
        ids.add(cid)
        if not cue.get("phrase"):
            rec.update(status="error", reason="missing_phrase")
            warnings.append({"id": cid, "type": "missing_phrase", "msg": "缺少 phrase"})
            results.append(rec)
            continue

        candidates = [cue["phrase"]] + list(cue.get("aliases") or [])
        hits, matched = [], None
        use_sentence = cue.get("sentence") is not None
        if use_sentence and not asr.get("explicit_sentence_ids"):
            use_sentence = False
            rec["sentence_filter"] = "ignored_no_sentence_ids"
            warnings.append({"id": cid, "type": "sentence_filter_ignored",
                             "msg": "ASR 无句编号 i（如 Whisper segments），sentence 限定已忽略；多命中时请改用 occurrence"})
        for cand in candidates:
            needle = normalize(cand)
            pos = find_all(stream, needle)
            if use_sentence:
                pos = [p for p in pos if str(owner[p]["sentence"]) == str(cue["sentence"])]
            if pos:
                hits, matched = pos, cand
                break
        rec["matched_text"] = matched
        rec["hit_count"] = len(hits)
        if not hits:
            rec.update(status="unresolved", reason="not_found", t=None)
            warnings.append({"id": cid, "type": "not_found",
                             "msg": f"短语及别名均未在 ASR 中命中：{candidates}（可补充 aliases，如 ASR 同音误识写法）"})
            results.append(rec)
            continue

        occ = cue.get("occurrence")
        if len(hits) > 1:
            rec["all_hits_sentence"] = [owner[p]["sentence"] for p in hits]
            if occ is None:
                if strict_multi:
                    rec.update(status="ambiguous", reason="multi_hit", t=None)
                    warnings.append({"id": cid, "type": "multi_hit",
                                     "msg": f"命中 {len(hits)} 处（句 {rec['all_hits_sentence']}），请指定 occurrence 或 sentence"})
                    results.append(rec)
                    continue
                warnings.append({"id": cid, "type": "multi_hit",
                                 "msg": f"命中 {len(hits)} 处（句 {rec['all_hits_sentence']}），默认取第 1 处；建议指定 occurrence/sentence"})
                pick = hits[0]
                rec["occurrence_used"] = 1
            else:
                oi = int(occ)
                if oi < 1 or oi > len(hits):
                    rec.update(status="unresolved", reason="occurrence_out_of_range", t=None)
                    warnings.append({"id": cid, "type": "occurrence_out_of_range", "msg": f"occurrence={oi} 超出命中数 {len(hits)}"})
                    results.append(rec)
                    continue
                pick = hits[oi - 1]
                rec["occurrence_used"] = oi
        else:
            pick = hits[0]
            rec["occurrence_used"] = 1
            if occ not in (None, 1):
                rec.update(status="unresolved", reason="occurrence_out_of_range", t=None)
                warnings.append({"id": cid, "type": "occurrence_out_of_range", "msg": f"occurrence={occ} 但仅命中 1 处"})
                results.append(rec)
                continue

        anchor = cue.get("anchor", "start")
        idx = pick if anchor != "end" else pick + len(normalize(matched)) - 1
        o = owner[idx]
        if o["kind"] == "word":
            t_asr = o["end"] if anchor == "end" else o["start"]
            rec["timing_source"] = "word"
        else:
            if anchor == "start" and o.get("sentence_start"):
                t_asr = o["start"]
                rec["timing_source"] = "sentence_start"
            else:
                rec.update(status="unresolved", reason="unresolved_no_word_timing", t=None,
                           sentence=o["sentence"])
                warnings.append({"id": cid, "type": "unresolved_no_word_timing",
                                 "msg": "仅有句级时间戳且短语不在句首；拒绝按字符权重估算，请提供词级 ASR 或改用句首短语"})
                results.append(rec)
                continue
        if t_asr is None:
            rec.update(status="unresolved", reason="missing_timestamp", t=None)
            warnings.append({"id": cid, "type": "missing_timestamp", "msg": "命中位置缺少时间戳"})
            results.append(rec)
            continue
        t = t_asr / speed + rec["offset_s"]
        rec.update(status="resolved", t=round(t, 3), t_asr=round(t_asr, 3), sentence=o["sentence"], anchor=anchor)
        results.append(rec)

    # 顺序检查：按 cues 声明顺序，时间应非递减
    prev = None
    for r in results:
        if r.get("status") == "resolved":
            if prev is not None and r["t"] < prev[1] - 1e-6:
                warnings.append({"id": r["id"], "type": "order_regression",
                                 "msg": f"时间 {r['t']} 早于前一 cue {prev[0]} 的 {prev[1]}，请检查 occurrence/sentence"})
                r["order_warning"] = True
            prev = (r["id"], r["t"])
    return results, warnings


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="短语锚点 cue → ASR 绝对秒（确定性，不做字符估算）")
    ap.add_argument("--cues", required=True, help="cues.json")
    ap.add_argument("--asr", required=True, help="同时间基 ASR JSON")
    ap.add_argument("--speed", type=float, default=1.0, help="若 ASR 基于变速前音频，填变速倍率（输出 t/speed）")
    ap.add_argument("--strict-multi", action="store_true", help="多命中且未指定 occurrence/sentence 时判为失败")
    ap.add_argument("--allow-warnings", action="store_true", help="有告警仍返回 0")
    ap.add_argument("--out", help="timeline_cues.json 输出路径")
    ap.add_argument("--report", help="告警报告 JSON 输出路径")
    a = ap.parse_args(argv)
    if a.speed <= 0:
        print("[ERROR] --speed 必须 > 0", file=sys.stderr)
        return 2
    try:
        cues = load_cues(Path(a.cues))
        asr = load_asr(Path(a.asr))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    results, warnings = resolve(cues, asr, a.speed, a.strict_multi)
    resolved = [r for r in results if r.get("status") == "resolved"]
    out = {
        "schema": "timeline_cues/v1",
        "tool": TOOL, "version": VERSION,
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "asr_file": str(Path(a.asr)), "asr_basis": asr.get("basis"), "asr_word_level": asr["has_word_level"],
        "speed": a.speed, "timebase": "final_audio_seconds (t_asr / speed + offset_s)",
        "cues": results,
        "by_id": {r["id"]: r["t"] for r in resolved},
        "summary": {"total": len(results), "resolved": len(resolved), "unresolved": len(results) - len(resolved),
                    "warnings": len(warnings)},
    }
    print(f"{'id':<22} {'状态':<11} {'t(s)':>9}  {'句':<4} {'来源':<14} 短语 → 动作/目标")
    for r in results:
        t = "" if r.get("t") is None else f"{r['t']:.3f}"
        print(f"{r['id'][:22]:<22} {r.get('status',''):<11} {t:>9}  {str(r.get('sentence','')):<4} "
              f"{str(r.get('timing_source', r.get('reason',''))):<14} {r.get('phrase','')} → {r.get('action','')}/{r.get('target','')}")
    for w in warnings:
        print(f"  [WARN] {w['id']}: {w['type']} — {w['msg']}")
    s = out["summary"]
    print(f"合计 {s['total']}，解析 {s['resolved']}，未解析 {s['unresolved']}，告警 {s['warnings']}；"
          f"ASR 词级={'是' if asr['has_word_level'] else '否'}，speed={a.speed}")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"timeline_cues 已写入：{a.out}")
    if a.report:
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(json.dumps({"warnings": warnings, "summary": s}, ensure_ascii=False, indent=2), encoding="utf-8")
    if warnings and not a.allow_warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
