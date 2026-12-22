import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  deleteBrew,
  exportBrew,
  getBrew,
  resolveMediaUrl,
  saveEquipment,
  savePhases,
  saveSuggestionFeedback,
  startAnalysis,
  uploadBrewMedia,
} from "../api/client.js";
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  CameraIcon,
  UploadIcon,
} from "../components/Icons.jsx";
import PhaseEditor from "../components/PhaseEditor.jsx";
import PourCoverageMap from "../components/PourCoverageMap.jsx";
import StateGraphTimeline from "../components/StateGraphTimeline.jsx";
import {
  dripperLabel,
  formatDuration,
  formatRatio,
  MAX_VIDEO_BYTES,
} from "../utils/brewHelpers.js";

const PHASE_COLORS = {
  bloom: "var(--yellow)",
  pour_pulse: "var(--sky)",
  immersion_steep: "var(--mint)",
  drawdown: "var(--red)",
  finished: "var(--red)",
  setup: "var(--paper)",
  rinse: "var(--paper)",
  dose: "var(--paper)",
  swirl: "var(--mint)",
};

const PHASE_SHORT_NAMES = {
  bloom: "Bloom",
  pour_pulse: "Pour",
  immersion_steep: "Steep",
  drawdown: "Drain",
  finished: "Drain",
  setup: "Setup",
  rinse: "Rinse",
  dose: "Dose",
  swirl: "Swirl",
};

const BULLET_COLORS = ["var(--yellow)", "var(--mint)", "var(--sky)", "var(--red)"];

function fallbackChipForSuggestion(suggestion) {
  if (suggestion.chip_label) {
    return { label: suggestion.chip_label, patch: suggestion.action_patch || null };
  }
  const lower = (suggestion.text || "").toLowerCase();
  if (lower.includes("30–45") || lower.includes("degassing")) {
    return { label: "Longer bloom", patch: { second_pour_delta_s: 10 } };
  }
  if (lower.includes("earlier") || lower.includes("second pour")) {
    return { label: "Earlier pour 2", patch: { second_pour_delta_s: -10 } };
  }
  if (lower.includes("coarser")) {
    return { label: "Coarser grind", patch: { clicks_delta: 2 } };
  }
  if (lower.includes("finer")) {
    return { label: "Finer grind", patch: { clicks_delta: -2 } };
  }
  return null;
}

export default function BrewPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const videoRef = useRef(null);
  const videoInputRef = useRef(null);
  const bedInputRef = useRef(null);

  const [brew, setBrew] = useState(null);
  const [videoMode, setVideoMode] = useState("overlay");
  const [dragActive, setDragActive] = useState(false);
  const [currentTimeS, setCurrentTimeS] = useState(0);
  const [durationS, setDurationS] = useState(0);
  const [showLabTools, setShowLabTools] = useState(false);
  const [savingPhases, setSavingPhases] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const [videoError, setVideoError] = useState("");
  const [statusMsg, setStatusMsg] = useState("");

  async function loadBrew() {
    try {
      const data = await getBrew(id);
      setBrew(data);
      const hasOverlay = data.media?.some((m) => m.kind === "overlay_video");
      setVideoMode(hasOverlay ? "overlay" : "raw");
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadBrew();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  function handleSeek(tS) {
    setCurrentTimeS(tS);
    if (videoRef.current) {
      videoRef.current.currentTime = tS;
    }
  }

  async function handleSavePhases(steps) {
    setSavingPhases(true);
    setError("");
    try {
      const saved = await savePhases(id, steps);
      setBrew((prev) => (prev ? { ...prev, process_steps: saved } : prev));
      setStatusMsg("Saved phase timeline.");
    } catch (err) {
      setError(err.message);
    } finally {
      setSavingPhases(false);
    }
  }

  async function handleExport() {
    setExporting(true);
    setError("");
    try {
      const res = await exportBrew(id);
      await loadBrew();
      setStatusMsg(`Exported ${res.files.length} files to BrewDataset.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setExporting(false);
    }
  }

  async function handleBedPhotoUpload(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError("");
    try {
      await uploadBrewMedia(id, "bed_photo", file);
      await loadBrew();
      setStatusMsg("Uploaded spent bed photo.");
    } catch (err) {
      setError(err.message);
    }
  }

  function handleVideoFileSelected(file) {
    if (!file) return;
    if (file.size > MAX_VIDEO_BYTES) {
      setError("Video is larger than the 500 MB limit. Please trim or compress it first.");
      return;
    }
    setError("");
    navigate(`/brews/${id}/progress`, {
      state: { pendingFile: file, brewLabel: brew?.label },
    });
  }

  function handleVideoInputChange(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    handleVideoFileSelected(file);
  }

  function handleVideoDrop(event) {
    event.preventDefault();
    setDragActive(false);
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      handleVideoFileSelected(file);
    }
  }

  async function handleSuggestionFeedback(index, helpful) {
    try {
      const updatedNote = await saveSuggestionFeedback(id, index, helpful);
      setBrew((prev) => (prev ? { ...prev, brew_note: updatedNote } : prev));
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleQuickEquipmentConfirm(idx, newLabel) {
    if (!brew) return;
    const updated = brew.detected_equipment.map((item, i) =>
      i === idx ? { ...item, label: newLabel, confidence: 1.0, source: "user" } : item,
    );
    try {
      await saveEquipment(id, updated);
      await loadBrew();
      setStatusMsg("Equipment confirmed.");
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleReanalyze() {
    setError("");
    try {
      await startAnalysis(id, {});
      navigate(`/brews/${id}/progress`);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete() {
    if (!window.confirm("Delete this brew permanently?")) return;
    try {
      await deleteBrew(id);
      navigate("/history");
    } catch (err) {
      setError(err.message);
    }
  }

  function handleBrewAgain(chip) {
    navigate("/new", {
      state: {
        brewAgainFrom: brew,
        chipLabel: chip?.label || "Previous setup",
        actionPatch: chip?.patch || null,
      },
    });
  }

  if (!brew) {
    return (
      <div className="page-scroll no-nav">
        {error ? <div className="bt-error">{error}</div> : <div className="bt-card">Loading brew…</div>}
      </div>
    );
  }

  const rawMedia = brew.media.find((m) => m.kind === "raw_video");
  const overlayMedia = brew.media.find((m) => m.kind === "overlay_video");
  const pourMapMedia = brew.media.find((m) => m.kind === "pour_map_png");
  const bedMedia = brew.media.find((m) => m.kind === "bed_photo");
  const activeVideoUrl = resolveMediaUrl(
    videoMode === "overlay" && overlayMedia ? overlayMedia.url : rawMedia?.url,
  );
  const pourMapImageUrl = resolveMediaUrl(pourMapMedia?.url);

  const dripperName = dripperLabel(brew.setup?.hardware?.dripper);
  const beanLine =
    [brew.setup?.bean?.roaster, brew.setup?.bean?.origin].filter(Boolean).join(" — ") ||
    brew.label;

  const totalTimeS = brew.total_brew_time_s || durationS || (brew.process_steps.length ? brew.process_steps[brew.process_steps.length - 1].end_s : null);
  const ratioText = formatRatio(brew.setup?.recipe?.dose_g, brew.setup?.recipe?.water_g);
  const tipoMatch = brew.tipo_match_percent != null ? `${brew.tipo_match_percent}%` : "—";
  const trackerShort =
    brew.tracker_name === "mock_tracker"
      ? "Cloud demo"
      : brew.tracker_name?.startsWith("pour_map:")
        ? `Pour Map · ${Math.round(brew.pour_map?.fps || 15)} fps`
        : brew.tracker_name?.includes("sam2")
          ? "SAM 2.1"
          : rawMedia
            ? "Not analyzed"
            : "Draft";
  const dripperEquip = brew.detected_equipment.find((e) => e.category === "dripper");

  let pourCounter = 0;
  const phaseSegments = (brew.process_steps || []).map((step, idx) => {
    let label = PHASE_SHORT_NAMES[step.phase] || step.phase;
    if (step.phase === "pour_pulse") {
      pourCounter += 1;
      label = `Pour ${pourCounter}`;
    }
    const span = Math.max(1, step.end_s - step.start_s);
    const bg =
      step.phase === "pour_pulse" && pourCounter % 2 === 0
        ? "var(--mint)"
        : PHASE_COLORS[step.phase] || "var(--sky)";
    return { ...step, label, span, bg, idx };
  });

  const actionChips = (brew.brew_note?.suggestions || [])
    .map(fallbackChipForSuggestion)
    .filter(Boolean)
    .filter((chip, idx, arr) => arr.findIndex((c) => c.label === chip.label) === idx)
    .slice(0, 3);

  return (
    <div style={{ display: "flex", flexDirection: "column", minHeight: "100dvh" }}>
      <div className="page-scroll no-nav">
        {/* Top Header */}
        <header className="screen-header">
          <div className="screen-header-left">
            <button
              type="button"
              className="bt-icon-btn"
              aria-label="Back"
              onClick={() => navigate("/")}
            >
              <ArrowLeftIcon size={20} />
            </button>
            <div style={{ minWidth: 0 }}>
              <h1
                className="font-display"
                style={{
                  margin: 0,
                  fontSize: 25,
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                }}
              >
                {brew.label}
              </h1>
              <div style={{ fontSize: 13.5, color: "var(--ink-soft)", fontWeight: 600 }}>
                {beanLine} · {dripperName}
              </div>
            </div>
          </div>

          <span
            className={`bt-pill ${
              brew.latest_job?.status === "succeeded"
                ? "mint"
                : brew.latest_job?.status === "failed"
                  ? "red"
                  : "yellow"
            }`}
          >
            {brew.latest_job?.status === "succeeded"
              ? "Analyzed"
              : brew.latest_job?.status
                ? brew.latest_job.status
                : rawMedia
                  ? "Uploaded"
                  : "Draft · No video"}
          </span>
        </header>

        {error && <div className="bt-error">{error}</div>}
        {statusMsg && <div className="bt-success">{statusMsg}</div>}

        {brew.latest_job?.status === "failed" && rawMedia && (
          <div
            className="bt-error"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 12,
              flexWrap: "wrap",
            }}
          >
            <div style={{ flex: 1, minWidth: 200 }}>
              {brew.latest_job.error || "Video analysis did not complete."}
            </div>
            <button type="button" className="bt-btn sm yellow" onClick={handleReanalyze}>
              Retry analysis
            </button>
          </div>
        )}

        {brew.tracker_name === "mock_tracker" && (
          <div
            className="bt-card yellow"
            style={{
              padding: "12px 14px",
              marginBottom: 14,
              fontSize: 13.5,
              fontWeight: 600,
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div>
              <strong>Legacy cloud demo analysis:</strong>{" "}
              This brew was analyzed before BrewTIPO&apos;s 45° Post-Video Pour Map engine was enabled.
              Tap below to re-analyze and generate the interactive Pour Map &amp; single-page PDF.
            </div>
            {rawMedia && (
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <button type="button" className="bt-btn sm" onClick={handleReanalyze}>
                  Re-analyze with Pour Map
                </button>
                <Link to={`/brews/${id}/prompt`} className="bt-btn sm">
                  Add object prompts
                </Link>
              </div>
            )}
          </div>
        )}

        <div className="brew-detail-desktop-grid">
          <div>
            {/* Dark Video Player Card */}
            <section className="bt-card dark" style={{ padding: 12, marginBottom: 14 }}>
              <input
                ref={videoInputRef}
                type="file"
                accept="video/*"
                style={{ display: "none" }}
                onChange={handleVideoInputChange}
              />
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 8,
              marginBottom: 10,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <span className="bt-pill" style={{ fontSize: 12 }}>
                {trackerShort}
              </span>
              {dripperEquip && (
                <span className="bt-pill yellow" style={{ fontSize: 12 }}>
                  {dripperEquip.label} {dripperEquip.confidence.toFixed(2)}
                </span>
              )}
            </div>

            {rawMedia && overlayMedia && (
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  type="button"
                  className={`bt-pill ${videoMode === "overlay" ? "mint" : ""}`}
                  style={{ cursor: "pointer", fontSize: 12 }}
                  onClick={() => setVideoMode("overlay")}
                >
                  Overlay
                </button>
                <button
                  type="button"
                  className={`bt-pill ${videoMode === "raw" ? "yellow" : ""}`}
                  style={{ cursor: "pointer", fontSize: 12 }}
                  onClick={() => setVideoMode("raw")}
                >
                  Raw
                </button>
              </div>
            )}
          </div>

          {activeVideoUrl ? (
            <>
              <video
                ref={videoRef}
                src={activeVideoUrl}
                controls
                playsInline
                onTimeUpdate={(e) => setCurrentTimeS(e.currentTarget.currentTime)}
                onLoadedMetadata={(e) => {
                  setVideoError("");
                  setDurationS(e.currentTarget.duration || 0);
                }}
                onError={() =>
                  setVideoError("Could not play this video stream. Try switching between Overlay and Raw or refreshing.")
                }
                style={{ width: "100%", borderRadius: 12, background: "#000", display: "block" }}
              />
              {videoError && (
                <div style={{ marginTop: 8, fontSize: 13, color: "var(--yellow)", fontWeight: 600 }}>
                  {videoError}
                </div>
              )}
            </>
          ) : (
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragEnter={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={handleVideoDrop}
              style={{
                padding: "28px 16px",
                textAlign: "center",
                border: dragActive
                  ? "2.5px dashed var(--yellow)"
                  : "2px dashed rgba(255,251,241,0.45)",
                borderRadius: 12,
                background: dragActive ? "rgba(255, 210, 63, 0.14)" : "rgba(255, 251, 241, 0.04)",
                color: "#F6EEDC",
                transition: "background 0.14s ease, border-color 0.14s ease",
              }}
            >
              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  width: 52,
                  height: 52,
                  borderRadius: 14,
                  background: "var(--yellow)",
                  color: "var(--ink)",
                  border: "2.5px solid var(--ink)",
                  marginBottom: 10,
                }}
              >
                <UploadIcon size={24} color="#16140F" />
              </div>
              <div className="font-display" style={{ fontSize: 18, color: "#FFFFFF", marginBottom: 6 }}>
                Add a brew video
              </div>
              <p style={{ margin: "0 auto 16px", fontSize: 13.5, color: "rgba(246,238,220,0.88)", maxWidth: 320 }}>
                Upload an MP4, MOV, or WebM (up to 500 MB) or record now. Audio is removed automatically.
              </p>
              <div style={{ display: "flex", justifyContent: "center", gap: 10, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="bt-btn sm yellow"
                  onClick={() => videoInputRef.current?.click()}
                >
                  <UploadIcon size={16} />
                  <span>Upload video</span>
                </button>
                <Link
                  to={`/brews/${id}/capture`}
                  state={{ brewLabel: brew.label }}
                  className="bt-btn sm"
                >
                  <CameraIcon size={16} />
                  <span>Record brew</span>
                </Link>
              </div>
            </div>
          )}

          <div
            className="font-mono"
            style={{
              display: "flex",
              justifyContent: "space-between",
              fontSize: 12.5,
              color: "#F6EEDC",
              marginTop: 8,
              padding: "0 2px",
            }}
          >
            <span>{formatDuration(currentTimeS)}</span>
            <span>{formatDuration(totalTimeS)}</span>
          </div>
        </section>

        {/* Segmented Color-Coded Phase Bar */}
        {phaseSegments.length > 0 && (
          <section style={{ marginBottom: 16 }}>
            <div className="phase-bar">
              {phaseSegments.map((seg) => (
                <button
                  key={`${seg.phase}-${seg.idx}`}
                  type="button"
                  className="phase-seg"
                  style={{ flex: seg.span, background: seg.bg, borderTop: 0, borderBottom: 0, borderLeft: 0 }}
                  onClick={() => handleSeek(seg.start_s)}
                  title={`${seg.label}: ${formatDuration(seg.start_s)} – ${formatDuration(seg.end_s)}`}
                >
                  {seg.label}
                </button>
              ))}
            </div>
            <div
              className="font-mono"
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: 12,
                fontWeight: 700,
                color: "var(--ink-soft)",
                marginTop: 6,
                padding: "0 2px",
              }}
            >
              {phaseSegments.slice(0, 4).map((seg) => (
                <span key={`t-${seg.idx}`}>{formatDuration(seg.start_s)}</span>
              ))}
              <span>{formatDuration(phaseSegments[phaseSegments.length - 1].end_s)}</span>
            </div>
          </section>
        )}

        {/* 3 Colorful Metric Tiles */}
        <section className="stat-grid-3" style={{ marginBottom: 16 }}>
          <div className="bt-card sky" style={{ padding: "12px 10px" }}>
            <div className="kicker" style={{ color: "var(--ink)" }}>TIPO match</div>
            <div className="font-display" style={{ fontSize: 26, marginTop: 6 }}>
              {tipoMatch}
            </div>
          </div>

          <div className="bt-card mint" style={{ padding: "12px 10px" }}>
            <div className="kicker" style={{ color: "var(--ink)" }}>Ratio</div>
            <div className="font-display" style={{ fontSize: 24, marginTop: 6 }}>
              {ratioText}
            </div>
          </div>

          <div className="bt-card yellow" style={{ padding: "12px 10px" }}>
            <div className="kicker" style={{ color: "var(--ink)" }}>Time</div>
            <div className="font-display" style={{ fontSize: 26, marginTop: 6 }}>
              {formatDuration(totalTimeS)}
            </div>
          </div>
        </section>
          </div>

          <div>
            {/* Post-Video Pour Coverage Map Card */}
            {brew.pour_map && (
              <PourCoverageMap
                brewId={brew.id}
                brewLabel={brew.label}
                pourMap={brew.pour_map}
                mapImageUrl={pourMapImageUrl}
                onSeek={handleSeek}
              />
            )}

            {/* Brew Note Card */}
            <section className="bt-card" style={{ marginBottom: 16 }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: 12,
            }}
          >
            <h2 className="font-hand" style={{ margin: 0, fontSize: 30, color: "var(--cobalt)" }}>
              Brew note
            </h2>
            <span className="bt-pill" style={{ fontSize: 12 }}>
              {brew.brew_note?.generated_by?.startsWith("llm:") ? "AI-written" : "auto-written"}
            </span>
          </div>

          {brew.brew_note ? (
            <>
              <p style={{ margin: "0 0 12px", fontSize: 14.5, color: "var(--ink-soft)", fontWeight: 500 }}>
                {brew.brew_note.summary}
              </p>
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {brew.brew_note.suggestions.map((sug, idx) => (
                  <div
                    key={idx}
                    style={{ display: "flex", alignItems: "flex-start", gap: 10, justifyContent: "space-between" }}
                  >
                    <div style={{ display: "flex", alignItems: "flex-start", gap: 10, flex: 1 }}>
                      <span
                        style={{
                          width: 12,
                          height: 12,
                          marginTop: 5,
                          flexShrink: 0,
                          border: "2px solid var(--ink)",
                          background: BULLET_COLORS[idx % BULLET_COLORS.length],
                        }}
                      />
                      <span style={{ fontSize: 15, fontWeight: 600 }}>{sug.text}</span>
                    </div>
                    <div style={{ display: "flex", gap: 4, flexShrink: 0 }}>
                      <button
                        type="button"
                        aria-label="Helpful suggestion"
                        onClick={() =>
                          handleSuggestionFeedback(idx, sug.helpful === true ? null : true)
                        }
                        style={{
                          minWidth: 34,
                          minHeight: 34,
                          borderRadius: 8,
                          border: "2px solid var(--ink)",
                          background: sug.helpful === true ? "var(--mint)" : "var(--paper)",
                          cursor: "pointer",
                          fontSize: 13,
                        }}
                      >
                        👍
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <p style={{ margin: 0, fontSize: 14.5, color: "var(--ink-soft)" }}>
              Run analysis on a video to generate your pour breakdown and suggestions.
            </p>
          )}
        </section>

        {/* Brew Again Quick Chips */}
        <section
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            flexWrap: "wrap",
            marginBottom: 18,
          }}
        >
          <span className="kicker">Brew again</span>
          {actionChips.length > 0 ? (
            actionChips.map((chip) => (
              <button
                key={chip.label}
                type="button"
                className="bt-pill tap"
                onClick={() => handleBrewAgain(chip)}
              >
                {chip.label}
              </button>
            ))
          ) : (
            <button
              type="button"
              className="bt-pill tap"
              onClick={() => handleBrewAgain(null)}
            >
              Same recipe
            </button>
          )}
        </section>

        {/* Desktop Primary Taste CTA */}
        <div className="desktop-only" style={{ marginBottom: 16 }}>
          <Link to={`/brews/${id}/taste`} className="bt-btn red white-text full">
            <span>{brew.sensory ? "Edit tasting" : "Taste it"}</span>
            <ArrowRightIcon size={20} />
          </Link>
        </div>

        {/* Secondary Lab Tools Drawer (keeps Prompts, Phases, Bed Photo, Graph, Export accessible) */}
        <button
          type="button"
          className="bt-card"
          onClick={() => setShowLabTools((v) => !v)}
          style={{
            width: "100%",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            padding: "13px 16px",
            cursor: "pointer",
            textAlign: "left",
          }}
        >
          <span style={{ fontWeight: 700, fontSize: 15 }}>
            Lab tools · Prompts, Phases, Bed Photo & Export
          </span>
          <span style={{ fontWeight: 700 }}>{showLabTools ? "▾" : "›"}</span>
        </button>

        {showLabTools && (
          <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 14 }}>
            {/* Action buttons */}
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="bt-btn sm yellow"
                onClick={() => videoInputRef.current?.click()}
              >
                <UploadIcon size={15} />
                <span>{rawMedia ? "Replace video" : "Upload video"}</span>
              </button>
              <Link to={`/brews/${id}/prompt`} className="bt-btn sm">
                Edit SAM prompts
              </Link>
              <button
                type="button"
                className="bt-btn sm yellow"
                disabled={!rawMedia}
                title={rawMedia ? "Run vision analysis again" : "Upload a video first"}
                onClick={handleReanalyze}
              >
                Re-analyze
              </button>
              <button
                type="button"
                className="bt-btn sm mint"
                disabled={exporting}
                onClick={handleExport}
              >
                {exporting ? "Exporting…" : "Export BrewDataset"}
              </button>
              <button
                type="button"
                className="bt-btn sm"
                style={{ background: "#ffe2df" }}
                onClick={handleDelete}
              >
                Delete brew
              </button>
            </div>

            {/* Detected gear quick chips */}
            {brew.detected_equipment.length > 0 && (
              <div className="bt-card">
                <div className="kicker" style={{ marginBottom: 8 }}>Detected equipment</div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {brew.detected_equipment.map((item, idx) => (
                    <button
                      key={`${item.category}-${idx}`}
                      type="button"
                      className={`bt-pill tap ${item.label === "unknown" ? "yellow" : "mint"}`}
                      onClick={() => {
                        const next = window.prompt(`Confirm ${item.category}:`, item.label === "unknown" ? "" : item.label);
                        if (next && next.trim()) handleQuickEquipmentConfirm(idx, next.trim());
                      }}
                    >
                      {item.category}: {item.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Spent Bed Photo */}
            <div className="bt-card">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <span className="kicker">Spent coffee bed photo</span>
                <input
                  ref={bedInputRef}
                  type="file"
                  accept="image/*"
                  capture="environment"
                  style={{ display: "none" }}
                  onChange={handleBedPhotoUpload}
                />
                <button
                  type="button"
                  className="bt-btn sm yellow"
                  onClick={() => bedInputRef.current?.click()}
                >
                  {bedMedia ? "Replace photo" : "+ Add bed photo"}
                </button>
              </div>
              {bedMedia ? (
                <img
                  src={resolveMediaUrl(bedMedia.url)}
                  alt="Spent coffee bed"
                  style={{ width: "100%", maxHeight: 240, objectFit: "cover", borderRadius: 12, border: "2px solid var(--ink)" }}
                />
              ) : (
                <div style={{ fontSize: 13.5, color: "var(--ink-soft)" }}>
                  Add a top-down bed photo to enable BrewDataset export.
                </div>
              )}
            </div>

            <StateGraphTimeline
              graph={brew.graph}
              durationS={totalTimeS || 1}
              currentTimeS={currentTimeS}
              onSeek={handleSeek}
            />

            <PhaseEditor
              key={JSON.stringify(brew.process_steps)}
              steps={brew.process_steps}
              currentTimeS={currentTimeS}
              onSave={handleSavePhases}
              saving={savingPhases}
            />
          </div>
        )}
          </div>
        </div>
      </div>

      {/* Sticky Bottom CTA (Mobile Only) */}
      <div className="sticky-footer-bar mobile-sticky-only">
        {!rawMedia ? (
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <button
              type="button"
              className="bt-btn yellow full"
              onClick={() => videoInputRef.current?.click()}
            >
              <UploadIcon size={18} />
              <span>Upload video</span>
            </button>
            <Link to={`/brews/${id}/taste`} className="bt-btn red white-text full">
              <span>{brew.sensory ? "Edit tasting" : "Taste it"}</span>
              <ArrowRightIcon size={18} />
            </Link>
          </div>
        ) : (
          <Link to={`/brews/${id}/taste`} className="bt-btn red white-text full">
            <span>{brew.sensory ? "Edit tasting" : "Taste it"}</span>
            <ArrowRightIcon size={20} />
          </Link>
        )}
      </div>
    </div>
  );
}
