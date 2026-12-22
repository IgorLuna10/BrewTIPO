"""End-to-end offline BrewTIPO analysis pipeline (PyAV -> Tracker -> Gate -> TIPO -> Render)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from schema.api import ObjectPromptItem
from schema.brew_graph import (
    AnalysisMeta,
    AnalysisMode,
    BeanComparison,
    BrewNote,
    BrewPhase,
    BrewSetup,
    BrewStateGraph,
    DetectedEquipmentItem,
    ModelProvenance,
    MyGearProfile,
    PhaseSource,
    ProcessStep,
    StateNode,
    TelemetryRef,
    TransformationEvent,
    TransformationType,
    VideoInfo,
)
from schema.sensory_log import SensoryLog
from tipo import (
    BoolMask,
    evaluate_assembly,
    evaluate_disassembly,
    validate_brew_state_graph,
)

from .auto_prompts import (
    MockBoxDetector,
    ObjectBoxDetector,
    OWLv2Detector,
    detect_auto_prompts,
)
from .brew_note import build_brew_note
from .decoder import decode_sampled_frames
from .equipment import (
    EquipmentClassifier,
    MockEquipmentClassifier,
    SigLIPClassifier,
    detect_equipment,
)
from .gate import evaluate_topology_gate
from .method import BrewMethodFacts, extract_brew_method
from .render import encode_masks_rle, render_overlay_video
from .scale_ocr import (
    ScaleDigitReader,
    ScaleTelemetryRow,
    extract_scale_telemetry,
    write_telemetry_csv,
)
from .tracker import MockTracker, Sam21Tracker, TrackerBackend

ProgressCallback = Callable[[float, str], None]

PIPELINE_VERSION = "0.1.0"


@dataclass
class PipelineResult:
    """Artifacts produced by analyzing one brew video."""

    video_info: VideoInfo
    state_graph: BrewStateGraph
    process_steps: list[ProcessStep]
    detected_equipment: list[DetectedEquipmentItem]
    method_facts: BrewMethodFacts
    brew_note: BrewNote
    analysis_meta: AnalysisMeta
    model_provenance: list[ModelProvenance]
    masks_rle: dict[str, dict[str, dict[str, object]]]
    overlay_path: Path
    prompts_used: list[ObjectPromptItem]
    needs_manual_prompts: bool
    telemetry_ref: TelemetryRef
    telemetry_path: Path | None = None


def build_tracker(tracker_name: str) -> TrackerBackend:
    """Instantiate the requested ``TrackerBackend``."""
    if tracker_name == "mock":
        return MockTracker()
    if tracker_name in ("sam2.1_hiera_small", "sam2.1_hiera_base_plus"):
        return Sam21Tracker(variant=tracker_name)
    raise ValueError(f"Unsupported tracker backend: {tracker_name!r}")


def seed_process_steps_from_graph(
    graph: BrewStateGraph,
    *,
    duration_s: float,
) -> list[ProcessStep]:
    """Seed an initial pour-over phase timeline from state-graph transformations.

    Users refine these boundaries in the web Phase Editor; ``source='auto'`` marks
    them as machine-seeded.
    """
    duration = max(0.1, round(duration_s, 3))
    events = sorted(
        (t for t in graph.transformations if t.type != TransformationType.NONE),
        key=lambda t: t.t_s,
    )
    if not events:
        return [
            ProcessStep(
                phase=BrewPhase.SETUP,
                start_s=0.0,
                end_s=duration,
                source=PhaseSource.AUTO,
            )
        ]

    steps: list[ProcessStep] = []
    first_t = max(0.0, min(events[0].t_s, duration))
    if first_t > 0.0:
        steps.append(
            ProcessStep(
                phase=BrewPhase.SETUP,
                start_s=0.0,
                end_s=first_t,
                source=PhaseSource.AUTO,
            )
        )

    last_t = events[-1].t_s
    mid_end = duration
    if len(events) >= 2 and last_t > first_t and last_t < duration:
        mid_end = last_t

    if mid_end > first_t:
        steps.append(
            ProcessStep(
                phase=BrewPhase.POUR_PULSE,
                start_s=first_t,
                end_s=mid_end,
                source=PhaseSource.AUTO,
            )
        )

    if mid_end < duration:
        steps.append(
            ProcessStep(
                phase=BrewPhase.FINISHED,
                start_s=mid_end,
                end_s=duration,
                source=PhaseSource.AUTO,
            )
        )

    return steps


def run_offline_pipeline(
    *,
    video_path: Path,
    video_filename: str,
    prompts: Sequence[ObjectPromptItem],
    output_dir: Path,
    tracker: TrackerBackend | None = None,
    tracker_name: str = "sam2.1_hiera_small",
    box_detector: ObjectBoxDetector | None = None,
    equipment_classifier: EquipmentClassifier | None = None,
    scale_reader: ScaleDigitReader | None = None,
    my_gear: MyGearProfile | None = None,
    setup: BrewSetup | None = None,
    sensory: SensoryLog | None = None,
    bean_comparison: BeanComparison | None = None,
    llm_rewrite: bool = False,
    llm_endpoint: str | None = None,
    llm_model: str | None = None,
    analysis_fps: float = 10.0,
    max_long_side: int = 960,
    max_frames: int = 3600,
    tau: float = 0.8,
    n_samples: int = 8,
    progress_cb: ProgressCallback | None = None,
) -> PipelineResult:
    """Execute the offline brew analysis pipeline and render ``overlay.mp4``."""

    def _report(progress: float, stage: str) -> None:
        if progress_cb is not None:
            progress_cb(max(0.0, min(1.0, progress)), stage)

    _report(0.05, "decoding_video")
    decoded = decode_sampled_frames(
        video_path,
        analysis_fps=analysis_fps,
        max_long_side=max_long_side,
        max_frames=max_frames,
        progress_cb=lambda frac: _report(0.05 + 0.05 * frac, "decoding_video"),
    )
    effective_fps = decoded.analysis_fps
    total_frames = len(decoded.frames)

    active_tracker = tracker if tracker is not None else build_tracker(tracker_name)
    active_prompts = list(prompts)
    needs_manual_prompts = False
    extra_provenance: list[ModelProvenance] = []

    if not active_prompts:
        _report(0.10, "auto_prompting")
        active_detector: ObjectBoxDetector
        if box_detector is not None:
            active_detector = box_detector
        elif isinstance(active_tracker, MockTracker):
            active_detector = MockBoxDetector()
        else:
            active_detector = OWLv2Detector()

        try:
            auto_res = detect_auto_prompts(
                decoded.frames,
                timestamps_s=decoded.timestamps_s,
                detector=active_detector,
            )
        except RuntimeError:
            auto_res = detect_auto_prompts(
                decoded.frames,
                timestamps_s=decoded.timestamps_s,
                detector=MockBoxDetector(),
            )
        active_prompts = auto_res.prompts
        needs_manual_prompts = auto_res.needs_manual_prompts
        extra_provenance.extend(auto_res.provenance)

    if active_prompts and total_frames > 0:
        fps_ratio = effective_fps / analysis_fps if analysis_fps > 0 else 1.0
        remapped_prompts: list[ObjectPromptItem] = []
        for item in active_prompts:
            mapped_frame = int(round(item.frame * fps_ratio)) if fps_ratio < 0.999 else item.frame
            clamped_frame = max(0, min(total_frames - 1, mapped_frame))
            if clamped_frame != item.frame:
                remapped_prompts.append(item.model_copy(update={"frame": clamped_frame}))
            else:
                remapped_prompts.append(item)
        active_prompts = remapped_prompts

    _report(0.15, "initializing_tracker")
    active_tracker.initialize(decoded.frames, active_prompts, analysis_fps=effective_fps)

    nodes: list[StateNode] = []
    transformations: list[TransformationEvent] = []
    per_frame_masks: dict[int, dict[int, BoolMask]] = {}
    per_frame_names: dict[int, dict[int, str]] = {}

    next_obj_id = max((i for i in range(len(active_prompts))), default=-1) + 1
    active_ids_seen: set[int] = set()
    remapped_from: dict[int, list[int]] = {}

    is_real_sam = isinstance(active_tracker, Sam21Tracker)
    gate_ioa_threshold = 0.15 if is_real_sam else 0.05
    gate_min_area_ratio = 0.08 if is_real_sam else 0.01
    effective_n_samples = min(n_samples, 4) if is_real_sam else n_samples
    max_active_objects = 6 if is_real_sam else 64
    tipo_cooldown_frames = 4 if is_real_sam else 0
    last_tipo_frame = -999

    for frame_idx, raw_masks, raw_names in active_tracker.iter_frames():
        t_s = (
            decoded.timestamps_s[frame_idx]
            if frame_idx < len(decoded.timestamps_s)
            else round(frame_idx / effective_fps, 3)
        )

        # Resolve any previous split/merge track remapping on MockTracker/SAM outputs.
        curr_masks = dict(raw_masks)
        curr_names = dict(raw_names)

        for oid in sorted(curr_masks):
            if oid not in active_ids_seen:
                active_ids_seen.add(oid)
                nodes.append(StateNode(id=oid, frame=frame_idx, name=curr_names.get(oid, "object")))

        if frame_idx > 0 and curr_masks and (frame_idx - last_tipo_frame) > tipo_cooldown_frames:
            gate = evaluate_topology_gate(
                curr_masks,
                min_area_ratio=gate_min_area_ratio,
                ioa_threshold=gate_ioa_threshold,
            )
            consumed_ids: set[int] = set()
            newly_created_ids: set[int] = set()

            if gate.run_disassembly and len(curr_masks) < max_active_objects:
                for oid, decomp in sorted(gate.components_by_obj.items()):
                    if len(decomp.components) <= 1 or len(curr_masks) >= max_active_objects:
                        continue
                    if is_real_sam and "_part_" in curr_names.get(oid, ""):
                        continue
                    sampled = {
                        cid: active_tracker.sample_point_union(
                            frame_idx,
                            comp_mask,
                            n_samples=effective_n_samples,
                            min_iou=0.8,
                        )
                        for cid, comp_mask in decomp.components.items()
                    }
                    dis_eval = evaluate_disassembly(decomp.components, sampled, tau=tau)
                    if dis_eval.triggered:
                        last_tipo_frame = frame_idx
                        post_ids: list[int] = []
                        active_tracker.remove_object(oid)
                        consumed_ids.add(oid)
                        for part_idx, comp_group in enumerate(dis_eval.best_partition):
                            new_id = next_obj_id
                            next_obj_id += 1
                            part_mask = np.logical_or.reduce(
                                [decomp.components[cid] for cid in comp_group]
                            )
                            part_name = f"{curr_names.get(oid, 'object')}_part_{part_idx + 1}"
                            active_tracker.register_object(frame_idx, new_id, part_mask, part_name)
                            curr_masks[new_id] = part_mask
                            curr_names[new_id] = part_name
                            active_ids_seen.add(new_id)
                            newly_created_ids.add(new_id)
                            nodes.append(StateNode(id=new_id, frame=frame_idx, name=part_name))
                            post_ids.append(new_id)
                        del curr_masks[oid]
                        del curr_names[oid]
                        remapped_from[oid] = post_ids
                        transformations.append(
                            TransformationEvent(
                                frame=frame_idx,
                                t_s=t_s,
                                type=TransformationType.DISASSEMBLY,
                                pre_ids=[oid],
                                post_ids=post_ids,
                                action="separate",
                                score=round(dis_eval.best_score, 4),
                                judge_verified=False,
                            )
                        )

            if gate.run_assembly and len(curr_masks) >= 2:
                sampled_objs: dict[int, BoolMask] = {}
                for oid, mask in curr_masks.items():
                    if oid in consumed_ids or oid in newly_created_ids:
                        continue
                    sampled_objs[oid] = active_tracker.sample_point_union(
                        frame_idx,
                        mask,
                        n_samples=effective_n_samples,
                        min_iou=0.8,
                    )
                if len(sampled_objs) >= 2:
                    asm_eval = evaluate_assembly(sampled_objs, tau=tau)
                    if asm_eval.triggered:
                        last_tipo_frame = frame_idx
                        for group in asm_eval.best_partition:
                            if len(group) < 2:
                                continue
                            new_id = next_obj_id
                            next_obj_id += 1
                            merged_mask = np.logical_or.reduce([curr_masks[oid] for oid in group])
                            merged_name = "+".join(
                                curr_names.get(oid, f"obj_{oid}") for oid in group
                            )
                            for oid in group:
                                active_tracker.remove_object(oid)
                                curr_masks.pop(oid, None)
                                curr_names.pop(oid, None)
                            active_tracker.register_object(
                                frame_idx, new_id, merged_mask, merged_name
                            )
                            curr_masks[new_id] = merged_mask
                            curr_names[new_id] = merged_name
                            active_ids_seen.add(new_id)
                            nodes.append(StateNode(id=new_id, frame=frame_idx, name=merged_name))
                            transformations.append(
                                TransformationEvent(
                                    frame=frame_idx,
                                    t_s=t_s,
                                    type=TransformationType.ASSEMBLY,
                                    pre_ids=list(group),
                                    post_ids=[new_id],
                                    action="assemble",
                                    score=round(asm_eval.best_score, 4),
                                    judge_verified=False,
                                )
                            )

        per_frame_masks[frame_idx] = curr_masks
        per_frame_names[frame_idx] = curr_names

        if frame_idx % max(1, total_frames // 10) == 0:
            _report(0.2 + 0.55 * ((frame_idx + 1) / total_frames), "tracking_and_tipo")

    state_graph = BrewStateGraph(nodes=nodes, transformations=transformations, relations=[])
    validate_brew_state_graph(state_graph)

    duration_s = (
        decoded.timestamps_s[-1]
        if decoded.timestamps_s
        else round(len(decoded.frames) / effective_fps, 3)
    )
    process_steps = seed_process_steps_from_graph(state_graph, duration_s=duration_s)

    _report(0.78, "detecting_equipment")
    if equipment_classifier is not None:
        classifier = equipment_classifier
    elif isinstance(active_tracker, MockTracker):
        classifier = MockEquipmentClassifier()
    else:
        classifier = SigLIPClassifier()

    try:
        equip_res = detect_equipment(
            frames=decoded.frames,
            per_frame_masks=per_frame_masks,
            per_frame_names=per_frame_names,
            timestamps_s=decoded.timestamps_s,
            my_gear=my_gear,
            classifier=classifier,
        )
    except RuntimeError:
        equip_res = detect_equipment(
            frames=decoded.frames,
            per_frame_masks=per_frame_masks,
            per_frame_names=per_frame_names,
            timestamps_s=decoded.timestamps_s,
            my_gear=my_gear,
            classifier=MockEquipmentClassifier(),
        )

    _report(0.80, "reading_scale_ocr")
    telemetry_rows: list[ScaleTelemetryRow] = extract_scale_telemetry(
        frames=decoded.frames,
        per_frame_masks=per_frame_masks,
        per_frame_names=per_frame_names,
        timestamps_s=decoded.timestamps_s,
        reader=scale_reader,
    )
    telemetry_path: Path | None = None
    telemetry_ref = TelemetryRef()
    if telemetry_rows:
        telemetry_path = output_dir / "telemetry.csv"
        telemetry_ref = write_telemetry_csv(telemetry_rows, telemetry_path)

    _report(0.82, "extracting_brew_method")
    method_facts = extract_brew_method(
        per_frame_masks=per_frame_masks,
        per_frame_names=per_frame_names,
        timestamps_s=decoded.timestamps_s,
        state_graph=state_graph,
        setup=setup,
        detected_equipment=equip_res.items,
        telemetry_rows=telemetry_rows,
    )
    brew_note = build_brew_note(
        facts=method_facts,
        detected_equipment=equip_res.items,
        sensory=sensory,
        setup=setup,
        bean_comparison=bean_comparison,
        llm_rewrite=llm_rewrite,
        llm_endpoint=llm_endpoint,
        llm_model=llm_model,
    )

    _report(0.84, "encoding_rle")
    masks_rle = encode_masks_rle(per_frame_masks)

    _report(0.90, "rendering_overlay")
    overlay_path = render_overlay_video(
        decoded.frames,
        per_frame_masks,
        per_frame_names,
        output_dir / "overlay.mp4",
        fps=effective_fps,
        progress_cb=lambda frac: _report(0.90 + 0.06 * frac, "rendering_overlay"),
    )

    video_info = VideoInfo(
        file=video_filename,
        fps=round(decoded.source_fps, 3),
        width=decoded.width,
        height=decoded.height,
        analysis_fps=effective_fps,
        has_audio=decoded.has_audio,
    )
    analysis_meta = AnalysisMeta(
        pipeline_version=PIPELINE_VERSION,
        tracker=active_tracker.model_name,
        mode=AnalysisMode.JUDGE_FREE,
        tau=tau,
        n_samples=n_samples,
        k_points=1,
    )
    model_prov = [
        *extra_provenance,
        ModelProvenance(name=active_tracker.model_name, licence=active_tracker.model_licence),
        *equip_res.provenance,
    ]

    _report(0.96, "saving_results")
    return PipelineResult(
        video_info=video_info,
        state_graph=state_graph,
        process_steps=process_steps,
        detected_equipment=equip_res.items,
        method_facts=method_facts,
        brew_note=brew_note,
        analysis_meta=analysis_meta,
        model_provenance=model_prov,
        masks_rle=masks_rle,
        overlay_path=overlay_path,
        prompts_used=active_prompts,
        needs_manual_prompts=needs_manual_prompts,
        telemetry_ref=telemetry_ref,
        telemetry_path=telemetry_path,
    )
