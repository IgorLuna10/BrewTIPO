"""PyAV video probing, strided decoding, and JPEG frame extraction."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import av
import av.error
import numpy as np
from numpy.typing import NDArray
from PIL import Image

RGBFrame = NDArray[np.uint8]


@dataclass(frozen=True)
class VideoProbeInfo:
    """Probed metadata for an uploaded brew video."""

    fps: float
    width: int
    height: int
    duration_s: float
    frame_count: int
    has_audio: bool


@dataclass
class DecodedVideo:
    """Sampled RGB frames and timing metadata ready for tracking."""

    frames: list[RGBFrame]
    frame_indices: list[int]
    timestamps_s: list[float]
    source_fps: float
    analysis_fps: float
    width: int
    height: int
    has_audio: bool


def _scaled_dimensions(w: int, h: int, max_long_side: int) -> tuple[int, int]:
    long_side = max(w, h)
    if long_side <= max_long_side:
        return max(2, w // 2 * 2), max(2, h // 2 * 2)
    scale = max_long_side / float(long_side)
    new_w = max(2, int(round(w * scale)) // 2 * 2)
    new_h = max(2, int(round(h * scale)) // 2 * 2)
    return new_w, new_h


def _resize_max_long_side(image: Image.Image, max_long_side: int) -> Image.Image:
    w, h = image.size
    long_side = max(w, h)
    if long_side <= max_long_side:
        return image
    new_w, new_h = _scaled_dimensions(w, h, max_long_side)
    return image.resize((new_w, new_h), Image.Resampling.BILINEAR)


def probe_video(video_path: Path) -> VideoProbeInfo:
    """Inspect video dimensions, FPS, duration, and audio presence using PyAV."""
    with av.open(str(video_path)) as container:
        if not container.streams.video:
            raise ValueError(f"Video file contains no video stream: {video_path}")
        vstream: Any = container.streams.video[0]
        avg_rate = vstream.average_rate or vstream.guessed_rate
        fps = float(avg_rate) if avg_rate else 30.0
        width = int(vstream.width)
        height = int(vstream.height)
        has_audio = len(container.streams.audio) > 0

        if container.duration is not None:
            duration_s = float(container.duration) / float(av.time_base)
        elif vstream.duration is not None and vstream.time_base is not None:
            duration_s = float(vstream.duration * vstream.time_base)
        else:
            duration_s = 0.0

        frame_count = int(vstream.frames or 0)
        if frame_count == 0 and duration_s > 0:
            frame_count = int(round(duration_s * fps))

        return VideoProbeInfo(
            fps=fps,
            width=width,
            height=height,
            duration_s=duration_s,
            frame_count=frame_count,
            has_audio=has_audio,
        )


def decode_sampled_frames(
    video_path: Path,
    *,
    analysis_fps: float = 10.0,
    max_long_side: int = 960,
    max_duration_s: float = 900.0,
    max_frames: int = 3600,
    progress_cb: Any | None = None,
) -> DecodedVideo:
    """Decode video frames sampled at ``analysis_fps`` and resized to ``<= max_long_side``.

    When ``info.duration_s * analysis_fps`` exceeds ``max_frames``, the sampling rate is
    automatically lowered so the entire brew is covered evenly within the RAM budget.
    """
    if analysis_fps <= 0.0:
        raise ValueError(f"analysis_fps must be positive, got {analysis_fps}")
    if max_frames < 1:
        raise ValueError(f"max_frames must be >= 1, got {max_frames}")

    info = probe_video(video_path)
    if info.duration_s > max_duration_s:
        raise ValueError(
            f"Video duration {info.duration_s:.1f}s exceeds maximum {max_duration_s:.0f}s"
        )

    effective_fps = float(analysis_fps)
    if info.duration_s > 0.0 and (info.duration_s * effective_fps) > max_frames:
        effective_fps = max(0.1, float(max_frames) / info.duration_s)

    step_s = 1.0 / effective_fps
    next_sample_t = 0.0
    last_reported_pct = -1

    frames: list[RGBFrame] = []
    frame_indices: list[int] = []
    timestamps_s: list[float] = []

    with av.open(str(video_path)) as container:
        vstream: Any = container.streams.video[0]
        # Keep decoder single-threaded to avoid multi-frame 4K decode buffer spikes on 512 MB hosts.
        vstream.thread_count = 1
        time_base = float(vstream.time_base) if vstream.time_base else (1.0 / info.fps)
        target_w, target_h = _scaled_dimensions(info.width, info.height, max_long_side)

        for raw_idx, frame in enumerate(container.decode(video=0)):
            if frame.pts is not None:
                t_s = float(frame.pts) * time_base
            else:
                t_s = raw_idx / info.fps

            if t_s + 1e-6 < next_sample_t:
                continue

            # Downscale directly in C (libswscale) without allocating a full-res PIL image.
            frame_w, frame_h = int(frame.width), int(frame.height)
            if frame_w != info.width or frame_h != info.height:
                out_w, out_h = _scaled_dimensions(frame_w, frame_h, max_long_side)
            else:
                out_w, out_h = target_w, target_h
            arr = np.ascontiguousarray(
                frame.to_ndarray(width=out_w, height=out_h, format="rgb24"),
                dtype=np.uint8,
            )
            frames.append(arr)
            frame_indices.append(len(frames) - 1)
            timestamps_s.append(round(t_s, 3))
            if progress_cb is not None and info.duration_s > 0.0:
                frac = min(1.0, max(0.0, t_s / info.duration_s))
                pct = int(frac * 10)
                if pct > last_reported_pct:
                    last_reported_pct = pct
                    progress_cb(frac)
            if len(frames) >= max_frames:
                break
            while next_sample_t <= t_s + 1e-6:
                next_sample_t += step_s

    if not frames:
        raise ValueError(f"Decoded 0 video frames from {video_path}")

    out_h, out_w = int(frames[0].shape[0]), int(frames[0].shape[1])
    return DecodedVideo(
        frames=frames,
        frame_indices=frame_indices,
        timestamps_s=timestamps_s,
        source_fps=info.fps,
        analysis_fps=round(effective_fps, 4),
        width=out_w,
        height=out_h,
        has_audio=info.has_audio,
    )


def extract_jpeg_frame(video_path: Path, t_s: float, *, max_long_side: int = 1280) -> bytes:
    """Decode the nearest frame at timestamp ``t_s`` seconds and return JPEG bytes."""
    target_t = max(0.0, float(t_s))
    with av.open(str(video_path)) as container:
        if not container.streams.video:
            raise ValueError(f"No video stream in {video_path}")
        vstream: Any = container.streams.video[0]
        avg_rate = vstream.average_rate or vstream.guessed_rate
        fps = float(avg_rate) if avg_rate else 30.0
        time_base = float(vstream.time_base) if vstream.time_base else (1.0 / fps)

        if target_t > 0.5:
            try:
                container.seek(int(target_t * av.time_base), any_frame=False, backward=True)
            except av.error.FFmpegError:
                pass

        chosen: Image.Image | None = None
        for idx, frame in enumerate(container.decode(video=0)):
            pts_s = float(frame.pts) * time_base if frame.pts is not None else (idx / fps)
            chosen = frame.to_image()
            if pts_s + (0.5 / fps) >= target_t:
                break

        if chosen is None:
            raise ValueError(f"Could not decode frame at t={t_s}s from {video_path}")

        chosen = _resize_max_long_side(chosen, max_long_side).convert("RGB")
        buf = io.BytesIO()
        chosen.save(buf, format="JPEG", quality=88)
        return buf.getvalue()
