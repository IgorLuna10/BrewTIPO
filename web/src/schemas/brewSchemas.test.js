import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  BrewDetailSchema,
  BrewGraphSchema,
  BrewListItemSchema,
  CreateBrewRequestSchema,
  ExportResponseSchema,
  MyGearProfileSchema,
  SensoryLogSchema,
  SensorySubmissionSchema,
  SetupHardwareSchema,
} from "./brewSchemas.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES_DIR = path.resolve(__dirname, "../../../contracts/fixtures");

function loadFixture(name) {
  return JSON.parse(readFileSync(path.join(FIXTURES_DIR, name), "utf-8"));
}

describe("Contracts v2.1 golden fixture zod validation", () => {
  it("validates brew_graph.json v2.1", () => {
    const parsed = BrewGraphSchema.parse(loadFixture("brew_graph.json"));
    expect(parsed.schema_version).toBe("2.1");
    expect(parsed.setup.hardware.dripper).toBe("hario_switch");
    expect(parsed.detected_equipment.length).toBeGreaterThan(0);
    expect(parsed.brew_note?.suggestions.length).toBeGreaterThan(0);
    expect(parsed.provenance.models[0]?.licence).toBe("Apache-2.0");
  });

  it("allows empty optional setup fields", () => {
    const emptyReq = CreateBrewRequestSchema.parse({ setup: {} });
    expect(emptyReq.setup).toEqual({});
  });

  it("decodes pre-v2.1 brew_graph_v2_0.json fixture with defaults", () => {
    const oldParsed = BrewGraphSchema.parse(loadFixture("brew_graph_v2_0.json"));
    expect(oldParsed.schema_version).toBe("2.0");
    expect(oldParsed.detected_equipment).toEqual([]);
    expect(oldParsed.brew_note).toBeUndefined();
  });

  it("validates sensory_log.json v2.0", () => {
    const parsed = SensoryLogSchema.parse(loadFixture("sensory_log.json"));
    expect(parsed.ratings.scale).toBe("1-9 liking");
    expect(parsed.result.brew_ratio).toBe(16.67);
    expect(parsed.result.extraction_yield_percent).toBe(19.5);
  });

  it("validates API fixtures", () => {
    expect(CreateBrewRequestSchema.parse(loadFixture("create_brew_request.json")).setup.recipe.dose_g).toBe(15);
    expect(SensorySubmissionSchema.parse(loadFixture("sensory_submission.json")).beverage_g).toBe(212);
    expect(BrewDetailSchema.parse(loadFixture("brew_detail.json")).latest_job?.status).toBe("succeeded");
    expect(ExportResponseSchema.parse(loadFixture("export_response.json")).files).toContain("brew_graph.json");
  });

  it("rejects wave filter shape on V60", () => {
    expect(() =>
      SetupHardwareSchema.parse({
        dripper: "v60",
        filter: "kalita_185",
        filter_shape: "wave",
      }),
    ).toThrow();
  });

  it("validates v2.2 mobile quick tasting (1-5 scale, optional beverage_g)", () => {
    const parsed = SensorySubmissionSchema.parse({
      taster_id: "barista",
      tasted_at: "2026-12-18T08:00:00Z",
      blind: false,
      beverage_g: null,
      tds_percent: null,
      ratings: {
        scale: "1-5 quick",
        overall: 4,
        sweetness: 4,
        acidity: 4,
        body: 2,
        mouthfeel: 2,
      },
      defects: {
        scale: "0-3 intensity",
        bitterness: 1,
        astringency: 0,
      },
      flavor_notes: ["Berry", "Citrus"],
      comments: "Blueberry on the finish, clean and juicy.",
      dataset_use: true,
    });
    expect(parsed.ratings.scale).toBe("1-5 quick");
    expect(parsed.ratings.overall).toBe(4);
  });

  it("validates v2.2 rich MyGearProfile items and BrewListItem summary fields", () => {
    const gear = MyGearProfileSchema.parse({
      drippers: ["Hario V60 02"],
      items: [
        {
          id: "gear-v60",
          category: "dripper",
          name: "Hario V60 02",
          subtitle: "Ceramic dripper",
          is_default: true,
          color: "yellow",
        },
      ],
    });
    expect(gear.items[0].is_default).toBe(true);

    const listItem = BrewListItemSchema.parse({
      brew_id: "01JDX6K8M3Q4R5S6T7V8W9XYZA",
      label: "Ethiopia Guji · Hario V60",
      created_at: "2026-12-17T08:15:00Z",
      dripper: "v60",
      bean_summary: "Ethiopia Guji",
      overall_rating: 4,
      overall_scale: "1-5",
      has_sensory: true,
      dose_g: 15,
      water_g: 250,
      total_brew_time_s: 168,
      job_status: "succeeded",
      analysis_progress: 1,
      has_brew_note: true,
      has_video: true,
      has_bed_photo: false,
      exported: false,
    });
    expect(listItem.overall_scale).toBe("1-5");
    expect(listItem.total_brew_time_s).toBe(168);
  });

  it("validates BrewDetail with pour_map telemetry and pour_map_png media asset", () => {
    const baseDetail = loadFixture("brew_detail.json");
    const withPourMap = BrewDetailSchema.parse({
      ...baseDetail,
      tracker_name: "pour_map:auto_bed",
      media: [
        ...baseDetail.media,
        {
          kind: "pour_map_png",
          url: "/api/brews/01JDX6K8M3Q4R5S6T7V8W9XYZA/media/pour_map_png",
          content_type: "image/png",
          size_bytes: 142000,
        },
      ],
      pour_map: {
        fps: 15.0,
        geometry_profile: "conical",
        bed_geometry: {
          cone_center: [0.532, 0.474],
          cone_radii: [0.088, 0.105],
          bed_center: [0.54, 0.481],
          bed_radii: [0.052, 0.086],
          parallax_shift_px: [5.0, 2.4],
          angle_deg: 12.5,
          confidence: 0.89,
          localizer: "auto_bed",
        },
        bed_coverage_pct: 53.0,
        center_pct: 52.5,
        mid_ring_pct: 45.6,
        wall_pct: 1.9,
        overall_pattern: "circular",
        total_samples: 261,
        quadrant_pct: { NE: 24.0, NW: 23.0, SE: 28.0, SW: 25.0 },
        evenness_score: 94.0,
        episodes: [
          {
            label: "Bloom",
            start_s: 22.0,
            end_s: 30.0,
            duration_s: 8.0,
            sample_count: 40,
            center_pct: 57.5,
            mid_ring_pct: 42.5,
            wall_pct: 0.0,
            pattern: "circular",
            net_rotations: 1.15,
            mean_radius: 0.38,
            radial_std: 0.12,
            radial_trend: 0.01,
            color_hex: "#FFD23F",
            points: [
              [22.0, 0.1, 0.2, 1.5],
              [23.0, 0.3, -0.1, 1.8],
            ],
          },
        ],
      },
    });
    expect(withPourMap.pour_map?.bed_coverage_pct).toBe(53.0);
    expect(withPourMap.pour_map?.episodes[0].pattern).toBe("circular");
    expect(withPourMap.media.some((m) => m.kind === "pour_map_png")).toBe(true);
  });
});
