"""Deterministic brew method extraction from state graph and object masks (no LLM)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from schema.brew_graph import (
    BrewSetup,
    BrewStateGraph,
    DetectedEquipmentItem,
    DripperType,
    EquipmentCategory,
    MeasurementTag,
    TransformationType,
)
from tipo import BoolMask

from .scale_ocr import ScaleTelemetryRow


@dataclass(frozen=True)
class PourEventFact:
    """Single detected pour interval where kettle overlaps above-rim dripper zone."""

    index: int
    start_s: float
    end_s: float
    duration_s: float
    water_added_g: float | None = None
    cumulative_g: float | None = None
    avg_flow_gs: float | None = None
    tag: MeasurementTag = MeasurementTag.MEASURED


@dataclass(frozen=True)
class ValveEventFact:
    """Hario Switch valve transition extracted from graph state attributes."""

    t_s: float
    state: Literal["open", "closed"]
    tag: MeasurementTag = MeasurementTag.MEASURED


@dataclass(frozen=True)
class BrewMethodFacts:
    """All deterministic, measurable facts extracted from video tracks and state graph."""

    pour_events: list[PourEventFact] = field(default_factory=list)
    pour_events_tag: MeasurementTag = MeasurementTag.UNKNOWN

    bloom_start_s: float | None = None
    bloom_end_s: float | None = None
    bloom_duration_s: float | None = None
    bloom_tag: MeasurementTag = MeasurementTag.UNKNOWN

    pour_count: int | None = None
    pour_count_tag: MeasurementTag = MeasurementTag.UNKNOWN

    pour_style: Literal["pulse", "continuous", "unknown"] = "unknown"
    pour_style_tag: MeasurementTag = MeasurementTag.UNKNOWN

    drawdown_end_s: float | None = None
    drawdown_end_tag: MeasurementTag = MeasurementTag.UNKNOWN

    total_brew_time_s: float | None = None
    total_brew_time_tag: MeasurementTag = MeasurementTag.UNKNOWN

    is_switch: bool = False
    valve_events: list[ValveEventFact] = field(default_factory=list)
    valve_tag: MeasurementTag = MeasurementTag.UNKNOWN

    has_scale: bool = False
    total_water_g: float | None = None
    bloom_water_g: float | None = None
    avg_flow_gs: float | None = None
    weight_tag: MeasurementTag = MeasurementTag.UNKNOWN
    telemetry_source: str | None = None


def _is_kettle_name(name: str) -> bool:
    return "kettle" in name.lower()


def _is_dripper_name(name: str) -> bool:
    lower = name.lower()
    return any(tok in lower for tok in ("dripper", "origami", "v60", "switch", "filter"))


def _is_stream_name(name: str) -> bool:
    return "stream" in name.lower()


def _above_rim_zone(dripper_mask: BoolMask) -> tuple[int, int, int, int] | None:
    ys, xs = np.where(dripper_mask)
    if len(ys) == 0:
        return None
    y_min, y_max = int(ys.min()), int(ys.max())
    x_min, x_max = int(xs.min()), int(xs.max())
    h, w = int(dripper_mask.shape[0]), int(dripper_mask.shape[1])

    drip_h = max(1, y_max - y_min + 1)
    drip_w = max(1, x_max - x_min + 1)

    zone_y0 = max(0, y_min - max(10, int(0.65 * drip_h)))
    zone_y1 = min(h, y_min + max(6, int(0.35 * drip_h)))
    zone_x0 = max(0, x_min - int(0.25 * drip_w))
    zone_x1 = min(w, x_max + int(0.25 * drip_w) + 1)
    return zone_y0, zone_y1, zone_x0, zone_x1


def _mask_iou(a: BoolMask, b: BoolMask) -> float:
    inter = int(np.count_nonzero(a & b))
    if inter == 0:
        return 0.0
    union = int(np.count_nonzero(a | b))
    return inter / max(1, union)


def _stationary_kettle_oids(
    frame_indices: Sequence[int],
    per_frame_masks: dict[int, dict[int, BoolMask]],
    per_frame_names: dict[int, dict[int, str]],
) -> set[int]:
    """Identify kettle sub-tracks that stay fixed in place (e.g. electric kettle base)."""
    kettle_frames_by_oid: dict[int, list[BoolMask]] = {}
    for f_idx in frame_indices:
        names = per_frame_names.get(f_idx, {})
        for oid, mask in per_frame_masks[f_idx].items():
            if _is_kettle_name(names.get(oid, "")) and np.any(mask):
                kettle_frames_by_oid.setdefault(oid, []).append(mask)

    # Only filter stationary sub-tracks when multiple kettle tracks exist (e.g. kettle + base)
    # so short stationary synthetic test fixtures remain unaffected.
    if len(kettle_frames_by_oid) < 2:
        return set()

    stationary: set[int] = set()
    for oid, masks in kettle_frames_by_oid.items():
        if len(masks) < 5:
            continue
        ref = masks[0]
        stable = sum(1 for m in masks[1:] if _mask_iou(ref, m) >= 0.70)
        if stable / (len(masks) - 1) >= 0.80:
            stationary.add(oid)
    # Never drop every kettle track
    if len(stationary) >= len(kettle_frames_by_oid):
        return set()
    return stationary


def _kettle_over_dripper(kettle_mask: BoolMask, dripper_mask: BoolMask) -> bool:
    zone = _above_rim_zone(dripper_mask)
    if zone is None:
        return False
    y0, y1, x0, x1 = zone
    if y1 <= y0 or x1 <= x0:
        return False
    overlap_px = int(np.count_nonzero(kettle_mask[y0:y1, x0:x1]))
    direct_px = int(np.count_nonzero(kettle_mask & dripper_mask))
    best_px = max(overlap_px, direct_px)
    kettle_px = int(np.count_nonzero(kettle_mask))
    if kettle_px == 0:
        return False
    return best_px > 0 and (best_px >= 4 or (best_px / kettle_px) >= 0.005)


def _weight_at_time(rows: Sequence[ScaleTelemetryRow], t_s: float) -> float | None:
    if not rows:
        return None
    best = min(rows, key=lambda r: abs(r.t_s - t_s))
    if abs(best.t_s - t_s) <= 2.0:
        return best.weight_g
    return None


def extract_brew_method(
    *,
    per_frame_masks: dict[int, dict[int, BoolMask]],
    per_frame_names: dict[int, dict[int, str]],
    timestamps_s: Sequence[float],
    state_graph: BrewStateGraph,
    setup: BrewSetup | None = None,
    detected_equipment: Sequence[DetectedEquipmentItem] = (),
    telemetry_rows: Sequence[ScaleTelemetryRow] = (),
    min_pour_duration_s: float = 1.0,
) -> BrewMethodFacts:
    """Compute strictly measurable brew method facts from masks and state graph."""
    frame_indices = sorted(per_frame_masks.keys())
    if not frame_indices or not timestamps_s:
        return BrewMethodFacts()

    def _ts(f_idx: int) -> float:
        if 0 <= f_idx < len(timestamps_s):
            return float(timestamps_s[f_idx])
        return round(f_idx * 0.1, 3)

    kettle_seen = False
    dripper_seen = False
    stream_seen = False
    has_scale = any(
        item.category == EquipmentCategory.SCALE and item.label != "unknown"
        for item in detected_equipment
    )

    stationary_kettles = _stationary_kettle_oids(frame_indices, per_frame_masks, per_frame_names)
    # Identify kettle resting footprint on frame 0 when kettle starts resting off the dripper.
    resting_kettle_ref: BoolMask | None = None
    first_masks = per_frame_masks.get(frame_indices[0], {})
    first_names = per_frame_names.get(frame_indices[0], {})
    first_kettles = [
        m
        for oid, m in first_masks.items()
        if oid not in stationary_kettles and _is_kettle_name(first_names.get(oid, "")) and np.any(m)
    ]
    first_drippers = [
        m
        for oid, m in first_masks.items()
        if _is_dripper_name(first_names.get(oid, "")) and np.any(m)
    ]
    if first_kettles and first_drippers:
        k0 = np.logical_or.reduce(first_kettles)
        d0 = np.logical_or.reduce(first_drippers)
        # Treat frame 0 as a resting kettle base ONLY if the kettle starts off the dripper
        # interior AND actually moves away from that resting spot later in the brew.
        if int(np.count_nonzero(k0 & d0)) == 0 and len(frame_indices) >= 10:
            moved_later = False
            for f_idx in frame_indices[1:]:
                f_names = per_frame_names.get(f_idx, {})
                f_kettles = [
                    m
                    for oid, m in per_frame_masks[f_idx].items()
                    if oid not in stationary_kettles
                    and _is_kettle_name(f_names.get(oid, ""))
                    and np.any(m)
                ]
                if f_kettles and _mask_iou(np.logical_or.reduce(f_kettles), k0) < 0.50:
                    moved_later = True
                    break
            if moved_later:
                resting_kettle_ref = k0

    pouring_frames: list[int] = []
    dripper_present_frames: list[int] = []
    stream_present_frames: list[int] = []

    for f_idx in frame_indices:
        masks = per_frame_masks[f_idx]
        names = per_frame_names.get(f_idx, {})

        kettle_masks = [
            m
            for oid, m in masks.items()
            if oid not in stationary_kettles and _is_kettle_name(names.get(oid, "")) and np.any(m)
        ]
        dripper_masks = [
            m for oid, m in masks.items() if _is_dripper_name(names.get(oid, "")) and np.any(m)
        ]
        stream_masks = [
            m for oid, m in masks.items() if _is_stream_name(names.get(oid, "")) and np.any(m)
        ]

        if kettle_masks:
            kettle_seen = True
        if dripper_masks:
            dripper_seen = True
            dripper_present_frames.append(f_idx)
        if stream_masks:
            stream_seen = True
            stream_present_frames.append(f_idx)

        if kettle_masks and dripper_masks:
            kettle_union = np.logical_or.reduce(kettle_masks)
            dripper_union = np.logical_or.reduce(dripper_masks)
            is_resting = (
                resting_kettle_ref is not None
                and _mask_iou(kettle_union, resting_kettle_ref) >= 0.70
                and int(np.count_nonzero(kettle_union & dripper_union)) == 0
            )
            if not is_resting and _kettle_over_dripper(kettle_union, dripper_union):
                pouring_frames.append(f_idx)

    # Group pouring frames allowing small tracker flicker gaps (scaled to frame cadence).
    dts = [
        _ts(frame_indices[i + 1]) - _ts(frame_indices[i])
        for i in range(len(frame_indices) - 1)
        if _ts(frame_indices[i + 1]) > _ts(frame_indices[i])
    ]
    median_dt = float(np.median(dts)) if dts else 0.1
    max_gap_s = max(0.35, median_dt * 1.6)

    pour_events: list[PourEventFact] = []
    if kettle_seen and dripper_seen and pouring_frames:
        runs: list[tuple[int, int]] = []
        run_start = pouring_frames[0]
        run_end = pouring_frames[0]
        for f_idx in pouring_frames[1:]:
            if _ts(f_idx) - _ts(run_end) <= max_gap_s:
                run_end = f_idx
            else:
                runs.append((run_start, run_end))
                run_start = f_idx
                run_end = f_idx
        runs.append((run_start, run_end))

        for start_f, end_f in runs:
            start_s = round(_ts(start_f), 2)
            # Extend end to next frame boundary if contiguous so duration includes final frame span.
            next_idx = end_f + 1
            end_s = round(_ts(next_idx) if next_idx < len(timestamps_s) else _ts(end_f), 2)
            duration_s = round(max(0.0, end_s - start_s), 2)
            if duration_s > min_pour_duration_s:
                start_w = _weight_at_time(telemetry_rows, start_s)
                end_w = _weight_at_time(telemetry_rows, end_s)
                added_g = (
                    round(max(0.0, end_w - start_w), 1)
                    if (start_w is not None and end_w is not None)
                    else None
                )
                flow_gs = (
                    round(added_g / duration_s, 2)
                    if (added_g is not None and duration_s > 0.0)
                    else None
                )
                pour_events.append(
                    PourEventFact(
                        index=len(pour_events) + 1,
                        start_s=start_s,
                        end_s=end_s,
                        duration_s=duration_s,
                        water_added_g=added_g,
                        cumulative_g=end_w,
                        avg_flow_gs=flow_gs,
                        tag=MeasurementTag.MEASURED,
                    )
                )

    pours_measurable = kettle_seen and dripper_seen
    pour_events_tag = MeasurementTag.MEASURED if pours_measurable else MeasurementTag.UNKNOWN
    pour_count = len(pour_events) if pours_measurable else None
    pour_count_tag = MeasurementTag.MEASURED if pours_measurable else MeasurementTag.UNKNOWN

    if pours_measurable and len(pour_events) >= 2:
        pour_style: Literal["pulse", "continuous", "unknown"] = "pulse"
        pour_style_tag = MeasurementTag.MEASURED
    elif pours_measurable and len(pour_events) == 1:
        pour_style = "continuous"
        pour_style_tag = MeasurementTag.MEASURED
    else:
        pour_style = "unknown"
        pour_style_tag = MeasurementTag.UNKNOWN

    # Bloom: first pour plus the wait before the second pour.
    bloom_start_s: float | None = None
    bloom_end_s: float | None = None
    bloom_duration_s: float | None = None
    bloom_tag = MeasurementTag.UNKNOWN
    if len(pour_events) >= 2:
        bloom_start_s = pour_events[0].start_s
        bloom_end_s = pour_events[1].start_s
        bloom_duration_s = round(max(0.0, bloom_end_s - bloom_start_s), 2)
        bloom_tag = MeasurementTag.MEASURED

    # Drawdown end:
    # 1) stream stops after last pour -> measured
    # 2) last frame before dripper removed / disassembled -> estimated
    # 3) otherwise unknown
    drawdown_end_s: float | None = None
    drawdown_end_tag = MeasurementTag.UNKNOWN
    last_pour_end = pour_events[-1].end_s if pour_events else 0.0

    if stream_seen and stream_present_frames:
        post_pour_stream = [f for f in stream_present_frames if _ts(f) >= last_pour_end]
        if post_pour_stream:
            last_stream_f = post_pour_stream[-1]
            if last_stream_f < frame_indices[-1]:
                drawdown_end_s = round(_ts(last_stream_f), 2)
                drawdown_end_tag = MeasurementTag.MEASURED

    if drawdown_end_s is None and dripper_present_frames:
        last_dripper_f = dripper_present_frames[-1]
        disassembly_dripper = [
            ev
            for ev in state_graph.transformations
            if ev.type == TransformationType.DISASSEMBLY and ev.t_s >= last_pour_end
        ]
        if last_dripper_f < frame_indices[-1]:
            drawdown_end_s = round(_ts(last_dripper_f), 2)
            drawdown_end_tag = MeasurementTag.ESTIMATED
        elif disassembly_dripper:
            drawdown_end_s = round(disassembly_dripper[-1].t_s, 2)
            drawdown_end_tag = MeasurementTag.ESTIMATED

    total_brew_time_s: float | None = None
    total_brew_time_tag = MeasurementTag.UNKNOWN
    if pour_events and drawdown_end_s is not None and drawdown_end_s >= pour_events[0].start_s:
        total_brew_time_s = round(drawdown_end_s - pour_events[0].start_s, 2)
        total_brew_time_tag = drawdown_end_tag

    # Hario Switch valve open/close detection from state graph node attributes
    is_switch = (
        setup is not None
        and setup.hardware is not None
        and setup.hardware.dripper == DripperType.HARIO_SWITCH
    ) or any(
        item.category == EquipmentCategory.DRIPPER and "switch" in item.label.lower()
        for item in detected_equipment
    )

    valve_events: list[ValveEventFact] = []
    valve_tag = MeasurementTag.UNKNOWN
    if is_switch:
        last_state: str | None = None
        for node in sorted(state_graph.nodes, key=lambda n: n.frame):
            v_raw = node.attributes.get("valve")
            if v_raw in ("open", "closed") and v_raw != last_state:
                last_state = v_raw
                valve_events.append(
                    ValveEventFact(
                        t_s=round(_ts(node.frame), 2),
                        state=v_raw,  # type: ignore[arg-type]
                        tag=MeasurementTag.MEASURED,
                    )
                )
        if valve_events:
            valve_tag = MeasurementTag.MEASURED

    total_water_g: float | None = None
    bloom_water_g: float | None = None
    avg_flow_gs: float | None = None
    weight_tag = MeasurementTag.UNKNOWN
    telemetry_source: str | None = None
    if telemetry_rows:
        has_scale = True
        telemetry_source = telemetry_rows[0].source
        weight_tag = MeasurementTag.ESTIMATED
        max_w = max(r.weight_g for r in telemetry_rows)
        min_w = telemetry_rows[0].weight_g
        total_water_g = round(max(0.0, max_w - min_w), 1)
        if pour_events and pour_events[0].water_added_g is not None:
            bloom_water_g = pour_events[0].water_added_g
        active_flows = [
            r.flow_gs for r in telemetry_rows if r.flow_gs is not None and r.flow_gs > 0.3
        ]
        if active_flows:
            avg_flow_gs = round(sum(active_flows) / len(active_flows), 2)

    return BrewMethodFacts(
        pour_events=pour_events,
        pour_events_tag=pour_events_tag,
        bloom_start_s=bloom_start_s,
        bloom_end_s=bloom_end_s,
        bloom_duration_s=bloom_duration_s,
        bloom_tag=bloom_tag,
        pour_count=pour_count,
        pour_count_tag=pour_count_tag,
        pour_style=pour_style,
        pour_style_tag=pour_style_tag,
        drawdown_end_s=drawdown_end_s,
        drawdown_end_tag=drawdown_end_tag,
        total_brew_time_s=total_brew_time_s,
        total_brew_time_tag=total_brew_time_tag,
        is_switch=is_switch,
        valve_events=valve_events,
        valve_tag=valve_tag,
        has_scale=has_scale,
        total_water_g=total_water_g,
        bloom_water_g=bloom_water_g,
        avg_flow_gs=avg_flow_gs,
        weight_tag=weight_tag,
        telemetry_source=telemetry_source,
    )
