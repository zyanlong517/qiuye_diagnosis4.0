#!/usr/bin/env python3
"""Build one standalone Qiushi V4.0 editing-guide HTML from a validated plan."""

from __future__ import annotations

import argparse
import base64
import html
import io
import mimetypes
import re
from pathlib import Path

from PIL import Image
from validate_editing_guide_plan import validate


PALETTE = {
    "risk": "#ff8a78",
    "pull": "#b6d77a",
    "steady": "#8ca5bd",
    "ink": "#0d1724",
    "paper": "#f6f1e8",
    "muted": "#aeb8c4",
    "line": "#2a3948",
    "amber": "#e8ae62",
}
SEGMENT_COLORS = ("#75894a", "#6f859a", "#a76f40", "#a84242", "#6f748e", "#77644e")
FORMAL_LABELS = {
    "camera_movement": "运镜",
    "shot_design": "镜头设计",
    "editing": "剪辑",
    "rhythm": "节奏",
}
FORMAL_STATUS_LABELS = {
    "observed": "已观察",
    "not-prominent": "未突出",
    "unavailable": "无法核对",
}



def text(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


TIMECODE_IN_TEXT = re.compile(r"(?<!\d)(\d{1,3}):([0-5]\d)(?!\d)")


def render_time_links(value: object) -> str:
    """Turn written timecodes in edit actions into jumps to the source video."""
    source = str(value or "")
    parts: list[str] = []
    cursor = 0
    for match in TIMECODE_IN_TEXT.finditer(source):
        parts.append(text(source[cursor:match.start()]))
        seconds = int(match.group(1)) * 60 + int(match.group(2))
        parts.append(f'<button type="button" class="inline-time" data-time="{seconds}" aria-label="跳到原片 {match.group(0)}">{match.group(0)}</button>')
        cursor = match.end()
    parts.append(text(source[cursor:]))
    return "".join(parts)


def timestamp(value: object) -> str:
    try:
        seconds = max(0, float(value))
    except (TypeError, ValueError):
        seconds = 0
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}:{secs:02d}"


def resolve(path_value: object, root: Path) -> Path | None:
    if not str(path_value or "").strip():
        return None
    path = Path(str(path_value).strip()).expanduser()
    return path if path.is_absolute() else (root / path).resolve()


def image_data(path_value: object, root: Path) -> str:
    path = resolve(path_value, root)
    if not path or not path.is_file():
        return ""
    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
            image.thumbnail((440, 280))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=82, optimize=True)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"
    except Exception:
        mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def duration(plan: dict) -> float:
    values: list[float] = []
    for item in plan.get("segments", []) + plan.get("viewing_path", {}).get("beats", []):
        try:
            values.append(float(item.get("end", 0)))
        except (AttributeError, TypeError, ValueError):
            pass
    for issue in plan.get("issues", []):
        try:
            values.append(float(issue.get("end", 0)))
        except (AttributeError, TypeError, ValueError):
            pass
    return max(values or [1.0])


def card_image(frame: object, label: str, moment: object, root: Path) -> str:
    source = image_data(frame, root)
    if source:
        try:
            seconds = max(0, float(moment))
        except (TypeError, ValueError):
            seconds = 0
        return f'<button type="button" class="frame-link" data-time="{seconds}"><figure class="frame"><img src="{source}" alt="{text(label)}" loading="lazy"><figcaption><b>{timestamp(moment)}</b>　{text(label)}</figcaption></figure></button>'
    return f'<figure class="frame missing"><div>截图待核对</div><figcaption><b>{timestamp(moment)}</b>　{text(label)}</figcaption></figure>'


def render_cut_comparison(comparison: dict, root: Path) -> str:
    if not comparison:
        return ""
    same_shot = comparison["kind"] == "within_shot"
    heading = "同一镜头的前后变化" if same_shot else "切点前后对照"
    labels = ("镜内前段", "镜内后段") if same_shot else ("切前", "切后")
    cards = []
    for side, label in zip(("before", "after"), labels):
        moment = comparison[side]
        source = image_data(moment["frame"], root)
        if not source:
            raise ValueError(f"关键切点截图无法读取：{moment['frame']}")
        seconds = float(moment["time"])
        minutes, seconds_in_minute = divmod(round(seconds * 1000), 60000)
        timecode = f"{minutes}:{seconds_in_minute / 1000:06.3f}"
        cards.append(
            f'<button type="button" class="compare-frame" data-time="{seconds}">'
            f'<span><b>{label} · {timecode}</b></span>'
            f'<img alt="{text(moment["label"])}" src="{source}" loading="lazy">'
            f'<span>{text(moment["label"])}</span></button>'
        )
    reshoot = comparison.get("reshoot_if")
    reshoot_line = f'<p><b>什么时候才补拍</b>　{text(reshoot)}</p>' if reshoot else ""
    return (
        f'<div class="comparison"><h3>{heading}</h3><div class="compare-grid">{"".join(cards)}</div>'
        f'<p><b>观众看到的变化</b>　{text(comparison["viewer_effect"])}</p>{reshoot_line}</div>'
    )


def render_curve(beats: list[dict], total: float) -> str:
    width, height, left, right, top, bottom = 1180, 250, 24, 22, 30, 48
    usable_w, usable_h = width - left - right, height - top - bottom
    y_map = {"pull": top + usable_h * .16, "steady": top + usable_h * .52, "risk": top + usable_h * .86}
    points: list[str] = []
    nodes: list[str] = []
    for beat in beats:
        start = float(beat.get("start", 0)); end = float(beat.get("end", start))
        x1 = left + usable_w * (start / total); x2 = left + usable_w * (end / total)
        signal = str(beat.get("signal", "steady")); y = y_map.get(signal, y_map["steady"])
        points.extend((f"{x1:.1f},{y:.1f}", f"{x2:.1f},{y:.1f}"))
        color = PALETTE.get(signal, PALETTE["steady"])
        reason = f"{timestamp(start)}–{timestamp(end)}｜{beat.get('label','')}｜{beat.get('reason','')}｜处理：{beat.get('action','')}"
        node = ""
        if signal != "steady":
            node = f'<circle class="curve-node {signal}" cx="{x1:.1f}" cy="{y:.1f}" r="6"><title>{text(reason)}</title></circle>'
        nodes.append(
            f'<g class="curve-beat" data-time="{start}" role="button" tabindex="0" aria-label="跳到原片 {text(reason)}">'
            f'<title>{text(reason)}</title>'
            f'<line x1="{x1:.1f}" x2="{x2:.1f}" y1="{y:.1f}" y2="{y:.1f}" stroke="{color}" stroke-width="5" stroke-linecap="round"/>'
            f'<line x1="{x1:.1f}" x2="{x2:.1f}" y1="{y:.1f}" y2="{y:.1f}" stroke="transparent" stroke-width="28" stroke-linecap="round" pointer-events="stroke"/>{node}</g>'
        )
    guide = "".join(f'<line x1="{left}" x2="{width-right}" y1="{y}" y2="{y}" class="guide"/>' for y in y_map.values())
    label_html = (
        f'<text x="{left}" y="{top-10}" class="axis-label">继续看的理由更强</text>'
        f'<text x="{left}" y="{height-12}" class="axis-label">继续看的理由变弱</text>'
    )
    return f'<svg class="curve" viewBox="0 0 {width} {height}" role="img" aria-label="观看动力判断曲线">{guide}{label_html}{"".join(nodes)}</svg>'


def render_segments(segments: list[dict], total: float) -> str:
    blocks: list[str] = []
    for index, segment in enumerate(segments):
        start, end = float(segment.get("start", 0)), float(segment.get("end", 0))
        width = max(1.6, (end - start) / total * 100)
        color = segment.get("color") or SEGMENT_COLORS[index % len(SEGMENT_COLORS)]
        title = f"{timestamp(start)}–{timestamp(end)}｜{segment.get('label','')}｜{segment.get('task','')}｜{segment.get('status','')}"
        blocks.append(f'<button class="segment" style="width:{width:.3f}%;background:{text(color)}" data-time="{start}" title="{text(title)}"><span>{text(segment.get("label", ""))}</span></button>')
    return "".join(blocks)


def render_v40_sections(plan: dict, root: Path, timeline: str, issues: list[str]) -> str:
    profile = plan.get("type_profile", {}) or {}
    overall = plan.get("overall_assessment", {}) or {}
    concept = plan["concept_review"]
    standards = profile.get("diagnostic_standard", []) or []
    standards_line = f'<p class="section-lede"><b>本次按这些观看标准核对：</b>{text("；".join(str(item) for item in standards))}</p>' if standards else ""
    status_names = {"working": "成立", "change": "需调整"}
    dimension_names = {"theme": "主题与主线", "opening": "开头", "attention": "继续看的理由", "rhythm": "节奏推进"}
    concept_cards = []
    for item in concept["checks"]:
        start = float(item["start"])
        status = str(item["status"])
        concept_cards.append(f'''<article class="diagnosis-card {text(status)}">
          <div class="card-top"><h3>{text(dimension_names.get(item["dimension"], item["dimension"]))}</h3><span class="review-status">{text(status_names.get(status, status))}</span></div>
          <button type="button" class="time-link" data-time="{start}">{timestamp(start)}–{timestamp(item["end"])} · 回看</button>
          <p><b>判断：</b>{text(item["judgment"])}</p><p><b>原片依据：</b>{text(item["evidence"])}</p><p><b>处理：</b>{text(item["action"])}</p></article>''')

    music = plan["music_recommendations"]
    emotion_cards = []
    for item in music.get("emotional_map", []):
        emotion_cards.append(f'''<article class="emotion-card"><button type="button" class="time-link" data-time="{float(item["start"])}">{timestamp(item["start"])}–{timestamp(item["end"])} · 原片参考</button>
          <h3>{text(item["emotion"])}</h3><p>{text(item["arrangement"])}</p></article>''')
    keyword_chips = "".join(f'<span class="keyword-chip">{text(item)}</span>' for item in music.get("search_keywords", []))
    track_cards = []
    for index, item in enumerate(music.get("tracks", []), 1):
        url = text(item.get("url"))
        link_label = text(item.get("url_label", "打开曲目/曲库页面试听"))
        track_cards.append(f'''<article class="track-card"><div class="track-head"><span class="track-number">{index:02d}</span><div><h3>{text(item["title"])}</h3><p>{text(item["creator"])} · {text(item["library"])}</p></div></div>
          <p>{text(item["fit"])}</p><p><b>建议试听位置：</b>{text(item["suggested_section"])}</p><p><b>页面授权说明：</b>{text(item["license_scope"])}</p>
          <a class="track-link" href="{url}" target="_blank" rel="noopener noreferrer">{link_label} ↗</a></article>''')
    if music.get("lookup_status") == "unavailable":
        tracks_block = f'<p class="section-lede fallback-note">{text(music.get("fallback_note"))}</p>'
    else:
        tracks_block = f'<div class="track-grid">{"".join(track_cards)}</div>'

    group_cards = []
    for index, group in enumerate(plan["shot_groups"], 1):
        shot_rows = []
        for shot in group["shots"]:
            thumb = card_image(shot.get("frame"), str(shot["visual"]), shot["start"], root) if shot.get("frame") else ""
            state = {"keep": "保留", "change": "调整", "check": "待核对"}.get(shot["status"], "")
            shot_rows.append(f'''<div class="shot-row"><div class="shot-copy">
              <button type="button" class="time-link" data-time="{float(shot["start"])}">{timestamp(shot["start"])}–{timestamp(shot["end"])}</button>
              <span class="shot-state">{state}</span><b>{text(shot["visual"])}</b>
              <p>任务：{text(shot["function"])}</p><p>判断：{text(shot["reason"])}</p><p>处理：{text(shot["action"])}</p></div>{thumb}</div>''')
        group_cards.append(f'''<article class="group-card"><div class="group-heading"><span class="group-number">{index:02d}</span><div>
          <button type="button" class="time-link" data-time="{float(group["start"])}">{timestamp(group["start"])}–{timestamp(group["end"])} · 回看</button>
          <h3>{text(group["title"])}</h3><p>这一组的任务：{text(group["task"])}</p></div></div>
          <p><b>看片判断：</b>{text(group["diagnosis"])}</p><p><b>先怎么改：</b>{text(group["action"])}</p>
          <details class="shot-details"><summary>展开这组的 {len(group["shots"])} 个镜头</summary>{''.join(shot_rows)}</details></article>''')

    strength_cards = []
    for item in plan["strengths"]:
        thumb = card_image(item.get("frame"), str(item["visual"]), item["start"], root) if item.get("frame") else ""
        strength_cards.append(f'''<article class="strength-card"><button type="button" class="time-link" data-time="{float(item["start"])}">{timestamp(item["start"])}–{timestamp(item["end"])} · 回看</button>
          <h3>{text(item["visual"])}</h3><p><b>为什么值得留：</b>{text(item["viewer_value"])}</p><p><b>重剪时保护：</b>{text(item["preserve"])}</p>{thumb}</article>''')

    plan_steps = []
    inserts_by_step: dict[int, list[dict]] = {}
    for insert in plan["edit_plan"].get("optional_inserts", []):
        inserts_by_step.setdefault(int(insert["after_step"]), []).append(insert)
    for index, step in enumerate(plan["edit_plan"]["steps"], 1):
        step_thumb = card_image(step.get("frame"), str(step["visual"]), float(step.get("frame_time", step.get("source_start", 0))), root) if step.get("frame") and step.get("material_status") == "existing" else ""
        source_time = (f'<button type="button" class="time-link" data-time="{float(step["source_start"])}">原片 {timestamp(step["source_start"])}–{timestamp(step["source_end"])} · 回看</button>') if step.get("source_start") is not None else '<span class="review-status">素材待确认</span>'
        condition = f'<p><b>使用条件：</b>{text(step.get("condition"))}</p>' if step.get("material_status") == "conditional" else ""
        plan_steps.append(f'''<li class="edit-step"><div class="step-top"><b>{index:02d}　{text(step["purpose"])}</b>{source_time}</div>
          <p><b>用什么画面：</b>{text(step["visual"])}</p><p><b>画面怎么剪：</b>{text(step["edit"])}</p>
          <p><b>配乐建议：</b>{text(step["music"])}</p>{condition}{step_thumb}</li>''')
        for insert in inserts_by_step.get(index, []):
            sketch = image_data(insert.get("sketch"), root)
            sketch_html = f'<figure class="frame"><img src="{sketch}" alt="可选补拍示意草图" loading="lazy"><figcaption>示意草图 · 原片中没有此镜头</figcaption></figure>' if sketch else '<p class="missing">草图待补，暂不作为可执行补拍建议</p>'
            plan_steps.append(f'''<li class="edit-step optional-insert"><div class="step-top"><b>可选补拍／生成 · 新镜头示意</b><span class="review-status">非原片素材</span></div>
              {sketch_html}<p><b>建议拍什么：</b>{text(insert["visual"])}</p><p><b>为什么需要：</b>{text(insert["reason"])}</p>
              <p><b>镜头设计：</b>{text(insert["shot_design"])}</p><p><b>建议使用时长：</b>{text(insert.get("duration"))} 秒</p>
              <p><b>怎样接前后镜：</b>{text(insert["connection"])}</p><p><b>不补拍时：</b>{text(insert["fallback"])}</p></li>''')

    issue_details = f'<div class="issues-list"><h3>核心问题定位与改法</h3>{"".join(issues)}</div>' if issues else ""
    return f'''
      <section class="panel v40-section" id="concept-review"><div class="section-title"><h2>一｜片型与整片观看逻辑</h2><small>先看这类片要怎样留住观众</small></div>
        <p class="section-lede"><b>内容类型：</b>{text(profile.get("primary_type"))}　<b>制作方式：</b>{text(profile.get("production_mode", "待确认"))}　<b>观众来获得：</b>{text(profile.get("viewing_contract"))}</p>
        {standards_line}<p class="section-verdict">{text(concept["summary"])}</p><div class="concept-grid">{"".join(concept_cards)}</div></section>
      <section class="panel v40-section" id="music-recommendations"><div class="section-title"><h2>二｜配乐建议</h2><small>从类型与情绪走向出发</small></div>
        <p class="section-verdict">{text(music["overall_direction"])}</p><div class="emotion-grid">{"".join(emotion_cards)}</div>
        <h3>曲库搜索词</h3><div class="keyword-list">{keyword_chips}</div>
        <h3>建议试听的音乐</h3>{tracks_block}</section>
      <section class="panel v40-section" id="shot-review"><div class="section-title"><h2>三｜镜头顺序与镜头组</h2><small>沿原片时间线逐组看</small></div>
        <div class="review-controls"><button type="button" id="chooseVideo">选择原片视频</button><span>选择一次后，点击时间、曲线或截图即可跳回原片。</span></div>
        {timeline}<div class="group-list">{"".join(group_cards)}</div>{issue_details}</section>
      <section class="panel v40-section" id="edit-plan"><div class="section-title"><h2>四｜综合评价与完整重剪指导</h2><small>先看优点和第一刀，再照新顺序剪</small></div>
        <p class="section-verdict">{text(overall.get("summary") or plan["edit_plan"]["goal"])}</p>
        <h3>值得保留</h3><div class="strength-grid">{"".join(strength_cards)}</div>
        <h3>重剪顺序</h3><ol class="edit-steps">{"".join(plan_steps)}</ol>
        <p class="coverage-note">{text(plan["edit_plan"]["coverage_note"])}</p></section>
      <section class="panel boundary"><h2>说明</h2><p>配乐建议根据短片类型、画面与情绪走向提出，不代表对原片音乐、对白、音效或混音的诊断。曲目授权以曲目页面显示范围为准。观看路径是定性画面判断，不代表平台数据。</p></section>'''

def build(plan: dict, root: Path) -> str:
    total = duration(plan)
    title = str(plan.get("report_title") or "秋拾·短片诊断")
    overall = plan.get("overall_assessment", {})
    strengths = overall.get("what_is_working", []) or []
    beats = plan.get("viewing_path", {}).get("beats", []) or []
    segments = plan.get("segments", []) or []
    filmstrip = plan.get("filmstrip") or [beat for beat in beats if beat.get("frame")]
    if len(filmstrip) > 24:
        step = max(1, len(filmstrip) // 24)
        filmstrip = filmstrip[::step][:24]
    strip = "".join(card_image(item.get("frame"), str(item.get("label", "关键帧")), item.get("start", 0), root) for item in filmstrip)
    risk_points = [item for item in beats if item.get("signal") == "risk"]
    pull_points = [item for item in beats if item.get("signal") == "pull"]
    key_points = "".join(f'<button class="point {text(item.get("signal"))}" data-time="{item.get("start", 0)}"><b>{timestamp(item.get("start", 0))}</b><span>{text(item.get("label"))}</span><small>{text(item.get("reason"))}</small></button>' for item in risk_points + pull_points)
    issue_html: list[str] = []
    for number, issue in enumerate(plan.get("issues", []), 1):
        method = issue.get("qiushi_method", {}) or {}
        frames = "".join(card_image(moment.get("frame"), str(moment.get("label", "画面证据")), moment.get("time", 0), root) for moment in (issue.get("evidence_moments") or []))
        comparison = render_cut_comparison(issue.get("cut_comparison"), root)
        issue_html.append(f'''<article class="issue" id="{text(issue.get("id", f"issue-{number}"))}">
          <button type="button" class="issue-kicker" data-time="{float(issue.get("start", 0))}">{number:02d}　{timestamp(issue.get("start", 0))}–{timestamp(issue.get("end", 0))} · 点击回看</button>
          <h2>{text(issue.get("headline"))}</h2>{comparison}{f'<div class="evidence-grid">{frames}</div>' if frames else ""}
          <div class="issue-copy"><div><h3>原片证据</h3><p>{text(issue.get("evidence"))}</p></div><div><h3>第一轮怎么改</h3><p>{text(issue.get("action"))}</p></div></div>
          <details class="method"><summary>为什么这样改</summary><p><b>秋拾判断｜{text(method.get("name"))}</b>　{text(method.get("rule"))}<br><span>为什么用在这里：{text(method.get("why_here"))}</span></p></details>
        </article>''')
    quick_actions = "".join(f'<li>{render_time_links(item)}</li>' for item in plan.get("quick_actions", []) or [])
    intent = plan.get("creator_intent", {})
    source_name = Path(str(plan.get("source_video", "原片"))).name
    timeline = (f'<div class="legend"><span><i style="background:var(--risk)"></i>观看风险</span>'
                f'<span><i style="background:var(--pull)"></i>有效拉回</span>'
                f'<span><i style="background:var(--steady)"></i>任务稳定推进</span></div>'
                f'{render_curve(beats, total)}<div class="filmstrip">{strip}</div>'
                f'<div style="overflow-x:auto"><div class="segments">{render_segments(segments, total)}</div></div>'
                f'<div class="points">{key_points}</div>')
    # Kept only for the legacy V3.3 section template below. V4.0 renders
    # its own four sections, but the legacy template is assembled eagerly.
    deep_modules = ""
    legacy_sections = f'''
      <section class="panel"><div class="section-title"><h2>先照这几步改</h2><small>按顺序处理，具体画面见下方问题卡</small></div><ol class="actions">{quick_actions}</ol></section>
      <div class="issue-intro"><h2>具体看这几处</h2><p>每处都标出原片时间、画面和第一轮改法；点击有时间的画面对照可回看原片。</p></div>
      {''.join(issue_html)}
      <details class="more-review"><summary>展开完整看片依据与分析</summary>
      <section class="panel"><div class="section-title"><h2>观看路径与问题分布</h2><small>观众在哪里缺少继续看的理由，又被什么拉回</small></div><div class="review-controls"><button type="button" id="chooseVideo">选择原片视频</button><span>选一次后，点击曲线、截图或时间卡片，就能跳到原片对应位置。</span></div><div class="legend"><span><i style="background:var(--risk)"></i>观看风险</span><span><i style="background:var(--pull)"></i>有效拉回</span><span><i style="background:var(--steady)"></i>任务稳定推进</span></div>{render_curve(beats, total)}<div class="filmstrip">{strip}</div><div style="overflow-x:auto"><div class="segments">{render_segments(segments, total)}</div></div><div class="points">{key_points}</div></section>
      <section class="panel"><div class="section-title"><h2>创作目标</h2><small>置信度：{text(intent.get("confidence", "待确认"))}</small></div><p>{text(intent.get("summary"))}</p></section>
      {deep_modules}
      <section class="panel boundary"><h2>这张地图的边界</h2><p>曲线依据用户原片的镜头、信息、人物变化和段落任务做出定性看片判断，不是平台后台的完播率、跳出率或用户数据。内部案例仅用于理解方法，所有结论仍以这条用户原片的时间点和截图为准。</p></section>
      </details>
    '''
    main_sections = (render_v40_sections(plan, root, timeline, issue_html)
                     if str(plan.get("report_version", "")) == "4.0" else legacy_sections)
    legacy_hero_summary = f'''<div class="summary"><div><h3>第一刀先从这里下</h3><p>{text(overall.get("first_priority"))}</p></div><div><details class="strengths"><summary>已经成立的地方（{len(strengths)}点）</summary><ul>{''.join(f'<li>{text(item)}</li>' for item in strengths) or '<li>待确认</li>'}</ul></details></div></div>'''
    hero_summary = (f'<div class="summary v40-hero-summary"><div><h3>第一刀先从这里下</h3>'
                    f'<p>{text(overall.get("first_priority"))}</p></div></div>'
                    if str(plan.get("report_version", "")) == "4.0" else legacy_hero_summary)
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{text(title)}</title>
    <style>
      :root{{--ink:{PALETTE["ink"]};--paper:{PALETTE["paper"]};--muted:{PALETTE["muted"]};--line:{PALETTE["line"]};--amber:{PALETTE["amber"]};--risk:{PALETTE["risk"]};--pull:{PALETTE["pull"]};--steady:{PALETTE["steady"]}}} *{{box-sizing:border-box}} body{{margin:0;background:#08111b;color:var(--paper);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.65}} .shell{{max-width:1440px;margin:auto;padding:28px}} .hero,.panel,.issue{{background:var(--ink);border:1px solid var(--line);border-radius:22px;padding:clamp(22px,4vw,54px);margin-bottom:18px}} .brand{{color:var(--amber);font-size:14px;font-weight:800;letter-spacing:.08em}} h1{{font-size:clamp(32px,5vw,66px);line-height:1.12;margin:18px 0}} h2{{font-size:clamp(24px,3vw,38px);line-height:1.25;margin:7px 0 18px}} h3{{font-size:15px;color:var(--muted);margin:0 0 8px}} p{{margin:0 0 12px}} .meta{{display:flex;gap:12px 36px;flex-wrap:wrap;color:var(--muted);font-size:14px}} .verdict{{font-size:clamp(20px,2.5vw,31px);max-width:920px;margin:36px 0 20px;line-height:1.45}} .summary{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:24px}} .summary>div{{background:#132333;border-radius:14px;padding:18px}} .summary ul{{padding-left:20px;margin:0}} .section-title{{display:flex;gap:12px;align-items:baseline;margin-bottom:8px}} .section-title small{{color:var(--muted)}} .legend{{display:flex;gap:10px 22px;flex-wrap:wrap;color:var(--muted);font-size:14px;margin:16px 0}} .legend i{{display:inline-block;width:10px;height:10px;border-radius:99px;margin-right:7px}} .curve{{width:100%;display:block;margin:10px 0 0;background:#0a1420;border-radius:12px}} .guide{{stroke:#243342;stroke-width:1}} .axis-label{{fill:#8390a0;font-size:15px}} .curve-node.risk{{fill:var(--risk);stroke:#542a30;stroke-width:4}} .curve-node.pull{{fill:var(--pull);stroke:#40572c;stroke-width:4}} .filmstrip{{display:flex;gap:6px;overflow-x:auto;padding:12px 0 2px}} .filmstrip .frame{{flex:0 0 112px}} .segments{{display:flex;gap:4px;margin-top:12px;min-width:650px}} .segment{{border:0;border-radius:5px;min-height:42px;color:#fff;font-weight:800;overflow:hidden;cursor:pointer;padding:0 8px;white-space:nowrap}} .segment span{{font-size:12px}} .frame{{margin:0;border-radius:10px;overflow:hidden;background:#182534;min-width:0}} .frame img{{display:block;width:100%;height:auto;max-height:320px;object-fit:contain;background:#08111b}} .frame figcaption{{font-size:12px;padding:7px 8px;color:var(--muted);line-height:1.35}} .frame figcaption b{{color:var(--paper)}} .missing{{display:grid;place-items:center;min-height:100px;color:var(--muted)}} .points{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin-top:24px}} .point{{text-align:left;background:#142231;border:1px solid var(--line);color:var(--paper);border-radius:12px;padding:14px;cursor:pointer}} .point b{{display:block;color:var(--amber)}} .point small{{display:block;color:var(--muted);margin-top:4px;line-height:1.45}} .point.risk{{border-left:5px solid var(--risk)}} .point.pull{{border-left:5px solid var(--pull)}} .issue-kicker{{color:var(--amber);font-weight:800;font-size:14px}} .evidence-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:18px 0}} .issue-copy{{display:grid;grid-template-columns:1fr 1fr;gap:28px;border-top:1px solid var(--line);padding-top:18px}} .method{{background:#142231;border-radius:12px;padding:15px;margin-top:18px;color:#d9e0e7}} .method span{{color:var(--muted);font-size:14px}} .actions{{columns:2;gap:42px;padding-left:22px}} .actions li{{margin-bottom:12px}} .boundary{{color:var(--muted);font-size:14px}} .player{{display:none;position:fixed;right:18px;bottom:18px;width:min(380px,calc(100vw - 36px));z-index:9;background:#0e1926;border:1px solid var(--line);border-radius:16px;padding:12px}} .player video{{width:100%;border-radius:9px}} .player label{{display:block;font-size:13px;color:var(--muted);margin-bottom:8px}} .source{{font-size:13px;color:var(--muted)}} @media(max-width:680px){{.shell{{padding:12px}}.hero,.panel,.issue{{padding:22px 18px;border-radius:16px}}.summary,.issue-copy{{grid-template-columns:1fr}}.actions{{columns:1}}.filmstrip .frame{{flex-basis:96px}}}}
      .deep-grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}} .deep-grid>div,.option-card,.check-group{{background:#132333;border:1px solid var(--line);border-radius:14px;padding:16px}} .deep-grid p,.option-card p,.check-group ul{{margin:0;color:#d9e0e7;font-size:14px}} .table-scroll{{overflow-x:auto}} .deep-table{{width:100%;border-collapse:collapse;min-width:720px}} .deep-table th,.deep-table td{{border-bottom:1px solid var(--line);padding:12px;text-align:left;vertical-align:top;font-size:14px}} .deep-table th{{color:var(--muted);font-weight:600}} .option-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}} .option-card h3{{color:var(--paper);font-size:18px}} .check-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}} .check-group ul{{padding-left:18px}} .check-group li{{margin-bottom:7px}} @media(max-width:680px){{.deep-grid{{grid-template-columns:1fr}}}}
      .comparison{{margin:18px 0 24px}} .compare-grid{{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px}} .compare-frame{{display:flex;flex-direction:column;min-width:0;background:#142231;color:var(--paper);border:1px solid var(--line);border-radius:12px;padding:0;overflow:hidden;text-align:left;font:inherit;cursor:pointer}} .compare-frame img{{display:block;width:100%;height:clamp(130px,24vw,310px);object-fit:contain;background:#08111b}} .compare-frame span{{padding:9px 12px}} .compare-frame:focus-visible{{outline:2px solid var(--amber)}} @media(max-width:680px){{.compare-grid{{grid-template-columns:1fr}}.compare-frame img{{height:220px}}}}
      .fact-grid{{display:grid;grid-template-columns:1.05fr 1.4fr 1fr;gap:12px}} .fact-grid>div,.type-grid>div,.standards,.fact-note{{background:#132333;border:1px solid var(--line);border-radius:14px;padding:17px}} .fact-grid ol,.type-grid ul,.standards ul,.fact-note ul{{margin:0;padding-left:21px}} .fact-grid li,.type-grid li,.standards li{{margin-bottom:7px}} .type-grid{{display:grid;grid-template-columns:.8fr .9fr 1.2fr 1.35fr;gap:12px}} .type-big{{font-size:22px;font-weight:850;color:var(--amber)}} .standards{{margin-top:12px}} .fact-note{{margin-top:12px;color:var(--muted)}} .formal-table td:first-child{{width:145px}} .formal-table td:nth-child(2){{width:100px}} .status{{display:inline-block;border-radius:99px;padding:3px 9px;font-size:12px;font-weight:800;background:#273546;color:#dce5ed}} .status.observed{{background:#314c35;color:#c8eaa5}} .status.unavailable{{background:#503e2a;color:#ffd69b}} .formal-finding{{display:grid;grid-template-columns:88px minmax(130px,.8fr) minmax(180px,1.5fr) minmax(180px,1.2fr);gap:10px;padding:8px 0;border-bottom:1px dashed #314154;align-items:start}} .formal-finding:last-child{{border-bottom:0}} .formal-finding span{{color:#d9e0e7}} .formal-finding em{{color:var(--muted);font-style:normal}} .time-link{{border:0;border-radius:7px;background:#24384d;color:var(--amber);padding:4px 7px;cursor:pointer;font-weight:800}} .empty-finding{{color:var(--muted)}}
      @media(max-width:900px){{.fact-grid,.type-grid{{grid-template-columns:1fr 1fr}}.formal-finding{{grid-template-columns:90px 1fr}}}} @media(max-width:680px){{.deep-grid,.fact-grid,.type-grid{{grid-template-columns:1fr}}.formal-finding{{grid-template-columns:1fr}}}}
      .inline-time{{border:0;border-bottom:1px solid currentColor;background:none;color:var(--amber);padding:0 1px;font:inherit;font-weight:800;cursor:pointer}} .inline-time:focus-visible,.issue-kicker:focus-visible{{outline:2px solid var(--amber)}} button.issue-kicker{{display:inline-block;border:0;background:none;padding:0;color:var(--amber);font:inherit;font-size:14px;font-weight:800;cursor:pointer;text-align:left}}
      .curve-beat{{cursor:pointer}} .curve-beat:focus-visible{{outline:none}} .curve-beat:focus-visible>line:first-of-type{{stroke-width:9}} .review-controls{{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:14px 0;color:var(--muted);font-size:14px}} .review-controls button{{border:0;border-radius:9px;background:var(--amber);color:#0d1724;padding:9px 14px;font-weight:800;cursor:pointer}} #closePlayer{{float:right;border:0;background:none;color:var(--paper);font:inherit;cursor:pointer}} @media(max-width:680px){{.review-controls{{align-items:flex-start;flex-direction:column}}}}
      .frame-link{{display:block;min-width:0;width:100%;padding:0;border:0;background:none;color:inherit;text-align:left;cursor:pointer;font:inherit}} .frame-link:focus-visible{{outline:2px solid var(--amber);outline-offset:2px}} .filmstrip .frame-link{{flex:0 0 112px}} .filmstrip .frame-link .frame{{height:100%}} @media(max-width:680px){{.filmstrip .frame-link{{flex-basis:96px}}}}
      h1{{font-size:clamp(28px,4vw,54px)}} .strengths summary{{cursor:pointer;color:var(--paper);font-weight:800}} .strengths ul{{margin-top:14px}}
      .more-review{{background:var(--ink);border:1px solid var(--line);border-radius:22px;padding:20px;margin-bottom:18px}} .more-review>summary{{cursor:pointer;font-size:20px;font-weight:800;color:var(--paper)}} .more-review>.panel{{margin-top:18px}} .method summary{{cursor:pointer;font-weight:700;color:var(--paper)}} .method p{{margin:12px 0 0}} .issue-intro{{margin:28px 0 14px}} .issue-intro h2{{margin-bottom:4px}} .issue-intro p{{color:var(--muted)}}
      .v33-hero-summary{{grid-template-columns:1fr}}
      .v40-section{{scroll-margin-top:18px}} .section-lede{{color:var(--muted);font-size:15px}} .section-verdict{{font-size:clamp(19px,2vw,25px);line-height:1.5;margin:14px 0 20px;max-width:960px}} .concept-grid,.strength-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}} .diagnosis-card,.group-card,.strength-card,.edit-step{{background:#132333;border:1px solid var(--line);border-radius:14px;padding:18px}} .diagnosis-card.change{{border-left:4px solid var(--risk)}} .diagnosis-card.working,.strength-card{{border-left:4px solid var(--pull)}} .diagnosis-card.unverified{{border-left:4px solid var(--steady)}} .optional-insert{{border:1px dashed var(--amber);background:#1d2934}} .diagnosis-card h3,.group-card h3,.strength-card h3,.edit-plan h3{{font-size:19px;color:var(--paper);margin:4px 0 8px}} .diagnosis-card p,.group-card p,.strength-card p,.edit-step p{{margin:8px 0;color:#d9e0e7}} .card-top,.step-top{{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap}} .review-status,.shot-state{{color:var(--amber);font-size:13px;font-weight:800}} .group-list{{display:grid;gap:12px;margin-top:24px}} .group-heading{{display:flex;gap:12px;align-items:flex-start}} .group-number{{font-size:26px;color:var(--amber);font-weight:850}} .shot-details,.evidence-details{{margin-top:14px}} .shot-details>summary,.evidence-details>summary{{cursor:pointer;color:var(--amber);font-weight:800}} .shot-row{{display:grid;grid-template-columns:minmax(0,1fr) minmax(140px,220px);gap:12px;align-items:start;border-top:1px solid var(--line);padding:14px 0}} .shot-row:first-of-type{{margin-top:12px}} .shot-copy>b{{display:block;margin:6px 0}} .shot-copy p{{font-size:14px;margin:4px 0}} .shot-row .frame-link{{max-width:220px}} .shot-row .frame img{{height:auto;object-fit:contain}} .strength-card .frame-link{{max-width:300px;margin-top:10px}} .edit-steps{{display:grid;gap:12px;list-style:none;margin:0;padding:0}} .coverage-note{{color:var(--muted);margin-top:20px}} .emotion-grid,.track-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin:14px 0 24px}} .emotion-card,.track-card{{background:#132333;border:1px solid var(--line);border-radius:14px;padding:16px}} .track-head{{display:flex;gap:12px;align-items:flex-start}} .track-number{{font-size:20px;color:var(--amber);font-weight:900}} .track-card h3,.emotion-card h3{{color:var(--paper);font-size:18px;margin:4px 0}} .track-card p,.emotion-card p{{font-size:14px;color:#d9e0e7;margin:8px 0}} .track-link{{display:inline-block;margin-top:8px;color:var(--amber);font-weight:800}} .keyword-list{{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 22px}} .keyword-chip{{background:#24384d;color:#e8dfce;border:1px solid var(--line);border-radius:18px;padding:6px 11px;font-size:14px}} .fallback-note{{background:#132333;padding:16px;border-radius:12px}} @media(max-width:680px){{.concept-grid,.strength-grid,.shot-row{{grid-template-columns:1fr}} .shot-row .frame-link{{max-width:none}}}}
    </style></head><body><main class="shell">
      <section class="hero"><div class="brand">秋拾·短片诊断</div><h1>{text(title)}</h1><div class="meta"><span>原片：{text(source_name)}</span><span>看片依据：用户原片 + 秋拾剪辑方法</span><span>性质：定性观看判断</span></div><p class="verdict">{text(overall.get("one_sentence"))}</p>{hero_summary}</section>
      {main_sections}
    </main><aside class="player" id="player"><button type="button" id="closePlayer" aria-label="收起视频播放器">收起</button><label>点击地图时间点可跳到原片；换视频请重新选择</label><input id="sourcePicker" type="file" accept="video/*"><video id="sourceVideo" controls></video></aside>''' + '''
    <script>
      const player=document.getElementById('player'),picker=document.getElementById('sourcePicker'),video=document.getElementById('sourceVideo');
      document.getElementById('chooseVideo').addEventListener('click',()=>picker.click());
      document.getElementById('closePlayer').addEventListener('click',()=>{ player.style.display='none'; video.pause(); });
      let sourceReady=false;
      let pendingTime=null;
      function showTime(time){
        video.currentTime=time;
        video.play().catch(()=>{});
        player.style.display='block';
      }
      function jumpFromElement(el){
        const time=Number(el.dataset.time)||0;
        if(!sourceReady){ pendingTime=time; player.style.display='block'; picker.click(); return; }
        showTime(time);
      }
      document.querySelectorAll('[data-time]').forEach(el=>{
        el.addEventListener('click',()=>jumpFromElement(el));
        if(el.getAttribute('role')==='button') el.addEventListener('keydown',event=>{
          if(event.key==='Enter'||event.key===' '){ event.preventDefault(); jumpFromElement(el); }
        });
      });
      video.addEventListener('loadedmetadata',()=>{
        sourceReady=true;
        if(pendingTime!==null){ showTime(pendingTime); pendingTime=null; }
      });
      let sourceUrl=null;
      picker.addEventListener('change',()=>{
        const file=picker.files&&picker.files[0];
        if(file){
          sourceReady=false;
          if(sourceUrl) URL.revokeObjectURL(sourceUrl);
          sourceUrl=URL.createObjectURL(file);
          video.src=sourceUrl;
          player.style.display='block';
        }
      });
    </script></body></html>'''


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a standalone Qiushi whole-film viewing map.")
    parser.add_argument("plan"); parser.add_argument("--evidence-dir", required=True); parser.add_argument("--output", required=True)
    args = parser.parse_args()
    plan_path = Path(args.plan).expanduser().resolve(); root = Path(args.evidence_dir).expanduser().resolve(); output = Path(args.output).expanduser().resolve()
    plan = validate(plan_path, root); output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(build(plan, root), encoding="utf-8")
    print(f"VIEWING MAP: {output}")


if __name__ == "__main__": main()
