from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from core.utils import logger
from services.browser import shared_browser_pump
from services.runtime.workload_coordinator import WorkloadCancelled, workload_slot


VALID_PRESETS = (
    "veryfast",
    "faster",
    "fast",
    "medium",
    "slow",
    "slower",
    "veryslow",
)
# YouTube re-encodes everything it receives, so a slow, high-quality encode only costs minutes and disk space:
# on a 163 s video "slow/16" took 3.5x as long and gave twice the file of "veryfast/21".
DEFAULT_PRESET = "veryfast"
DEFAULT_CRF = 21
# A conversion is stopped after this long, so a damaged file cannot hold the only FFmpeg slot for good.
FFMPEG_TIMEOUT_SECONDS = 45 * 60


class YouTubeShortsConversionError(RuntimeError):
    pass


def _resolve_ffmpeg() -> str:
    for candidate in (shutil.which("ffmpeg"), "C:/ffmpeg/bin/ffmpeg.exe"):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise YouTubeShortsConversionError(
        "FFmpeg was not found in PATH or at C:/ffmpeg/bin/ffmpeg.exe."
    )


def _validated_settings(preset: str, crf: int) -> tuple[str, int]:
    preset = str(preset or DEFAULT_PRESET).strip().lower()
    if preset not in VALID_PRESETS:
        raise YouTubeShortsConversionError(f"Invalid FFmpeg preset: {preset}")
    try:
        crf = int(crf)
    except (TypeError, ValueError) as exc:
        raise YouTubeShortsConversionError(f"Invalid CRF value: {crf}") from exc
    if not 0 <= crf <= 51:
        raise YouTubeShortsConversionError("CRF must be between 0 and 51.")
    return preset, crf


def make_output_path(input_path: str | Path) -> Path:
    source = Path(input_path).resolve()
    candidate = source.with_name(f"{source.stem}_youtube_shorts.mp4")
    index = 2
    while candidate.exists():
        candidate = source.with_name(f"{source.stem}_youtube_shorts_{index}.mp4")
        index += 1
    return candidate


def _probe_video(source: Path) -> dict:
    """The first video stream and the audio codec of ``source``; empty when ffprobe cannot tell."""
    ffprobe = shutil.which("ffprobe") or "C:/ffmpeg/bin/ffprobe.exe"
    try:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(source)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
        answer = json.loads(result.stdout or "{}")
        streams = answer.get("streams") or []
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    if video is None:
        return {}
    audio = next((item for item in streams if item.get("codec_type") == "audio"), {})
    rotation = (video.get("tags") or {}).get("rotate") or next(
        (item.get("rotation") for item in video.get("side_data_list") or () if item.get("rotation")), 0
    )
    duration = (answer.get("format") or {}).get("duration") or video.get("duration") or 0
    return {**video, "duration": duration, "audio_codec": str(audio.get("codec_name") or ""), "rotation": int(float(rotation or 0))}


def _is_nine_by_sixteen(info: dict) -> bool:
    width, height = int(info.get("width") or 0), int(info.get("height") or 0)
    square_pixels = str(info.get("sample_aspect_ratio") or "1:1") in {"1:1", "0:1", "N/A"}
    return bool(width and height) and square_pixels and not info.get("rotation") and abs(width * 16 - height * 9) <= height * 0.1


SHORTS_MAX_SECONDS = 180


def youtube_type_for(input_path: str | Path, chosen: str) -> str:
    """"shorts" or "regular" for this file. YouTube files a video by its shape and length, not by what the person
    picked: upright or square up to 3 minutes is a Short, anything longer never is. ``chosen`` only settles a short
    landscape video, which can be converted to 9:16 or kept as it is."""
    info = _probe_video(Path(input_path))
    width, height = int(info.get("width") or 0), int(info.get("height") or 0)
    if not width or not height:
        return chosen
    if info.get("rotation") and int(info["rotation"]) % 180:
        width, height = height, width
    try:
        seconds = float(info.get("duration") or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds > SHORTS_MAX_SECONDS + 0.5:
        return "regular"
    return "shorts" if height >= width else chosen


def already_shorts_ready(input_path: str | Path) -> bool:
    """True when the file can go to YouTube as it is: upright 9:16, at least 1080 wide, H.264 + AAC.

    Converting such a file only re-encodes the same picture, which costs about as long as the video lasts.
    """
    source = Path(input_path)
    if source.suffix.lower() not in {".mp4", ".m4v", ".mov"}:
        return False
    info = _probe_video(source)
    return (
        _is_nine_by_sixteen(info)
        and int(info.get("width") or 0) >= 1080
        and info.get("codec_name") == "h264"
        and info.get("pix_fmt") in {"yuv420p", "yuvj420p"}
        and info.get("audio_codec") in {"aac", ""}
    )


# A 9:16 source covers the whole frame, so there is no background to draw.
SCALE_FILTER = "[0:v]scale=1080:1920,setsar=1,format=yuv420p[v]"
# The background is blurred at a quarter of the size and scaled up: it looks the same and costs far less.
BLUR_FILTER = (
    "[0:v]split=2[bgsrc][fgsrc];"
    "[bgsrc]scale=270:480:force_original_aspect_ratio=increase,"
    "crop=270:480,"
    "boxblur=luma_radius=8:luma_power=2:chroma_radius=8:chroma_power=2,"
    "scale=1080:1920[bg];"
    "[fgsrc]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
    "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[v]"
)


def _run_ffmpeg(command: list[str], cancel_event) -> tuple[int, str]:
    """Run FFmpeg, stopping it when the job is cancelled or it runs past the timeout."""
    process = subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        # Below-normal priority and no console window, so the conversion never starves the browser automation.
        creationflags=(0x00004000 | 0x08000000) if sys.platform == "win32" else 0,
    )
    deadline = time.monotonic() + FFMPEG_TIMEOUT_SECONDS
    try:
        while True:
            try:
                _stdout, stderr = process.communicate(timeout=1)
                return process.returncode, stderr or ""
            except subprocess.TimeoutExpired:
                pass
            if cancel_event is not None and cancel_event.is_set():
                raise WorkloadCancelled("Đã hủy khi đang chuyển đổi video.")
            shared_browser_pump.raise_if_cancelled()
            if time.monotonic() >= deadline:
                raise YouTubeShortsConversionError(
                    f"FFmpeg did not finish within {FFMPEG_TIMEOUT_SECONDS // 60} minutes."
                )
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def convert_to_youtube_shorts(
    input_path: str | Path,
    *,
    preset: str = DEFAULT_PRESET,
    crf: int = DEFAULT_CRF,
    output_path: str | Path | None = None,
    profile_id: str = "",
    video_id: str = "",
    priority: int = 100,
    cancel_event=None,
) -> Path:
    """Convert a video to 1080x1920 with a blurred 9:16 background."""
    source = Path(input_path).resolve()
    if not source.is_file():
        raise YouTubeShortsConversionError(f"Source video was not found: {source}")

    preset, crf = _validated_settings(preset, crf)
    target = Path(output_path).resolve() if output_path else make_output_path(source)
    target.parent.mkdir(parents=True, exist_ok=True)

    filter_graph = SCALE_FILTER if _is_nine_by_sixteen(_probe_video(source)) else BLUR_FILTER
    command = [
        _resolve_ffmpeg(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-filter_complex",
        filter_graph,
        "-map",
        "[v]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        # Half the cores: the browsers that are publishing at the same time need CPU to answer their pages.
        "-threads",
        str(max(1, (os.cpu_count() or 2) // 2)),
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(target),
    ]

    logger.info(
        "[YouTube Shorts] Starting 9:16 conversion: %s -> %s (preset=%s, crf=%s)",
        source,
        target,
        preset,
        crf,
    )
    try:
        with workload_slot(
            "ffmpeg",
            profile_id=profile_id,
            video_id=video_id or source.stem,
            platform="youtube",
            priority=priority,
            cancel_event=cancel_event,
        ):
            returncode, stderr = _run_ffmpeg(command, cancel_event)
    except OSError as exc:
        raise YouTubeShortsConversionError(f"Could not run FFmpeg: {exc}") from exc
    except BaseException:
        target.unlink(missing_ok=True)
        raise

    if returncode != 0 or not target.is_file() or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        detail = (stderr or "FFmpeg did not create an output file.").strip()
        raise YouTubeShortsConversionError(f"Video conversion failed: {detail}")

    logger.info("[YouTube Shorts] Chuyển đổi video 9:16 hoàn tất: %s", target)
    return target
