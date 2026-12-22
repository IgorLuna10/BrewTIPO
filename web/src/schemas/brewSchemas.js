import { z } from "zod";

export const UlidSchema = z
  .string()
  .trim()
  .regex(/^[0-7][0-9A-HJKMNP-TV-Z]{25}$/i, "Invalid ULID");

export const DripperTypeSchema = z.enum(["v60", "origami", "hario_switch"]);
export const FilterShapeSchema = z.enum(["cone", "wave"]);
export const RoastLevelSchema = z.enum([
  "light",
  "medium_light",
  "medium",
  "medium_dark",
  "dark",
]);
export const ValveStateSchema = z.enum(["open", "closed", "unknown"]);
export const TransformationTypeSchema = z.enum(["assembly", "disassembly", "none"]);
export const BrewPhaseSchema = z.enum([
  "setup",
  "rinse",
  "dose",
  "bloom",
  "pour_pulse",
  "immersion_steep",
  "swirl",
  "drawdown",
  "finished",
]);
export const PhaseSourceSchema = z.enum(["auto", "user"]);
export const PourPatternSchema = z.enum([
  "center",
  "concentric",
  "spiral",
  "pulse",
  "wall_bypass",
  "none",
  "unknown",
]);
export const PourMapPatternSchema = z.enum([
  "center",
  "circular",
  "spiral_out",
  "spiral_in",
  "wall_bypass",
  "mixed",
]);
export const GeometryProfileSchema = z.enum(["conical", "flat_bottom"]);

export const EquipmentCategorySchema = z.enum([
  "dripper",
  "filter_shape",
  "kettle",
  "scale",
  "grinder",
  "filter",
  "other",
]);
export const EquipmentSourceSchema = z.enum(["detected", "user"]);
export const MeasurementTagSchema = z.enum(["measured", "estimated", "unknown"]);

export const VideoInfoSchema = z
  .object({
    file: z.string().min(1),
    fps: z.number().positive().max(240),
    width: z.number().int().positive(),
    height: z.number().int().positive(),
    analysis_fps: z.number().positive().max(240),
    has_audio: z.boolean(),
  })
  .strict();

export const SetupHardwareSchema = z
  .object({
    dripper: DripperTypeSchema.nullable().optional(),
    filter: z.string().nullable().optional(),
    filter_shape: FilterShapeSchema.nullable().optional(),
    grinder: z.string().nullable().optional(),
    grind_setting: z.string().nullable().optional(),
    kettle: z.string().nullable().optional(),
  })
  .strict()
  .superRefine((hw, ctx) => {
    if (
      (hw.dripper === "v60" || hw.dripper === "hario_switch") &&
      hw.filter_shape != null &&
      hw.filter_shape !== "cone"
    ) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ["filter_shape"],
        message: `${hw.dripper} only supports cone filter_shape`,
      });
    }
  });

export const SetupBeanSchema = z
  .object({
    roaster: z.string().nullable().optional(),
    origin: z.string().nullable().optional(),
    variety: z.string().nullable().optional(),
    process: z.string().nullable().optional(),
    roast_level: RoastLevelSchema.nullable().optional(),
    roast_date: z
      .string()
      .regex(/^\d{4}-\d{2}-\d{2}$/)
      .nullable()
      .optional(),
  })
  .strict();

export const SetupWaterSchema = z
  .object({
    name: z.string().nullable().optional(),
    tds_ppm: z.number().min(0).max(2000).nullable().optional(),
    hardness_ppm: z.number().min(0).max(2000).nullable().optional(),
    alkalinity_ppm: z.number().min(0).max(2000).nullable().optional(),
  })
  .strict();

export const RecipeStepSchema = z
  .object({
    at_s: z.number().min(0),
    target_g: z.number().min(0).max(5000).nullable().optional(),
    valve: ValveStateSchema.nullable().optional(),
    note: z.string().nullable().optional(),
  })
  .strict();

export const SetupRecipeSchema = z
  .object({
    name: z.string().nullable().optional(),
    dose_g: z.number().positive().max(500).nullable().optional(),
    water_g: z.number().positive().max(5000).nullable().optional(),
    water_temp_c: z.number().min(0).max(105).nullable().optional(),
    steps: z.array(RecipeStepSchema).default([]),
  })
  .strict();

export const BrewSetupSchema = z
  .object({
    hardware: SetupHardwareSchema.nullable().optional(),
    bean: SetupBeanSchema.nullable().optional(),
    water: SetupWaterSchema.nullable().optional(),
    recipe: SetupRecipeSchema.nullable().optional(),
  })
  .strict();

export const GearItemSchema = z
  .object({
    id: z.string().min(1),
    category: z.enum(["dripper", "filter", "grinder", "kettle", "scale", "water"]),
    name: z.string().min(1),
    subtitle: z.string().default(""),
    is_default: z.boolean().default(false),
    usual_clicks: z.number().int().min(0).max(500).nullable().optional(),
    tds_ppm: z.number().min(0).max(2000).nullable().optional(),
    color: z.enum(["yellow", "card", "sky", "mint", "cobalt", "red"]).default("card"),
  })
  .strict();

export const MyGearProfileSchema = z
  .object({
    drippers: z.array(z.string()).default([]),
    filters: z.array(z.string()).default([]),
    grinders: z.array(z.string()).default([]),
    kettles: z.array(z.string()).default([]),
    scales: z.array(z.string()).default([]),
    items: z.array(GearItemSchema).default([]),
  })
  .strict();

export const DetectedEquipmentItemSchema = z
  .object({
    category: EquipmentCategorySchema,
    label: z.string().min(1),
    confidence: z.number().min(0).max(1),
    source: EquipmentSourceSchema.default("detected"),
  })
  .strict();

export const BrewNoteTimelineItemSchema = z
  .object({
    event: z.string().min(1),
    start_s: z.number().min(0).nullable().optional(),
    end_s: z.number().min(0).nullable().optional(),
    duration_s: z.number().min(0).nullable().optional(),
    tag: MeasurementTagSchema.default("measured"),
    detail: z.string().default(""),
  })
  .strict();

export const BrewNoteSuggestionSchema = z
  .object({
    text: z.string().min(1),
    based_on: z.array(z.string()).min(1),
    helpful: z.boolean().nullable().optional(),
    chip_label: z.string().nullable().optional(),
    action_patch: z.record(z.string(), z.any()).nullable().optional(),
  })
  .strict();

export const BeanComparisonSchema = z
  .object({
    previous_brew_id: UlidSchema,
    previous_brew_label: z.string().default(""),
    changes: z.array(z.string()).default([]),
    overall_score_delta: z.number().int().nullable().optional(),
  })
  .strict();

export const BrewNoteSchema = z
  .object({
    summary: z.string().min(1),
    timeline: z.array(BrewNoteTimelineItemSchema).default([]),
    suggestions: z.array(BrewNoteSuggestionSchema).default([]),
    plan_vs_actual: z.array(z.string()).default([]),
    bean_comparison: BeanComparisonSchema.nullable().optional(),
    generated_by: z.string().min(1),
  })
  .strict();

export const StateNodeSchema = z
  .object({
    id: z.number().int().min(0),
    frame: z.number().int().min(0),
    name: z.string().min(1),
    attributes: z.record(z.string(), z.string()).default({}),
  })
  .strict();

export const TransformationEventSchema = z
  .object({
    frame: z.number().int().min(0),
    t_s: z.number().min(0),
    type: TransformationTypeSchema,
    pre_ids: z.array(z.number().int().min(0)).min(1),
    post_ids: z.array(z.number().int().min(0)).min(1),
    action: z.string().min(1),
    score: z.number().min(0).max(1).nullable().optional(),
    judge_verified: z.boolean().nullable().optional(),
  })
  .strict();

export const ObjectRelationSchema = z
  .object({
    source_id: z.number().int().min(0),
    target_id: z.number().int().min(0),
    relation_type: z.string().min(1),
    value: z.string().min(1),
    frame_start: z.number().int().min(0),
    frame_end: z.number().int().min(0),
  })
  .strict();

export const BrewStateGraphSchema = z
  .object({
    nodes: z.array(StateNodeSchema).default([]),
    transformations: z.array(TransformationEventSchema).default([]),
    relations: z.array(ObjectRelationSchema).default([]),
  })
  .strict();

export const ProcessStepSchema = z
  .object({
    phase: BrewPhaseSchema,
    start_s: z.number().min(0),
    end_s: z.number().min(0),
    source: PhaseSourceSchema.default("user"),
    water_added_g: z.number().min(0).nullable().optional(),
    avg_flow_gs: z.number().min(0).nullable().optional(),
    avg_pour_height_cm: z.number().min(0).nullable().optional(),
    pour_pattern: PourPatternSchema.nullable().optional(),
    valve_state: ValveStateSchema.nullable().optional(),
    swirl_detected: z.boolean().nullable().optional(),
  })
  .strict()
  .refine((step) => step.end_s >= step.start_s, {
    message: "end_s must be >= start_s",
    path: ["end_s"],
  });

export const TelemetryRefSchema = z
  .object({
    file: z.string().nullable().optional(),
    columns: z.array(z.string()),
  })
  .strict();

export const KeyframesSchema = z
  .object({
    bed_photo: z.string().nullable().optional(),
    bloom_peak: z.string().nullable().optional(),
    mid_pour: z.string().nullable().optional(),
  })
  .strict();

export const AnalysisMetaSchema = z
  .object({
    pipeline_version: z.string().min(1),
    tracker: z.string().min(1),
    mode: z.enum(["judge_free", "mllm_judge"]),
    tau: z.number().min(0).max(1),
    n_samples: z.number().int().min(1).max(64),
    k_points: z.number().int().min(1).max(16),
  })
  .strict();

export const MLLMCritiqueSchema = z
  .object({
    summary: z.string().min(1),
    bed_assessment: z.string().min(1),
    actionable_tips: z.array(z.string()),
    model_id: z.string().nullable().optional(),
    bypass_risk: z.string().nullable().optional(),
  })
  .strict();

export const DatasetConsentSchema = z
  .object({
    dataset_use: z.boolean(),
    consented_at: z.string().datetime({ offset: true }).nullable().optional(),
  })
  .strict();

export const ModelProvenanceSchema = z
  .object({
    name: z.string().min(1),
    licence: z.string().min(1),
  })
  .strict();

export const ProvenanceSchema = z
  .object({
    source: z.literal("user_capture"),
    contains_non_commercial_media: z.boolean(),
    audio_stripped: z.boolean(),
    consent: DatasetConsentSchema,
    models: z.array(ModelProvenanceSchema),
  })
  .strict();

export const BedGeometrySchema = z
  .object({
    cone_center: z.tuple([z.number(), z.number()]),
    cone_radii: z.tuple([z.number(), z.number()]),
    bed_center: z.tuple([z.number(), z.number()]),
    bed_radii: z.tuple([z.number(), z.number()]),
    parallax_shift_px: z.tuple([z.number(), z.number()]).default([0, 0]),
    angle_deg: z.number().default(0),
    confidence: z.number().min(0).max(1),
    localizer: z.string().min(1),
  })
  .strict();

export const PourMapEpisodeSchema = z
  .object({
    label: z.string().min(1),
    start_s: z.number().min(0),
    end_s: z.number().min(0),
    duration_s: z.number().min(0),
    sample_count: z.number().int().min(0),
    center_pct: z.number().min(0).max(100),
    mid_ring_pct: z.number().min(0).max(100),
    wall_pct: z.number().min(0).max(100),
    pattern: PourMapPatternSchema.default("mixed"),
    net_rotations: z.number().min(0).default(0),
    mean_radius: z.number().min(0).max(1.5).default(0),
    radial_std: z.number().min(0).max(1.5).default(0),
    radial_trend: z.number().default(0),
    color_hex: z.string().min(4).max(9).default("#FFD23F"),
    points: z.array(z.tuple([z.number(), z.number(), z.number(), z.number()])).default([]),
  })
  .strict();

export const PourMapResultSchema = z
  .object({
    fps: z.number().positive().max(240),
    geometry_profile: GeometryProfileSchema.default("conical"),
    bed_geometry: BedGeometrySchema,
    bed_coverage_pct: z.number().min(0).max(100),
    center_pct: z.number().min(0).max(100),
    mid_ring_pct: z.number().min(0).max(100),
    wall_pct: z.number().min(0).max(100),
    overall_pattern: PourMapPatternSchema.default("mixed"),
    total_samples: z.number().int().min(0),
    quadrant_pct: z.record(z.string(), z.number()).default({}),
    evenness_score: z.number().min(0).max(100).default(0),
    episodes: z.array(PourMapEpisodeSchema).default([]),
  })
  .strict();

export const BrewGraphSchema = z
  .object({
    schema_version: z.enum(["2.0", "2.1", "2.2"]),
    brew_id: UlidSchema,
    label: z.string().min(1),
    created_at: z.string().datetime({ offset: true }),
    video: VideoInfoSchema,
    setup: BrewSetupSchema.default({}),
    detected_equipment: z.array(DetectedEquipmentItemSchema).default([]),
    brew_note: BrewNoteSchema.nullable().optional(),
    pour_map: PourMapResultSchema.nullable().optional(),
    state_graph: BrewStateGraphSchema,
    process_steps: z.array(ProcessStepSchema),
    telemetry: TelemetryRefSchema,
    keyframes: KeyframesSchema,
    analysis: AnalysisMetaSchema.nullable().optional(),
    critique: MLLMCritiqueSchema.nullable().optional(),
    provenance: ProvenanceSchema,
  })
  .strict();

export const SensoryResultSchema = z
  .object({
    beverage_g: z.number().positive().max(5000).nullable().optional(),
    tds_percent: z.number().positive().max(25).nullable().optional(),
    brew_ratio: z.number().positive().max(100).nullable().optional(),
    extraction_yield_percent: z.number().positive().max(45).nullable().optional(),
  })
  .strict();

export const SensoryRatingsSchema = z
  .object({
    scale: z.enum(["1-9 liking", "1-5 quick"]).default("1-5 quick"),
    acidity: z.number().int().min(1).max(9),
    sweetness: z.number().int().min(1).max(9),
    mouthfeel: z.number().int().min(1).max(9).nullable().optional(),
    body: z.number().int().min(1).max(5).nullable().optional(),
    clarity: z.number().int().min(1).max(9).nullable().optional(),
    aftertaste: z.number().int().min(1).max(9).nullable().optional(),
    overall: z.number().int().min(1).max(9),
  })
  .strict();

export const SensoryDefectsSchema = z
  .object({
    scale: z.literal("0-3 intensity").default("0-3 intensity"),
    bitterness: z.number().int().min(0).max(3).default(0),
    astringency: z.number().int().min(0).max(3).default(0),
  })
  .strict();

export const SensoryLogSchema = z
  .object({
    schema_version: z.enum(["2.0", "2.2"]),
    brew_id: UlidSchema,
    taster_id: z.string().min(1),
    tasted_at: z.string().datetime({ offset: true }),
    blind: z.boolean(),
    result: SensoryResultSchema,
    ratings: SensoryRatingsSchema,
    defects: SensoryDefectsSchema,
    flavor_notes: z.array(z.string()),
    comments: z.string(),
  })
  .strict();

export const PromptPointSchema = z
  .object({
    x: z.number().min(0).max(1),
    y: z.number().min(0).max(1),
    positive: z.boolean().default(true),
  })
  .strict();

export const ObjectPromptItemSchema = z
  .object({
    label: z.string().min(1),
    frame: z.number().int().min(0),
    points: z.array(PromptPointSchema).min(1),
    box: z.array(z.number()).length(4).nullable().optional(),
  })
  .strict();

export const MediaAssetOutSchema = z
  .object({
    kind: z.enum([
      "raw_video",
      "bed_photo",
      "overlay_video",
      "pour_map_png",
      "masks_rle",
      "telemetry_csv",
    ]),
    url: z.string(),
    content_type: z.string(),
    size_bytes: z.number().int().min(0),
  })
  .strict();

export const AnalysisJobStatusSchema = z
  .object({
    job_id: UlidSchema,
    brew_id: UlidSchema,
    status: z.enum(["queued", "running", "succeeded", "failed"]),
    progress: z.number().min(0).max(1),
    stage: z.string(),
    error: z.string().nullable().optional(),
    created_at: z.string().datetime({ offset: true }),
    updated_at: z.string().datetime({ offset: true }),
  })
  .strict();

export const BrewListItemSchema = z
  .object({
    brew_id: UlidSchema,
    label: z.string().min(1),
    created_at: z.string().datetime({ offset: true }),
    dripper: DripperTypeSchema.nullable().optional(),
    bean_summary: z.string().default(""),
    overall_rating: z.number().int().min(1).max(9).nullable().optional(),
    overall_scale: z.enum(["1-5", "1-9"]).default("1-9"),
    has_sensory: z.boolean().default(false),
    dose_g: z.number().positive().nullable().optional(),
    water_g: z.number().positive().nullable().optional(),
    total_brew_time_s: z.number().min(0).nullable().optional(),
    job_status: z.enum(["none", "queued", "running", "succeeded", "failed"]),
    analysis_progress: z.number().min(0).max(1).default(0),
    analysis_error: z.string().nullable().optional(),
    has_brew_note: z.boolean().default(false),
    has_video: z.boolean(),
    has_bed_photo: z.boolean(),
    exported: z.boolean(),
  })
  .strict();

export const BrewDetailSchema = z
  .object({
    brew_id: UlidSchema,
    label: z.string().min(1),
    created_at: z.string().datetime({ offset: true }),
    setup: BrewSetupSchema,
    detected_equipment: z.array(DetectedEquipmentItemSchema).default([]),
    brew_note: BrewNoteSchema.nullable().optional(),
    pour_map: PourMapResultSchema.nullable().optional(),
    needs_manual_prompts: z.boolean().default(false),
    graph: BrewStateGraphSchema,
    process_steps: z.array(ProcessStepSchema),
    sensory: SensoryLogSchema.nullable().optional(),
    prompts: z.array(ObjectPromptItemSchema),
    media: z.array(MediaAssetOutSchema),
    latest_job: AnalysisJobStatusSchema.nullable().optional(),
    tracker_name: z.string().nullable().optional(),
    tipo_match_percent: z.number().int().min(0).max(100).nullable().optional(),
    total_brew_time_s: z.number().min(0).nullable().optional(),
    dataset_consent: DatasetConsentSchema,
    exported_path: z.string().nullable().optional(),
  })
  .strict();

export const ExportResponseSchema = z
  .object({
    brew_id: UlidSchema,
    export_dir: z.string().min(1),
    files: z.array(z.string()),
    exported_at: z.string().datetime({ offset: true }),
  })
  .strict();

export const CreateBrewRequestSchema = z
  .object({
    brew_id: UlidSchema.nullable().optional(),
    label: z.string().nullable().optional(),
    created_at: z.string().datetime({ offset: true }).nullable().optional(),
    setup: BrewSetupSchema.default({}),
    consent: DatasetConsentSchema.nullable().optional(),
  })
  .strict();

export const SensorySubmissionSchema = z
  .object({
    taster_id: z.string().min(1),
    tasted_at: z.string().datetime({ offset: true }),
    blind: z.boolean(),
    beverage_g: z.number().positive().max(5000).nullable().optional(),
    tds_percent: z.number().positive().max(25).nullable().optional(),
    ratings: SensoryRatingsSchema,
    defects: SensoryDefectsSchema,
    flavor_notes: z.array(z.string()),
    comments: z.string(),
    dataset_use: z.boolean().nullable().optional(),
  })
  .strict();
