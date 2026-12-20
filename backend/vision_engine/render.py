"""H.264 overlay video renderer and COCO RLE serialization."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw
from pycocotools import mask as mask_utils

from tipo import BoolMask

from .decoder import RGBFrame

_PALETTE: tuple[tuple[int, int, int], ...] = (
    (54, 121, 189),  # TIPO blue
    (31, 143, 31),  # ok green
    (184, 98, 0),  # warn amber
    (194, 38, 46),  # red
    (94, 60, 153),  # violet
    (21, 132, 132),  # teal
    (120, 72, 42),  # espresso brown
)


def encode_masks_rle(
    per_frame_masks: Mapping[int, Mapping[int, BoolMask]],
) -> dict[str, dict[str, dict[str, object]]]:
    """Encode per-frame binary masks into COCO RLE JSON structure."""
    encoded: dict[str, dict[str, dict[str, object]]] = {}
    for frame_idx in sorted(per_frame_masks):
        frame_dict: dict[str, dict[str, object]] = {}
        for oid, mask in sorted(per_frame_masks[frame_idx].items()):
            rle = mask_utils.encode(np.asfortranarray(mask.astype(np.uint8)))
            counts = rle["counts"]
            counts_str = counts.decode("ascii") if isinstance(counts, bytes) else str(counts)
            frame_dict[str(oid)] = {
                "counts": counts_str,
                "size": [int(rle["size"][0]), int(rle["size"][1])],
            }
        encoded[str(frame_idx)] = frame_dict
    return encoded


def draw_mask_overlay(
    frame: RGBFrame,
    masks: Mapping[int, BoolMask],
    names: Mapping[int, str],
    *,
    alpha: float = 0.36,
) -> RGBFrame:
    """Blend translucent segmentation masks and crisp labels onto an RGB frame."""
    if not masks:
        return np.ascontiguousarray(frame, dtype=np.uint8)

    canvas = frame.copy()
    alpha_i = int(round(alpha * 256))
    inv_alpha_i = 256 - alpha_i
    drawn_boxes: list[tuple[int, int, str, tuple[int, int, int]]] = []
    for oid, mask in sorted(masks.items()):
        if not np.any(mask):
            continue
        color_tuple = _PALETTE[oid % len(_PALETTE)]
        color = np.array(color_tuple, dtype=np.uint16)
        blended = (canvas[mask].astype(np.uint16) * inv_alpha_i + color * alpha_i) >> 8
        canvas[mask] = blended.astype(np.uint8)
        ys, xs = np.where(mask)
        if len(xs) > 0:
            x0, y0 = int(xs.min()), max(0, int(ys.min()) - 14)
            label = f"#{oid} {names.get(oid, '')}".strip()
            drawn_boxes.append((x0, y0, label, color_tuple))

    if not drawn_boxes:
        return canvas

    img = Image.fromarray(canvas)
    draw = ImageDraw.Draw(img)
    for x0, y0, label, color_tuple in drawn_boxes:
        draw.rectangle([x0, y0, x0 + len(label) * 7 + 8, y0 + 14], fill=color_tuple)
        draw.text((x0 + 4, y0 + 2), label, fill=(255, 255, 255))

    return np.asarray(img, dtype=np.uint8)


def _render_with_pyav(
    frames: Sequence[RGBFrame],
    per_frame_masks: Mapping[int, Mapping[int, BoolMask]],
    per_frame_names: Mapping[int, Mapping[int, str]],
    output_path: Path,
    *,
    even_w: int,
    even_h: int,
    fps: float,
    progress_cb: Any | None = None,
) -> Path:
    from fractions import Fraction

    import av

    codec = "libx264" if "libx264" in av.codecs_available else "mpeg4"
    fps_frac = Fraction(max(0.25, float(fps))).limit_denominator(1000)
    container_opts = {"movflags": "+faststart"} if codec == "libx264" else {}
    total = len(frames)
    report_step = max(1, total // 5)

    with av.open(str(output_path), mode="w", options=container_opts) as container:
        stream: Any = container.add_stream(codec, rate=fps_frac)
        stream.width = even_w
        stream.height = even_h
        stream.pix_fmt = "yuv420p"
        if codec == "libx264":
            stream.options = {
                "preset": "ultrafast",
                "tune": "zerolatency",
                "crf": "28",
                "threads": "1",
            }
        for idx, frame in enumerate(frames):
            overlaid = draw_mask_overlay(
                frame,
                per_frame_masks.get(idx, {}),
                per_frame_names.get(idx, {}),
            )
            av_frame = av.VideoFrame.from_ndarray(
                np.ascontiguousarray(overlaid[:even_h, :even_w, :3]), format="rgb24"
            )
            for packet in stream.encode(av_frame):
                container.mux(packet)
            if progress_cb is not None and (idx % report_step == 0 or idx == total - 1):
                progress_cb((idx + 1) / total)
        for packet in stream.encode():
            container.mux(packet)
    return output_path


def render_overlay_video(
    frames: Sequence[RGBFrame],
    per_frame_masks: Mapping[int, Mapping[int, BoolMask]],
    per_frame_names: Mapping[int, Mapping[int, str]],
    output_path: Path,
    *,
    fps: float = 10.0,
    progress_cb: Any | None = None,
) -> Path:
    """Render an H.264 MP4 overlay video without audio for browser playback."""
    if not frames:
        raise ValueError("Cannot render overlay video from empty frame list")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    h, w = int(frames[0].shape[0]), int(frames[0].shape[1])
    even_w = w if w % 2 == 0 else w - 1
    even_h = h if h % 2 == 0 else h - 1

    # Prefer in-process PyAV libx264 (no subprocess fork overhead, minimal RAM on 512 MB hosts).
    try:
        import av

        if "libx264" in av.codecs_available:
            return _render_with_pyav(
                frames,
                per_frame_masks,
                per_frame_names,
                output_path,
                even_w=even_w,
                even_h=even_h,
                fps=fps,
                progress_cb=progress_cb,
            )
    except Exception:
        pass

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{even_w}x{even_h}",
            "-r",
            f"{fps:.3f}",
            "-i",
            "-",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-crf",
            "28",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        total = len(frames)
        report_step = max(1, total // 5)
        with tempfile.TemporaryFile() as stderr_file:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=stderr_file,
            )
            assert proc.stdin is not None
            try:
                for idx, frame in enumerate(frames):
                    overlaid = draw_mask_overlay(
                        frame,
                        per_frame_masks.get(idx, {}),
                        per_frame_names.get(idx, {}),
                    )
                    cropped = np.ascontiguousarray(overlaid[:even_h, :even_w, :3])
                    proc.stdin.write(cropped.tobytes())
                    if progress_cb is not None and (idx % report_step == 0 or idx == total - 1):
                        progress_cb((idx + 1) / total)
            except BrokenPipeError:
                pass
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass

            try:
                code = proc.wait(timeout=120)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.wait()
                raise RuntimeError("ffmpeg overlay render timed out after 120s") from exc

            stderr_file.seek(0)
            stderr = stderr_file.read().decode("utf-8", errors="replace")
            if code != 0:
                raise RuntimeError(f"ffmpeg overlay render failed ({code}): {stderr}")
        return output_path

    return _render_with_pyav(
        frames,
        per_frame_masks,
        per_frame_names,
        output_path,
        even_w=even_w,
        even_h=even_h,
        fps=fps,
        progress_cb=progress_cb,
    )
