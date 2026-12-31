#!/usr/bin/env python3
"""Prepare deterministic video evidence for short-form video review.

Uses ffmpeg and ffprobe on PATH when present, or the bundled imageio-ffmpeg
binary and metadata reader. Produces video metadata, evenly sampled frames, and scene-change frames.
It never extracts audio or modifies the source video.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path


def fail(message: str, hint: str | None = None, code: int = 2) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    if hint:
        print(f"HINT: {hint}", file=sys.stderr)
    raise SystemExit(code)


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip().splitlines()
        summary = detail[-1] if detail else "unknown ffmpeg error"
        fail(f"Video processing failed: {summary}")


def format_timestamp(seconds: float) -> str:
    milliseconds = int(round(max(0.0, seconds) * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}-{minutes:02d}-{secs:02d}.{millis:03d}"


def probe_video(ffprobe: str, source: Path) -> dict:
    result = run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(source),
        ]
    )
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        fail("ffprobe returned invalid JSON.")


def probe_video_imageio(source: Path) -> dict:
    """Read basic metadata when FFmpeg is available but ffprobe is not."""
    try:
        import imageio_ffmpeg
        reader = imageio_ffmpeg.read_frames(str(source))
        try:
            info = next(reader)
        finally:
            reader.close()
    except Exception as exc:
        fail(f"Cannot read video metadata with imageio-ffmpeg: {exc}")
    width, height = info.get("source_size", (0, 0))
    streams = [{
        "codec_type": "video",
        "codec_name": info.get("codec"),
        "width": width,
        "height": height,
        "fps": info.get("fps"),
    }]
    return {"format": {"duration": info.get("duration", 0)}, "streams": streams}


def extract_interval_frames(
    ffmpeg: str, source: Path, output: Path, duration: float, max_frames: int
) -> list[dict]:
    output.mkdir(parents=True, exist_ok=True)
    if duration <= 0:
        timestamps = [0.0]
    else:
        count = min(max_frames, max(2, math.ceil(duration / 3.0) + 1))
        timestamps = [duration * index / (count - 1) for index in range(count)]

    frames: list[dict] = []
    for index, timestamp in enumerate(timestamps, start=1):
        safe_timestamp = min(timestamp, max(0.0, duration - 0.05)) if duration else 0.0
        filename = f"{index:03d}_{format_timestamp(safe_timestamp)}.jpg"
        destination = output / filename
        run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{safe_timestamp:.3f}",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                "-y",
                str(destination),
            ]
        )
        frames.append({"time_seconds": round(safe_timestamp, 3), "file": str(destination)})
    return frames


def extract_scene_frames(
    ffmpeg: str, source: Path, output: Path, threshold: float
) -> list[dict]:
    output.mkdir(parents=True, exist_ok=True)
    pattern = output / "scene-%03d.jpg"
    command = [
        ffmpeg,
        "-hide_banner",
        "-i",
        str(source),
        "-vf",
        f"select='gt(scene,{threshold})',showinfo",
        "-fps_mode",
        "vfr",
        "-q:v",
        "2",
        "-y",
        str(pattern),
    ]
    try:
        result = subprocess.run(
            command,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()
        summary = detail[-1] if detail else "unknown scene detection error"
        fail(f"Scene detection failed: {summary}")

    timestamps = [float(value) for value in re.findall(r"pts_time:([0-9.]+)", result.stderr)]
    files = sorted(output.glob("scene-*.jpg"))
    frames: list[dict] = []
    for index, file_path in enumerate(files):
        timestamp = timestamps[index] if index < len(timestamps) else 0.0
        renamed = output / f"{index + 1:03d}_{format_timestamp(timestamp)}.jpg"
        file_path.rename(renamed)
        frames.append({"time_seconds": round(timestamp, 3), "file": str(renamed)})
    return frames


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare frames and metadata for short-video diagnosis."
    )
    parser.add_argument("video", help="Path to the source video")
    parser.add_argument("--output", help="Output directory; defaults to <video>_review")
    parser.add_argument(
        "--max-frames", type=int, default=24, help="Maximum interval frames (default: 24)"
    )
    parser.add_argument(
        "--scene-threshold",
        type=float,
        default=0.32,
        help="FFmpeg scene threshold (default: 0.32)",
    )
    args = parser.parse_args()

    source = Path(args.video).expanduser().resolve()
    if not source.is_file():
        fail(f"Video not found: {source}", "Check the path and quote paths that contain spaces.")
    if args.max_frames < 2 or args.max_frames > 100:
        fail("--max-frames must be between 2 and 100.")
    if not 0.0 < args.scene_threshold < 1.0:
        fail("--scene-threshold must be between 0 and 1.")

    output = (
        Path(args.output).expanduser().resolve()
        if args.output
        else source.with_name(f"{source.stem}_review")
    )

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg:
        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass
    if not ffmpeg:
        swift = shutil.which("swift")
        macos_fallback = Path(__file__).with_name("prepare_video_review_macos.swift")
        if sys.platform == "darwin" and swift and macos_fallback.is_file():
            command = [
                swift,
                str(macos_fallback),
                str(source),
                str(output),
                str(args.max_frames),
            ]
            try:
                completed = subprocess.run(command, check=True, text=True)
            except subprocess.CalledProcessError:
                fail(
                    "The macOS native video fallback failed.",
                    "Open the original video directly or install FFmpeg and retry.",
                )
            raise SystemExit(completed.returncode)
        fail(
            "ffmpeg and ffprobe are required but were not found on PATH.",
            "Install FFmpeg, or use the bundled macOS fallback on a Mac.",
        )

    output.mkdir(parents=True, exist_ok=True)

    metadata = probe_video(ffprobe, source) if ffprobe else probe_video_imageio(source)
    try:
        duration = float(metadata.get("format", {}).get("duration", 0.0))
    except (TypeError, ValueError):
        duration = 0.0

    interval_frames = extract_interval_frames(
        ffmpeg, source, output / "interval", duration, args.max_frames
    )
    scene_frames = extract_scene_frames(
        ffmpeg, source, output / "scenes", args.scene_threshold
    )


    manifest = {
        "source": str(source),
        "duration_seconds": round(duration, 3),
        "interval_frames": interval_frames,
        "scene_frames": scene_frames,
        "limitations": [
            "Interval frames summarize the timeline but do not prove motion continuity.",
            "Scene detection can miss subtle cuts or treat flashes as cuts.",
            "Review visual evidence against the original video; this helper does not inspect audio.",
        ],
    }

    (output / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print("PREPARE VIDEO REVIEW: SUCCESS")
    print(f"Source: {source}")
    print(f"Duration: {duration:.3f}s")
    print(f"Interval frames: {len(interval_frames)}")
    print(f"Scene frames: {len(scene_frames)}")
    print(f"Output: {output}")


if __name__ == "__main__":
    main()
