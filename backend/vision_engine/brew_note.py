"""Template-first Brew Note generator with rule-based suggestions and optional LLM rewrite."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from schema.brew_graph import (
    BeanComparison,
    BrewNote,
    BrewNoteSuggestion,
    BrewNoteTimelineItem,
    BrewSetup,
    DetectedEquipmentItem,
    EquipmentCategory,
    MeasurementTag,
    PourMapResult,
)
from schema.sensory_log import SensoryLog

from .method import BrewMethodFacts


def _fmt_mmss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    return f"{total // 60}:{total % 60:02d}"


def _build_timeline(facts: BrewMethodFacts) -> list[BrewNoteTimelineItem]:
    items: list[BrewNoteTimelineItem] = []

    if facts.bloom_duration_s is not None and facts.bloom_start_s is not None:
        bloom_extra = ""
        if facts.bloom_water_g is not None and facts.has_scale:
            bloom_extra = f", ~{int(round(facts.bloom_water_g))} g"
        items.append(
            BrewNoteTimelineItem(
                event="bloom",
                start_s=facts.bloom_start_s,
                end_s=facts.bloom_end_s,
                duration_s=facts.bloom_duration_s,
                tag=facts.bloom_tag,
                detail=f"Bloom ({int(round(facts.bloom_duration_s))} s{bloom_extra})",
            )
        )

    for ev in facts.pour_events:
        if facts.bloom_duration_s is not None and ev.index == 1:
            continue
        pour_extra = ""
        if facts.has_scale and ev.water_added_g is not None:
            pour_extra = f", ~{int(round(ev.water_added_g))} g"
            if ev.avg_flow_gs is not None:
                pour_extra += f" @ {ev.avg_flow_gs:.1f} g/s"
        items.append(
            BrewNoteTimelineItem(
                event=f"pour_{ev.index}",
                start_s=ev.start_s,
                end_s=ev.end_s,
                duration_s=ev.duration_s,
                tag=ev.tag,
                detail=f"Pour #{ev.index} ({int(round(ev.duration_s))} s{pour_extra})",
            )
        )

    if facts.is_switch:
        if facts.valve_events:
            for v in facts.valve_events:
                items.append(
                    BrewNoteTimelineItem(
                        event=f"valve_{v.state}",
                        start_s=v.t_s,
                        end_s=v.t_s,
                        duration_s=None,
                        tag=v.tag,
                        detail=f"Switch valve {v.state} at {_fmt_mmss(v.t_s)}",
                    )
                )
        else:
            items.append(
                BrewNoteTimelineItem(
                    event="valve_state",
                    start_s=None,
                    end_s=None,
                    duration_s=None,
                    tag=MeasurementTag.UNKNOWN,
                    detail="Switch valve open/close time unknown",
                )
            )

    if facts.drawdown_end_s is not None:
        items.append(
            BrewNoteTimelineItem(
                event="drawdown_end",
                start_s=facts.drawdown_end_s,
                end_s=facts.drawdown_end_s,
                duration_s=None,
                tag=facts.drawdown_end_tag,
                detail=f"Drawdown ended at {_fmt_mmss(facts.drawdown_end_s)}",
            )
        )
    else:
        items.append(
            BrewNoteTimelineItem(
                event="drawdown_end",
                start_s=None,
                end_s=None,
                duration_s=None,
                tag=MeasurementTag.UNKNOWN,
                detail="Drawdown end unknown",
            )
        )

    return items


def _equipment_summary_parts(
    detected_equipment: Sequence[DetectedEquipmentItem],
    setup: BrewSetup | None,
) -> list[str]:
    parts: list[str] = []
    by_cat = {item.category: item for item in detected_equipment}

    dripper = by_cat.get(EquipmentCategory.DRIPPER)
    if dripper and dripper.label != "unknown":
        parts.append(dripper.label)
    elif setup and setup.hardware and setup.hardware.dripper:
        parts.append(setup.hardware.dripper.value.replace("_", " ").title())
    elif dripper:
        parts.append("dripper unknown")

    filt = by_cat.get(EquipmentCategory.FILTER_SHAPE)
    if filt and filt.label != "unknown":
        parts.append(f"{filt.label} filter")

    kettle = by_cat.get(EquipmentCategory.KETTLE)
    if kettle and kettle.label != "unknown":
        parts.append(kettle.label)

    scale = by_cat.get(EquipmentCategory.SCALE)
    if scale and scale.label != "unknown":
        parts.append(f"{scale.label} scale")

    return parts


def _build_summary(
    facts: BrewMethodFacts,
    detected_equipment: Sequence[DetectedEquipmentItem],
    setup: BrewSetup | None,
    pour_map: PourMapResult | None = None,
) -> str:
    equip_parts = _equipment_summary_parts(detected_equipment, setup)
    prefix = f"{', '.join(equip_parts)}. " if equip_parts else ""

    method_clauses: list[str] = []
    if facts.bloom_duration_s is not None:
        method_clauses.append(f"{int(round(facts.bloom_duration_s))} s bloom")

    if facts.pour_count is not None and facts.pour_count > 0:
        if facts.bloom_duration_s is not None:
            subsequent = facts.pour_count - 1
            if subsequent == 1:
                method_clauses.append("then 1 main pour")
            elif subsequent > 1:
                method_clauses.append(f"then {subsequent} pulses")
        elif facts.pour_style == "continuous":
            method_clauses.append("1 continuous pour")
        else:
            method_clauses.append(f"{facts.pour_count} pours")
    else:
        method_clauses.append("pour events unknown")

    if pour_map is not None and pour_map.episodes:
        pat_label = pour_map.overall_pattern.value.replace("_", " ")
        method_clauses.append(
            f"{pour_map.bed_coverage_pct:.0f}% bed coverage "
            f"({pat_label}, {pour_map.wall_pct:.0f}% wall)"
        )

    if facts.drawdown_end_s is not None:
        method_clauses.append(f"drawdown ended at {_fmt_mmss(facts.drawdown_end_s)}")
    else:
        method_clauses.append("drawdown end unknown")

    if facts.has_scale and facts.total_water_g is not None:
        flow_clause = f" (~{facts.avg_flow_gs:.1f} g/s)" if facts.avg_flow_gs is not None else ""
        method_clauses.append(f"~{int(round(facts.total_water_g))} g estimated water{flow_clause}")

    body = ", ".join(method_clauses) + "."
    return f"{prefix}{body[0].upper()}{body[1:]}" if not prefix else f"{prefix}{body}"


def build_plan_vs_actual(facts: BrewMethodFacts, setup: BrewSetup | None) -> list[str]:
    """Compare planned recipe steps against detected pours, timing, and scale weight."""
    if setup is None or setup.recipe is None:
        return []
    recipe = setup.recipe
    planned_pours = [s for s in recipe.steps if s.target_g is not None or s.note != "release"]
    if not planned_pours and recipe.water_g is None:
        return []

    diffs: list[str] = []
    if planned_pours:
        actual_count = str(facts.pour_count) if facts.pour_count is not None else "unknown"
        diffs.append(f"Pour count: planned {len(planned_pours)} vs actual {actual_count}")
        for idx, step in enumerate(planned_pours):
            if idx < len(facts.pour_events):
                ev = facts.pour_events[idx]
                delta_s = int(round(ev.start_s - step.at_s))
                sign = "+" if delta_s > 0 else ""
                w_note = ""
                if step.target_g is not None:
                    planned_g = int(round(step.target_g))
                    if facts.has_scale and ev.cumulative_g is not None:
                        actual_g = int(round(ev.cumulative_g))
                        w_note = f" · target {planned_g} g vs ~{actual_g} g"
                    else:
                        w_note = f" · target {planned_g} g vs actual unknown"
                planned_t = _fmt_mmss(step.at_s)
                actual_t = _fmt_mmss(ev.start_s)
                diffs.append(
                    f"Step {idx + 1}: planned {planned_t} vs actual {actual_t}"
                    f" ({sign}{delta_s} s){w_note}"
                )
            else:
                diffs.append(f"Step {idx + 1}: planned at {_fmt_mmss(step.at_s)} not detected")

    if recipe.water_g is not None:
        planned_total = int(round(recipe.water_g))
        if facts.has_scale and facts.total_water_g is not None:
            actual_total = int(round(facts.total_water_g))
            diffs.append(f"Total water: planned {planned_total} g vs ~{actual_total} g estimated")
        else:
            diffs.append(f"Total water: planned {int(round(recipe.water_g))} g vs actual unknown")
    return diffs


def _build_suggestions(
    facts: BrewMethodFacts,
    detected_equipment: Sequence[DetectedEquipmentItem],
    sensory: SensoryLog | None,
    pour_map: PourMapResult | None = None,
) -> list[BrewNoteSuggestion]:
    suggestions: list[BrewNoteSuggestion] = []

    if pour_map is not None and pour_map.episodes:
        if pour_map.wall_pct >= 15.0:
            suggestions.append(
                BrewNoteSuggestion(
                    text=(
                        f"{pour_map.wall_pct:.0f}% of water hit the outer filter wall—keep the "
                        "stream inside the 75% ring to reduce bypass."
                    ),
                    based_on=[
                        f"wall_pct={pour_map.wall_pct}",
                        f"coverage={pour_map.bed_coverage_pct}",
                    ],
                )
            )
        elif pour_map.bed_coverage_pct < 35.0:
            suggestions.append(
                BrewNoteSuggestion(
                    text=(
                        f"Water covered {pour_map.bed_coverage_pct:.0f}% of the coffee bed—"
                        "try wider slow circles across the mid-ring for more even saturation."
                    ),
                    based_on=[
                        f"bed_coverage_pct={pour_map.bed_coverage_pct}",
                        f"center_pct={pour_map.center_pct}",
                    ],
                )
            )
        elif pour_map.evenness_score < 58.0 and pour_map.quadrant_pct:
            hottest = max(pour_map.quadrant_pct.items(), key=lambda kv: kv[1])
            suggestions.append(
                BrewNoteSuggestion(
                    text=(
                        f"Pour distribution favored the {hottest[0]} quadrant ({hottest[1]:.0f}%)—"
                        "balance your circular sweep across the opposite side of the bed."
                    ),
                    based_on=[
                        f"evenness_score={pour_map.evenness_score}",
                        f"quadrant_{hottest[0]}={hottest[1]}",
                    ],
                )
            )

    if sensory is not None:
        sweetness_low = (
            sensory.ratings.sweetness <= 2
            if sensory.ratings.scale == "1-5 quick"
            else sensory.ratings.sweetness <= 5
        )
        if sensory.defects.astringency >= 2 and (
            (facts.total_brew_time_s is not None and facts.total_brew_time_s >= 180.0)
            or (facts.drawdown_end_s is not None and facts.drawdown_end_s >= 180.0)
        ):
            t_ref = facts.total_brew_time_s or facts.drawdown_end_s
            suggestions.append(
                BrewNoteSuggestion(
                    text="Try a coarser grind to ease astringency and shorten drawdown.",
                    based_on=[
                        f"astringency={sensory.defects.astringency}",
                        f"drawdown_s={int(round(t_ref or 0))}",
                    ],
                    chip_label="Coarser grind",
                    action_patch={"clicks_delta": 2},
                )
            )
        elif sensory.defects.astringency >= 2:
            suggestions.append(
                BrewNoteSuggestion(
                    text="Reduce agitation or coarsen grind slightly to soften the dry finish.",
                    based_on=[f"astringency={sensory.defects.astringency}"],
                    chip_label="Coarser grind",
                    action_patch={"clicks_delta": 1},
                )
            )

        if sensory.defects.bitterness >= 2:
            based = [f"bitterness={sensory.defects.bitterness}"]
            if facts.pour_count is not None:
                based.append(f"pour_count={facts.pour_count}")
            suggestions.append(
                BrewNoteSuggestion(
                    text="Try a coarser grind or fewer pouring pulses to reduce bitterness.",
                    based_on=based,
                    chip_label="Coarser grind",
                    action_patch={"clicks_delta": 2},
                )
            )

        if sweetness_low or (
            facts.total_brew_time_s is not None and facts.total_brew_time_s < 135.0
        ):
            based = [f"sweetness={sensory.ratings.sweetness}"]
            if facts.total_brew_time_s is not None:
                based.append(f"total_brew_time_s={int(round(facts.total_brew_time_s))}")
            suggestions.append(
                BrewNoteSuggestion(
                    text=(
                        "Try a slightly finer grind or an extra pour pulse "
                        "to boost sweetness and extraction."
                    ),
                    based_on=based,
                    chip_label="Finer grind",
                    action_patch={"clicks_delta": -2},
                )
            )

    if facts.bloom_duration_s is not None:
        if facts.bloom_duration_s > 60.0:
            suggestions.append(
                BrewNoteSuggestion(
                    text=(
                        "Start the second pour earlier (around 35–45 s) "
                        "so slurry temperature stays higher after bloom."
                    ),
                    based_on=[f"bloom_duration_s={int(round(facts.bloom_duration_s))}"],
                    chip_label="Earlier pour 2",
                    action_patch={"second_pour_delta_s": -10},
                )
            )
        elif facts.bloom_duration_s < 25.0:
            suggestions.append(
                BrewNoteSuggestion(
                    text="Give the bloom 30–45 s before the next pour for fuller CO2 degassing.",
                    based_on=[f"bloom_duration_s={int(round(facts.bloom_duration_s))}"],
                    chip_label="Longer bloom",
                    action_patch={"second_pour_delta_s": 10},
                )
            )

    if facts.pour_count is not None and facts.pour_count >= 4:
        suggestions.append(
            BrewNoteSuggestion(
                text=(
                    "Test reducing to 2–3 steady pours for cleaner cup clarity "
                    "and less fines migration."
                ),
                based_on=[f"pour_count={facts.pour_count}", f"pour_style={facts.pour_style}"],
            )
        )

    unknown_cats = [item.category.value for item in detected_equipment if item.label == "unknown"]
    if unknown_cats:
        suggestions.append(
            BrewNoteSuggestion(
                text="Tap the unknown gear chips above to confirm your equipment for future brews.",
                based_on=[f"unknown_equipment={','.join(unknown_cats)}"],
            )
        )

    if facts.is_switch and facts.valve_tag == MeasurementTag.UNKNOWN:
        suggestions.append(
            BrewNoteSuggestion(
                text=(
                    "Note the Hario Switch valve release time to track "
                    "immersion vs percolation balance."
                ),
                based_on=["dripper=hario_switch", "valve_events=unknown"],
            )
        )

    if sensory is None:
        suggestions.append(
            BrewNoteSuggestion(
                text=(
                    "Add a tasting log after the cup cools to unlock "
                    "grind and extraction suggestions."
                ),
                based_on=["sensory_log=missing"],
            )
        )

    # Ensure 2–4 fact-grounded suggestions.
    if len(suggestions) < 2:
        if facts.pour_count is not None:
            suggestions.append(
                BrewNoteSuggestion(
                    text=(
                        "Keep your current pour cadence steady across the next brew "
                        "to build a baseline."
                    ),
                    based_on=[
                        f"pour_count={facts.pour_count}",
                        f"pour_style={facts.pour_style}",
                    ],
                )
            )
        if len(suggestions) < 2:
            suggestions.append(
                BrewNoteSuggestion(
                    text=(
                        "Place kettle, dripper, and scale clearly in frame so every "
                        "pour and drawdown event is captured."
                    ),
                    based_on=[
                        f"pour_events_tag={facts.pour_events_tag.value}",
                        f"drawdown_end_tag={facts.drawdown_end_tag.value}",
                    ],
                )
            )

    return suggestions[:4]


class _LLMRewriteResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    suggestions: list[BrewNoteSuggestion] = Field(min_length=2, max_length=4)


def _rewrite_with_llm(
    *,
    facts: BrewMethodFacts,
    detected_equipment: Sequence[DetectedEquipmentItem],
    sensory: SensoryLog | None,
    endpoint: str,
    model_id: str,
) -> _LLMRewriteResponse | None:
    payload_facts = {
        "equipment": [item.model_dump(mode="json") for item in detected_equipment],
        "method_facts": asdict(facts),
        "sensory": sensory.model_dump(mode="json") if sensory is not None else None,
    }
    system_prompt = (
        "You write concise specialty coffee brew notes strictly from measured JSON facts. "
        "Never invent grams or numbers that are not in the input. "
        "Say 'unknown' for unknown fields. "
        "Return strict JSON matching: "
        '{"summary": string, "suggestions": [{"text": string, "based_on": [string]}]}.'
    )
    body = {
        "model": model_id,
        "temperature": 0,
        "format": "json",
        "stream": False,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(payload_facts, sort_keys=True)},
        ],
    }
    parsed_url = urllib.parse.urlparse(endpoint)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        return None
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
        content = (
            raw.get("message", {}).get("content")
            or raw.get("choices", [{}])[0].get("message", {}).get("content")
            or ""
        )
        parsed = json.loads(content)
        return _LLMRewriteResponse.model_validate(parsed)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, IndexError):
        return None


def build_brew_note(
    *,
    facts: BrewMethodFacts,
    detected_equipment: Sequence[DetectedEquipmentItem] = (),
    sensory: SensoryLog | None = None,
    setup: BrewSetup | None = None,
    bean_comparison: BeanComparison | None = None,
    pour_map: PourMapResult | None = None,
    existing_feedback: dict[str, bool | None] | None = None,
    llm_rewrite: bool = False,
    llm_endpoint: str | None = None,
    llm_model: str | None = None,
) -> BrewNote:
    """Build a deterministic template ``BrewNote`` with optional strict-JSON LLM rewrite."""
    summary = _build_summary(facts, detected_equipment, setup, pour_map=pour_map)
    timeline = _build_timeline(facts)
    suggestions = _build_suggestions(facts, detected_equipment, sensory, pour_map=pour_map)
    plan_vs_actual = build_plan_vs_actual(facts, setup)
    generated_by = "template"

    if llm_rewrite and llm_endpoint and llm_model:
        rewritten = _rewrite_with_llm(
            facts=facts,
            detected_equipment=detected_equipment,
            sensory=sensory,
            endpoint=llm_endpoint,
            model_id=llm_model,
        )
        if rewritten is not None:
            summary = rewritten.summary
            suggestions = rewritten.suggestions
            generated_by = f"llm:{llm_model}"

    if existing_feedback:
        suggestions = [
            BrewNoteSuggestion(
                text=s.text,
                based_on=s.based_on,
                helpful=existing_feedback.get(s.text, s.helpful),
                chip_label=s.chip_label,
                action_patch=s.action_patch,
            )
            for s in suggestions
        ]

    return BrewNote(
        summary=summary,
        timeline=timeline,
        suggestions=suggestions,
        plan_vs_actual=plan_vs_actual,
        bean_comparison=bean_comparison,
        generated_by=generated_by,
    )
