import { describe, expect, it } from "vitest";
import {
  getBrewDestination,
  getBrewStatusBadge,
  isDraftBrew,
} from "./brewHelpers.js";

describe("draft brew helpers", () => {
  const baseDraft = {
    brew_id: "01JABCDEFGHJKMNPQRSTVWXYZ1",
    has_video: false,
    has_sensory: false,
    job_status: "none",
    analysis_progress: 0,
    overall_rating: null,
    overall_scale: "1-5",
  };

  it("identifies brews without a video as drafts and routes them to the brew page (never /taste)", () => {
    expect(isDraftBrew(baseDraft)).toBe(true);
    expect(getBrewDestination(baseDraft)).toBe(`/brews/${baseDraft.brew_id}`);
    const badge = getBrewStatusBadge(baseDraft);
    expect(badge.shortLabel).toBe("Add video");
    expect(badge.label).toBe("Draft · No video");
    expect(badge.tone).toBe("yellow");
  });

  it("routes queued/running jobs to progress and shows progress status", () => {
    const running = { ...baseDraft, has_video: true, job_status: "running", analysis_progress: 0.42 };
    expect(isDraftBrew(running)).toBe(false);
    expect(getBrewDestination(running)).toBe(`/brews/${running.brew_id}/progress`);
    expect(getBrewStatusBadge(running)).toEqual({
      label: "42%",
      shortLabel: "42%",
      tone: "cobalt",
    });
  });

  it("marks analyzed untasted brews with Taste it and rated brews with their rating", () => {
    const analyzed = { ...baseDraft, has_video: true, job_status: "succeeded", has_sensory: false };
    expect(isDraftBrew(analyzed)).toBe(false);
    expect(getBrewDestination(analyzed)).toBe(`/brews/${analyzed.brew_id}`);
    expect(getBrewStatusBadge(analyzed).shortLabel).toBe("Taste it");

    const rated = { ...analyzed, has_sensory: true, overall_rating: 4, overall_scale: "1-5" };
    expect(getBrewStatusBadge(rated).shortLabel).toBe("4 / 5");
  });
});
