#!/usr/bin/env python3
"""Block formal delivery when screenshot evidence comes from another video."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def resolved(value: str, base: Path) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify that the evidence directory belongs to the plan source video.")
    parser.add_argument("plan")
    parser.add_argument("--evidence-dir", required=True)
    args = parser.parse_args()
    plan_path = Path(args.plan).expanduser().resolve()
    evidence_dir = Path(args.evidence_dir).expanduser().resolve()
    manifest_path = evidence_dir / "manifest.json"
    if not manifest_path.is_file():
        raise SystemExit("ERROR: 正式三文件交付需要证据目录内的 manifest.json。请先运行 prepare_video_review.py。")
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        source = resolved(str(plan["source_video"]), plan_path.parent)
        evidence_source = resolved(str(manifest["source"]), manifest_path.parent)
    except (KeyError, OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"ERROR: 无法核验证据来源：{exc}") from exc
    if source != evidence_source:
        raise SystemExit(
            "ERROR: 截图证据不属于当前用户视频。请为本次 source_video 重新运行 prepare_video_review.py，不能混用其他作品的截图。"
        )
    frame_count = len(list(evidence_dir.rglob("*.jpg")))
    if frame_count < 2:
        raise SystemExit("ERROR: 证据目录截图不足。至少需要两张用户原片截图。")
    print(f"EVIDENCE MANIFEST: VERIFIED | Frames: {frame_count}")


if __name__ == "__main__":
    main()
