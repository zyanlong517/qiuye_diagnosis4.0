#!/usr/bin/env python3
"""Validate the evidence plan for a Qiushi V4.0 editing guide."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

CONFIDENCE = {"high", "medium", "low"}
SIGNALS = {"pull", "steady", "risk"}
FORMAL_STATUSES = {"observed", "not-prominent", "unavailable"}
FORMAL_CATEGORIES = (
    "camera_movement",
    "shot_design",
    "editing",
    "rhythm",
)
FORBIDDEN = ("完播率提升", "播放量提升", "涨粉", "爆款", "预测完播率", "真实跳出率")
BARE_SHOT_CODE = re.compile(r"(?<![A-Za-z])S\d{3}\b")

def check_readable_references(value: object, path: str, errors: list[str]) -> None:
    """Keep internal shot IDs out of text shown to the creator."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"id", "case_ids", "frame", "source_video"}:
                continue
            check_readable_references(item, f"{path}.{key}", errors)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            check_readable_references(item, f"{path}[{index}]", errors)
    elif isinstance(value, str) and BARE_SHOT_CODE.search(value):
        errors.append(f"{path} contains a shot code such as S020. Replace it with the original timecode and a short visual description.")

def fail(errors: list[str]) -> None:
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    raise SystemExit(2)

def number(value: object, name: str, errors: list[str]) -> float | None:
    try:
        result = float(value)
        if not math.isfinite(result) or result < 0:
            raise ValueError
        return result
    except (TypeError, ValueError):
        errors.append(f"{name} must be a non-negative number.")
        return None

def validate(plan_path: Path, evidence_dir: Path | None = None) -> dict:
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail([f"Cannot read plan: {exc}"])
    errors: list[str] = []
    if not str(plan.get("source_video", "")).strip(): errors.append("source_video is required.")
    if not str(plan.get("report_title", "")).strip(): errors.append("report_title is required.")
    intent = plan.get("creator_intent")
    if not isinstance(intent, dict) or not str(intent.get("summary", "")).strip(): errors.append("creator_intent.summary is required.")
    elif intent.get("confidence", "medium") not in CONFIDENCE: errors.append("creator_intent.confidence must be high, medium or low.")
    if any(field in plan for field in ("content_reconstruction", "type_profile", "formal_language_scan")):
        validate_review_facts(plan, errors)
    overall = plan.get("overall_assessment")
    if not isinstance(overall, dict): errors.append("overall_assessment is required.")
    else:
        for field in ("one_sentence", "first_priority", "summary"):
            if not str(overall.get(field, "")).strip(): errors.append(f"overall_assessment.{field} is required.")
    segments = plan.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append("segments must contain at least one segment."); segments = []
    ids: set[str] = set(); previous_end = 0.0
    for index, segment in enumerate(segments, 1):
        prefix = f"segments[{index}]"
        if not isinstance(segment, dict): errors.append(f"{prefix} must be an object."); continue
        identity = str(segment.get("id", "")).strip()
        if not identity or identity in ids: errors.append(f"{prefix}.id must be unique.")
        ids.add(identity)
        if not str(segment.get("label", "")).strip() or not str(segment.get("task", "")).strip(): errors.append(f"{prefix} needs label and task.")
        start = number(segment.get("start"), f"{prefix}.start", errors); end = number(segment.get("end"), f"{prefix}.end", errors)
        if start is not None and end is not None:
            if end <= start: errors.append(f"{prefix} must satisfy start < end.")
            elif start + 0.01 < previous_end: errors.append(f"{prefix} overlaps the previous segment.")
            previous_end = max(previous_end, end)
    path = plan.get("viewing_path")
    if not isinstance(path, dict) or path.get("basis") != "qualitative":
        errors.append("viewing_path.basis must equal qualitative."); beats = []
    else:
        beats = path.get("beats")
        if not isinstance(beats, list) or len(beats) < 2: errors.append("viewing_path.beats must contain at least two evidence beats."); beats = []
    for index, beat in enumerate(beats, 1):
        prefix = f"viewing_path.beats[{index}]"
        if not isinstance(beat, dict): errors.append(f"{prefix} must be an object."); continue
        for field in ("label", "reason", "action"):
            if not str(beat.get(field, "")).strip(): errors.append(f"{prefix}.{field} is required.")
        if beat.get("signal") not in SIGNALS: errors.append(f"{prefix}.signal must be pull, steady or risk.")
        start = number(beat.get("start"), f"{prefix}.start", errors); end = number(beat.get("end"), f"{prefix}.end", errors)
        if start is not None and end is not None and end <= start: errors.append(f"{prefix} must satisfy start < end.")
    issues = plan.get("issues")
    if not isinstance(issues, list): errors.append("issues must be a list."); issues = []
    issue_ids: set[str] = set()
    for index, issue in enumerate(issues, 1):
        prefix = f"issues[{index}]"
        if not isinstance(issue, dict): errors.append(f"{prefix} must be an object."); continue
        identity = str(issue.get("id", "")).strip()
        if not identity or identity in issue_ids: errors.append(f"{prefix}.id must be unique.")
        issue_ids.add(identity)
        for field in ("headline", "evidence", "action"):
            if not str(issue.get(field, "")).strip(): errors.append(f"{prefix}.{field} is required.")
        start = number(issue.get("start"), f"{prefix}.start", errors)
        end = number(issue.get("end"), f"{prefix}.end", errors)
        comparison = issue.get("cut_comparison")
        if "cut_comparison" in issue:
            if not isinstance(comparison, dict):
                errors.append(f"{prefix}.cut_comparison must be an object.")
            else:
                validate_comparison(comparison, prefix, start, end, evidence_dir, errors)
        moments = issue.get("evidence_moments")
        if not moments and comparison is None:
            errors.append(f"{prefix} needs screenshot evidence.")
        if isinstance(moments, list):
            for moment_index, moment in enumerate(moments, 1):
                moment_prefix = f"{prefix}.evidence_moments[{moment_index}]"
                if not isinstance(moment, dict) or not str(moment.get("label", "")).strip(): errors.append(f"{moment_prefix}.label is required."); continue
                number(moment.get("time"), f"{moment_prefix}.time", errors)
                if not str(moment.get("frame", "")).strip(): errors.append(f"{moment_prefix}.frame is required for a visual map.")
        elif moments is not None:
            errors.append(f"{prefix}.evidence_moments must be a list.")
        method = issue.get("qiushi_method")
        if not isinstance(method, dict) or not all(str(method.get(field, "")).strip() for field in ("name", "rule", "why_here")): errors.append(f"{prefix}.qiushi_method needs name, rule and why_here.")
    if "voice_map_delivery" in plan:
        errors.append("V4.0 produces one HTML only; remove voice_map_delivery from the plan.")
    serialized = json.dumps(plan, ensure_ascii=False)
    if str(plan.get("report_version", "")) != "4.0":
        errors.append("report_version must be 4.0.")
    else:
        validate_v40(plan, evidence_dir, errors)
    for key, value in plan.items():
        check_readable_references(value, key, errors)
    for phrase in FORBIDDEN:
        if phrase in serialized: errors.append(f"Plan contains unsupported performance claim: {phrase}")
    if errors: fail(errors)
    return plan


def validate_v40(plan: dict, evidence_dir: Path | None, errors: list[str]) -> None:
    """Validate the four-section V4.0 HTML plan and source evidence."""
    valid_ends: list[float] = []
    for item in plan.get("segments", []):
        if not isinstance(item, dict):
            continue
        try:
            end = float(item.get("end"))
            if math.isfinite(end) and end >= 0:
                valid_ends.append(end)
        except (TypeError, ValueError):
            pass  # The segment-level validator reports the invalid value.
    total = max(valid_ends, default=0)
    profile = plan.get("type_profile")
    if not isinstance(profile, dict) or not str(profile.get("primary_type", "")).strip() or not str(profile.get("viewing_contract", "")).strip():
        errors.append("V4.0 requires type_profile.primary_type and viewing_contract.")
    elif not str(profile.get("production_mode", "")).strip():
        errors.append("V4.0 requires type_profile.production_mode (for example live-action, AI or hybrid).")
    concept = plan.get("concept_review")
    required_dimensions = {"theme", "opening", "attention", "rhythm"}
    if not isinstance(concept, dict) or not str(concept.get("summary", "")).strip():
        errors.append("concept_review.summary is required for V4.0.")
        checks = []
    else:
        if "audio_scope" in concept:
            errors.append("V4.0 no longer diagnoses original audio; remove concept_review.audio_scope.")
        checks = concept.get("checks")
        if not isinstance(checks, list):
            errors.append("concept_review.checks must be a list.")
            checks = []
    seen_dimensions: set[str] = set()
    for index, item in enumerate(checks):
        prefix = f"concept_review.checks[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object.")
            continue
        dimension = str(item.get("dimension", ""))
        if dimension in seen_dimensions:
            errors.append(f"{prefix}.dimension is duplicated.")
        seen_dimensions.add(dimension)
        if item.get("status") not in {"working", "change", "unverified"}:
            errors.append(f"{prefix}.status must be working, change or unverified.")
        for field in ("judgment", "evidence", "action"):
            if not str(item.get(field, "")).strip():
                errors.append(f"{prefix}.{field} is required.")
        start = number(item.get("start"), f"{prefix}.start", errors)
        end = number(item.get("end"), f"{prefix}.end", errors)
        if start is not None and end is not None and (end <= start or end > total + .25):
            errors.append(f"{prefix} must point to an interval in the original film.")
        if dimension in {"music", "sound_effects", "sound"}:
            errors.append(f"{prefix}.dimension is an audio diagnosis; V4.0 only gives music recommendations.")
    if required_dimensions - seen_dimensions:
        errors.append("concept_review.checks must cover theme, opening, attention and rhythm.")
    validate_music_recommendations(plan.get("music_recommendations"), total, errors)

    groups = plan.get("shot_groups")
    if not isinstance(groups, list) or not groups:
        errors.append("shot_groups must cover the original film.")
        groups = []
    previous_group_end = 0.0
    for index, group in enumerate(groups):
        prefix = f"shot_groups[{index}]"
        if not isinstance(group, dict):
            errors.append(f"{prefix} must be an object.")
            continue
        start = number(group.get("start"), f"{prefix}.start", errors)
        end = number(group.get("end"), f"{prefix}.end", errors)
        for field in ("title", "task", "diagnosis", "action"):
            if not str(group.get(field, "")).strip():
                errors.append(f"{prefix}.{field} is required.")
        if start is not None and end is not None:
            if end <= start or abs(start - previous_group_end) > .25:
                errors.append(f"{prefix} must follow the previous group without a gap or overlap.")
            previous_group_end = end
        shots = group.get("shots")
        if not isinstance(shots, list) or not shots:
            errors.append(f"{prefix}.shots must contain every shot in this group.")
            continue
        previous_shot_end = start
        for shot_index, shot in enumerate(shots):
            shot_prefix = f"{prefix}.shots[{shot_index}]"
            if not isinstance(shot, dict):
                errors.append(f"{shot_prefix} must be an object.")
                continue
            shot_start = number(shot.get("start"), f"{shot_prefix}.start", errors)
            shot_end = number(shot.get("end"), f"{shot_prefix}.end", errors)
            for field in ("visual", "function", "reason", "action"):
                if not str(shot.get(field, "")).strip():
                    errors.append(f"{shot_prefix}.{field} is required.")
            if shot.get("status") not in {"keep", "change", "check"}:
                errors.append(f"{shot_prefix}.status must be keep, change or check.")
            if shot_start is not None and shot_end is not None:
                if shot_end <= shot_start or (previous_shot_end is not None and abs(shot_start - previous_shot_end) > .25):
                    errors.append(f"{shot_prefix} must follow the previous shot without a gap or overlap.")
                previous_shot_end = shot_end
            check_optional_frame(shot.get("frame"), shot_prefix, evidence_dir, errors)
        if end is not None and previous_shot_end is not None and abs(previous_shot_end - end) > .25:
            errors.append(f"{prefix}.shots do not reach the group end.")
    if groups and abs(previous_group_end - total) > .25:
        errors.append("shot_groups must cover the complete film duration.")

    strengths = plan.get("strengths")
    if not isinstance(strengths, list) or not strengths:
        errors.append("strengths must contain evidence-backed strengths.")
        strengths = []
    for index, item in enumerate(strengths):
        prefix = f"strengths[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object.")
            continue
        for field in ("visual", "viewer_value", "preserve"):
            if not str(item.get(field, "")).strip():
                errors.append(f"{prefix}.{field} is required.")
        start = number(item.get("start"), f"{prefix}.start", errors)
        end = number(item.get("end"), f"{prefix}.end", errors)
        if start is not None and end is not None and (end <= start or end > total + .25):
            errors.append(f"{prefix} must point to an interval in the original film.")
        check_optional_frame(item.get("frame"), prefix, evidence_dir, errors)

    edit_plan = plan.get("edit_plan")
    if not isinstance(edit_plan, dict) or not str(edit_plan.get("goal", "")).strip() or not str(edit_plan.get("coverage_note", "")).strip():
        errors.append("edit_plan needs goal and coverage_note.")
        steps = []
    else:
        steps = edit_plan.get("steps")
        if not isinstance(steps, list) or not steps:
            errors.append("edit_plan.steps must contain the full proposed sequence.")
            steps = []
    for index, step in enumerate(steps):
        prefix = f"edit_plan.steps[{index}]"
        if not isinstance(step, dict):
            errors.append(f"{prefix} must be an object.")
            continue
        for field in ("visual", "edit", "music", "purpose"):
            if not str(step.get(field, "")).strip():
                errors.append(f"{prefix}.{field} is required.")
        if "audio" in step:
            errors.append(f"{prefix}.audio is not allowed; use music for optional soundtrack placement suggestions only.")
        status = step.get("material_status")
        if status not in {"existing", "conditional"}:
            errors.append(f"{prefix}.material_status must be existing or conditional.")
        if status == "conditional" and not str(step.get("condition", "")).strip():
            errors.append(f"{prefix}.condition is required for conditional material.")
        if status == "existing" or step.get("source_start") is not None or step.get("source_end") is not None:
            start = number(step.get("source_start"), f"{prefix}.source_start", errors)
            end = number(step.get("source_end"), f"{prefix}.source_end", errors)
            if start is not None and end is not None and (end <= start or end > total + .25):
                errors.append(f"{prefix} source interval is outside the original film.")
            frame_time = step.get("frame_time")
            if frame_time is not None:
                shot_time = number(frame_time, f"{prefix}.frame_time", errors)
                if shot_time is not None and start is not None and end is not None and not start <= shot_time < end:
                    errors.append(f"{prefix}.frame_time must be inside its source interval.")
        check_optional_frame(step.get("frame"), prefix, evidence_dir, errors)
        if status == "existing" and not str(step.get("frame", "")).strip():
            errors.append(f"{prefix}.frame is required in V4.0 so the HTML edit instruction is visually traceable.")
    inserts = edit_plan.get("optional_inserts", []) if isinstance(edit_plan, dict) else []
    if not isinstance(inserts, list):
        errors.append("edit_plan.optional_inserts must be a list when present.")
        inserts = []
    for index, insert in enumerate(inserts):
        prefix = f"edit_plan.optional_inserts[{index}]"
        if not isinstance(insert, dict):
            errors.append(f"{prefix} must be an object.")
            continue
        after = insert.get("after_step")
        if not isinstance(after, int) or isinstance(after, bool) or not 1 <= after <= len(steps):
            errors.append(f"{prefix}.after_step must identify a step in the new sequence.")
        for field in ("visual", "reason", "shot_design", "connection", "fallback"):
            if not str(insert.get(field, "")).strip():
                errors.append(f"{prefix}.{field} is required.")
        if not str(insert.get("sketch", "")).strip():
            errors.append(f"{prefix}.sketch is required for a proposed insert; do not present a text placeholder as a sketch.")
        duration = number(insert.get("duration"), f"{prefix}.duration", errors)
        if duration is not None and duration <= 0:
            errors.append(f"{prefix}.duration must be positive.")
        if insert.get("source_start") is not None or insert.get("source_end") is not None:
            errors.append(f"{prefix} is new material and must not claim an original-film timecode.")
        check_optional_frame(insert.get("sketch"), prefix, evidence_dir, errors)


def check_optional_frame(frame: object, prefix: str, evidence_dir: Path | None, errors: list[str]) -> None:
    if not frame or evidence_dir is None:
        return
    path = Path(str(frame)).expanduser()
    if not path.is_absolute():
        path = evidence_dir / path
    if not path.is_file():
        errors.append(f"{prefix}.frame was not found.")

def validate_music_recommendations(value: object, total: float, errors: list[str]) -> None:
    prefix = "music_recommendations"
    if not isinstance(value, dict):
        errors.append(f"{prefix} is required; provide music guidance based on film type and visual emotion.")
        return
    for field in ("overall_direction",):
        if not str(value.get(field, "")).strip():
            errors.append(f"{prefix}.{field} is required.")
    keywords = value.get("search_keywords")
    if not isinstance(keywords, list) or len([x for x in keywords if str(x).strip()]) < 3:
        errors.append(f"{prefix}.search_keywords must contain at least three copy-ready queries.")
    emotional_map = value.get("emotional_map")
    if not isinstance(emotional_map, list) or not emotional_map:
        errors.append(f"{prefix}.emotional_map must map music suggestions to source-picture intervals.")
        emotional_map = []
    for index, item in enumerate(emotional_map):
        item_prefix = f"{prefix}.emotional_map[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{item_prefix} must be an object.")
            continue
        for field in ("emotion", "arrangement"):
            if not str(item.get(field, "")).strip():
                errors.append(f"{item_prefix}.{field} is required.")
        start = number(item.get("start"), f"{item_prefix}.start", errors)
        end = number(item.get("end"), f"{item_prefix}.end", errors)
        if start is not None and end is not None and (end <= start or end > total + .25):
            errors.append(f"{item_prefix} must point to a source-picture interval.")
    status = value.get("lookup_status", "verified")
    if status not in {"verified", "unavailable"}:
        errors.append(f"{prefix}.lookup_status must be verified or unavailable.")
    tracks = value.get("tracks")
    if not isinstance(tracks, list):
        errors.append(f"{prefix}.tracks must be a list.")
        tracks = []
    if status == "verified" and len(tracks) != 5:
        errors.append(f"{prefix}.tracks must contain exactly five verified listening candidates.")
    if status == "unavailable" and (tracks or not str(value.get("fallback_note", "")).strip()):
        errors.append(f"{prefix} unavailable mode needs no fabricated tracks and a clear fallback_note.")
    for index, item in enumerate(tracks):
        item_prefix = f"{prefix}.tracks[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{item_prefix} must be an object.")
            continue
        for field in ("title", "creator", "library", "url", "fit", "suggested_section", "license_scope"):
            if not str(item.get(field, "")).strip():
                errors.append(f"{item_prefix}.{field} is required.")
        parsed = urlparse(str(item.get("url", "")))
        if parsed.scheme != "https" or not parsed.netloc:
            errors.append(f"{item_prefix}.url must be a valid HTTPS track or catalog search page.")


def validate_review_facts(plan: dict, errors: list[str]) -> None:
    reconstruction = plan.get("content_reconstruction")
    if not isinstance(reconstruction, dict):
        errors.append("content_reconstruction is required: first reconstruct what actually happens in the film.")
    else:
        if not str(reconstruction.get("actual_subject", "")).strip(): errors.append("content_reconstruction.actual_subject is required.")
        sequence = reconstruction.get("literal_sequence")
        if not isinstance(sequence, list) or not any(str(item).strip() for item in sequence):
            errors.append("content_reconstruction.literal_sequence needs factual steps.")
        if not str(reconstruction.get("ending_or_payoff", "")).strip(): errors.append("content_reconstruction.ending_or_payoff is required.")

    profile = plan.get("type_profile")
    if not isinstance(profile, dict):
        errors.append("type_profile is required: identify the film type before diagnosing it.")
    else:
        if not str(profile.get("primary_type", "")).strip(): errors.append("type_profile.primary_type is required.")
        if not str(profile.get("viewing_contract", "")).strip(): errors.append("type_profile.viewing_contract is required.")
        standards = profile.get("diagnostic_standard")
        if not isinstance(standards, list) or not any(str(item).strip() for item in standards):
            errors.append("type_profile.diagnostic_standard must contain at least one type-specific standard.")

    scan = plan.get("formal_language_scan")
    if isinstance(scan, dict) and ({"sound_music", "text_voice_performance"} & set(scan)):
        errors.append("formal_language_scan must not include audio, voice or sound diagnosis fields.")
    if not isinstance(scan, dict):
        errors.append("formal_language_scan is required: inspect camera, shots, visual editing and rhythm.")
    else:
        if not str(scan.get("dominant_mechanism", "")).strip(): errors.append("formal_language_scan.dominant_mechanism is required.")
        for category in FORMAL_CATEGORIES:
            item = scan.get(category)
            prefix = f"formal_language_scan.{category}"
            if not isinstance(item, dict):
                errors.append(f"{prefix} is required.")
                continue
            status = item.get("status")
            if status not in FORMAL_STATUSES:
                errors.append(f"{prefix}.status must be observed, not-prominent or unavailable.")
            findings = item.get("findings")
            if not isinstance(findings, list):
                errors.append(f"{prefix}.findings must be a list.")
                continue
            if status == "observed" and not findings:
                errors.append(f"{prefix}.findings cannot be empty when status is observed.")
            for finding_index, finding in enumerate(findings, 1):
                finding_prefix = f"{prefix}.findings[{finding_index}]"
                if not isinstance(finding, dict):
                    errors.append(f"{finding_prefix} must be an object.")
                    continue
                for field in ("technique", "evidence", "effect"):
                    if not str(finding.get(field, "")).strip(): errors.append(f"{finding_prefix}.{field} is required.")
                start = number(finding.get("start"), f"{finding_prefix}.start", errors)
                end = number(finding.get("end"), f"{finding_prefix}.end", errors)


def validate_comparison(comparison: dict, prefix: str, start: float | None, end: float | None, evidence_dir: Path | None, errors: list[str]) -> None:
    prefix += ".cut_comparison"
    if comparison.get("kind") not in ("cut", "within_shot"):
        errors.append(f"{prefix}.kind must be cut or within_shot.")
    if not str(comparison.get("viewer_effect") or "").strip():
        errors.append(f"{prefix}.viewer_effect is required.")
    times = []
    frames = []
    for side in ("before", "after"):
        item = comparison.get(side)
        if not isinstance(item, dict):
            errors.append(f"{prefix}.{side} must be an object.")
            continue
        time = number(item.get("time"), f"{prefix}.{side}.time", errors)
        if time is not None:
            times.append(time)
            if (start is not None and time < start) or (end is not None and time > end):
                errors.append(f"{prefix}.{side}.time is outside the issue range.")
        frame = str(item.get("frame") or "").strip()
        if not frame or not str(item.get("label") or "").strip():
            errors.append(f"{prefix}.{side} needs a frame and a label.")
        elif evidence_dir is not None:
            frame_path = (evidence_dir / Path(frame).expanduser()).resolve()
            if not frame_path.is_file():
                errors.append(f"{prefix}.{side}.frame was not found.")
            frame = str(frame_path)
        frames.append(frame)
    if len(times) == 2 and times[0] >= times[1]:
        errors.append(f"{prefix} must satisfy before.time < after.time.")
    if len(frames) == 2 and frames[0] == frames[1]:
        errors.append(f"{prefix} needs two distinct screenshots.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a Qiushi V4.0 short-video diagnosis plan.")
    parser.add_argument("plan")
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    plan = validate(Path(args.plan).expanduser().resolve(), args.evidence_dir)
    print("SHORT VIDEO DIAGNOSIS PLAN: VALID")
    print(f"Segments: {len(plan['segments'])} | Beats: {len(plan['viewing_path']['beats'])} | Issues: {len(plan['issues'])}")

if __name__ == "__main__": main()
