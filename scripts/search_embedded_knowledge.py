#!/usr/bin/env python3
"""Search only embedded cards, maps and portable evidence records.

It intentionally has no source-library configuration and never searches a
buyer's disk for Qiushi cases. External files are relevant only when a buyer
explicitly uploads them as their own supplementary material.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


SYNONYMS = {
    # “流水账”是跨题材症状；不预设成旅拍或 Vlog，避免检索时误把题材带偏。
    "流水账": ["事件", "段落", "推进"],
    "开头平": ["开头", "顶点", "问题", "人物入场"],
    "看不懂": ["信息", "关键动作", "镜头顺序", "结果"],
    "拖沓": ["快切", "跳切", "节奏", "无效时间"],
    "旅拍": ["旅拍", "故事", "当地", "抵达", "收尾"],
    "产品": ["产品", "使用场景", "功能", "动作", "结果"],
    "民宿": ["空间", "民宿", "关键词", "氛围", "层次"],
    "空间": ["空间", "民宿", "前中后景", "关键词"],
    "表情": ["人物", "反应", "近景", "情绪"],
    "whoosh": ["Whoosh", "转场", "动势", "速度"],
    "提示词": ["提示词", "信息取舍", "景别", "机位", "运动", "时长", "剪辑"],
}

# The map is chosen before retrieval.  It prevents a shared symptom such as
# “流水账” from making a travel card outrank a Vlog card in a Vlog diagnosis.
MAP_CATEGORIES = {
    "vlog": "生活Vlog",
    "travel": "旅拍",
    "emotional": "人物与情绪",
    "product": "产品片",
    "space": "空间与民宿",
    "character": "人物与情绪",
    "narrative": "叙事与剧情",
    "tutorial": "镜头与剪辑",
    # AI 镜头语言的主要依据是提示词/镜头规则本身；不按自动题材标签过滤案例。
    "ai-visual": None,
}

# The new teaching-video and spreadsheet evidence uses teaching tags rather
# than the older case-index category labels.  Route it deliberately instead of
# returning all 2,014 records for every diagnosis.
MAP_EVIDENCE_TAGS = {
    "vlog": {"Vlog", "开场结构", "镜头语言", "人物表达"},
    "travel": {"旅拍", "开场结构", "镜头语言", "剪辑节奏"},
    "emotional": {"人物表达", "镜头语言"},
    "product": {"产品与空间", "镜头语言", "剪辑节奏"},
    "space": {"产品与空间", "镜头语言"},
    "character": {"人物表达", "镜头语言", "开场结构"},
    "narrative": {"开场结构", "人物表达", "剪辑节奏"},
    "tutorial": {"开场结构", "镜头语言", "剪辑节奏"},
    "ai-visual": {"镜头语言", "剪辑节奏"},
}


def terms(query: str) -> set[str]:
    found = {item.lower() for item in re.split(r"[\s,，、;；]+", query) if item.strip()}
    found.add(query.lower())
    for key, additions in SYNONYMS.items():
        if key.lower() in query.lower():
            found.add(key.lower())
            found.update(item.lower() for item in additions)
    return found


def read_jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def score_record(record: dict, query_terms: set[str]) -> tuple[int, list[str]]:
    blob = json.dumps(record, ensure_ascii=False).lower()
    matched = [term for term in query_terms if term in blob]
    score = len(matched)
    title = str(record.get("title", record.get("case_id", ""))).lower()
    for term in matched:
        if term in title:
            score += 5
    if record.get("text_evidence_path"):
        score += 1
    return score, sorted(matched)


def teaching_record_matches_map(record: dict, map_id: str | None) -> bool:
    if not map_id:
        return True
    tags = set(record.get("tags", []))
    if tags:
        return bool(tags.intersection(MAP_EVIDENCE_TAGS.get(map_id, set())))
    # Script-table evidence predates the tag schema.  Its portable topic and
    # source label still provide a reliable first-pass route; the score stage
    # then decides whether it really matches the symptom.
    blob = json.dumps(record, ensure_ascii=False).lower()
    map_terms = {
        "vlog": ("vlog", "日常", "生活记录"),
        "travel": ("旅拍", "旅行", "城市", "露营", "骑行"),
        "emotional": ("情绪", "温情", "人物"),
        "product": ("产品", "企业", "工厂", "广告"),
        "space": ("民宿", "酒店", "空间", "餐厅"),
        "character": ("人物", "毕业", "教师", "故事"),
        "narrative": ("剧情", "故事", "悬疑", "tvc"),
            "tutorial": ("教程", "口播", "讲解", "教学"),
        "ai-visual": ("镜头", "构图", "转场", "分镜"),
    }
    return any(term in blob for term in map_terms.get(map_id, ()))


def full_library_paths(root: Path) -> list[tuple[Path, str, str]]:
    """Return the V2.7 full-library evidence layers without external paths."""
    library = root / "qiushi-full-library"
    return [
        (library / "qiushi-case-evidence-deduped.jsonl", "full_case_evidence", "已验证案例表证据"),
        (library / "qiushi-all-teaching-evidence.jsonl", "full_teaching_evidence", "已验证教学文字证据"),
        (
            library / "video-teaching-evidence" / "qiushi-video-teaching-evidence.jsonl",
            "video_teaching_lead",
            "教学视频补充线索，需交叉核对",
        ),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Search embedded Qiushi V2 knowledge.")
    parser.add_argument("query")
    parser.add_argument("--type", choices=["all", "cards", "cases"], default="all")
    parser.add_argument("--map", dest="map_id", help="Restrict retrieval to a routed case map, for example vlog or narrative.")
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent / "knowledge"
    query_terms = terms(args.query)
    maps = json.loads((root / "case-maps" / "index.json").read_text(encoding="utf-8"))
    allowed_card_ids = None
    category = None
    if args.map_id:
        if args.map_id not in maps:
            choices = "、".join(sorted(maps))
            raise SystemExit(f"ERROR: unknown map '{args.map_id}'. Choose one of: {choices}")
        allowed_card_ids = set(maps[args.map_id].get("cards", []))
        category = MAP_CATEGORIES.get(args.map_id)
    results = []
    if args.type in {"all", "cards"}:
        card_paths = [root / "judgment-cards" / "cards.jsonl", root / "judgment-cards" / "video-teaching-cards.jsonl"]
        for card_path in card_paths:
            if not card_path.exists():
                continue
            for item in read_jsonl(card_path):
                # Original map routing is strict for original cards.  New
                # VTC cards are symptom-matched, because they are an extension
                # of the routed topic rather than part of the old map list.
                if allowed_card_ids is not None and item.get("card_id", "").startswith("JC-") and item.get("card_id") not in allowed_card_ids:
                    continue
                score, matched = score_record(item, query_terms)
                if item.get("card_id", "").startswith("VTC-") and args.map_id:
                    dimension = str(item.get("dimension", ""))
                    if args.map_id in {"vlog", "travel", "product", "space", "character", "narrative"}:
                        score += 1
                if allowed_card_ids is not None and item.get("card_id") in allowed_card_ids:
                    score += 2
                if score:
                    results.append({"kind": "judgment_card", "score": score, "matched_terms": matched, "record": item})
    if args.type in {"all", "cases"}:
        # QS method-card citations use a separate canonical index.  Search it
        # explicitly so a cited case can never be visible only in an atlas
        # summary while remaining unavailable to normal retrieval.
        method_card_evidence = root / "evidence" / "method-card-evidence.jsonl"
        if method_card_evidence.exists():
            for item in read_jsonl(method_card_evidence):
                if not teaching_record_matches_map(item, args.map_id):
                    continue
                score, matched = score_record(item, query_terms)
                if score:
                    results.append(
                        {
                            "kind": "method_card_evidence",
                            "score": score,
                            "matched_terms": matched,
                            "evidence_tier": "方法卡正式原始证据",
                            "record": item,
                        }
                    )
        for item in read_jsonl(root / "evidence" / "cases.jsonl"):
            if category and category not in item.get("categories", []):
                continue
            score, matched = score_record(item, query_terms)
            if score:
                results.append({"kind": "case_evidence", "score": score, "matched_terms": matched, "record": item})
        for teaching_name in ("teaching-source-evidence.jsonl", "teaching-table-evidence.jsonl", "teaching-script-evidence.jsonl"):
            teaching_path = root / "evidence" / teaching_name
            if not teaching_path.exists():
                continue
            for item in read_jsonl(teaching_path):
                if not teaching_record_matches_map(item, args.map_id):
                    continue
                score, matched = score_record(item, query_terms)
                if score:
                    results.append({"kind": "teaching_evidence", "score": score, "matched_terms": matched, "record": item})
        for evidence_path, kind, tier in full_library_paths(root):
            if not evidence_path.exists():
                continue
            for item in read_jsonl(evidence_path):
                if not teaching_record_matches_map(item, args.map_id):
                    continue
                score, matched = score_record(item, query_terms)
                if score:
                    results.append(
                        {
                            "kind": kind,
                            "score": score,
                            "matched_terms": matched,
                            "evidence_tier": tier,
                            "record": item,
                        }
                    )
    results.sort(key=lambda item: (-item["score"], item["kind"], item["record"].get("case_id", item["record"].get("card_id", ""))))
    results = results[:max(1, min(args.limit, 20))]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for item in results:
            record = item["record"]
            label = record.get("title", record.get("case_id", record.get("card_id", "未命名")))
            source = "、".join(record.get("source_case_ids", []))
            print(f"[{item['kind']}] {label} | score={item['score']} | sources={source}")


if __name__ == "__main__":
    main()
