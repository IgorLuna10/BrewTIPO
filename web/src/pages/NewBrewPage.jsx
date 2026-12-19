import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  createBrew,
  getBrew,
  getJobStatus,
  getMyGear,
  uploadBrewMedia,
} from "../api/client.js";
import {
  ArrowLeftIcon,
  ArrowRightIcon,
  CameraIcon,
  CheckIcon,
  CompactPourIcon,
  DripperIcon,
} from "../components/Icons.jsx";
import {
  formatRatio,
  hydrateGearItems,
  parseClicksFromSetting,
} from "../utils/brewHelpers.js";

const DRIPPERS = [
  { id: "v60", label: "Hario V60" },
  { id: "origami", label: "Origami" },
  { id: "hario_switch", label: "Hario Switch" },
];

const DEFAULT_STEPS = [
  { at_s: 0, target_g: 50, valve: "closed", note: "bloom" },
  { at_s: 40, target_g: 120, valve: "open", note: "pour 1" },
  { at_s: 85, target_g: 190, valve: "open", note: "pour 2" },
  { at_s: 130, target_g: 250, valve: "open", note: "final pour" },
];

function applyBrewAgain(brew, chipPatch) {
  const s = brew?.setup || {};
  const dripper = s.hardware?.dripper || "v60";
  let clicks = parseClicksFromSetting(s.hardware?.grind_setting);
  let waterTempC = s.recipe?.water_temp_c ?? 93;
  const steps =
    Array.isArray(s.recipe?.steps) && s.recipe.steps.length > 0
      ? s.recipe.steps.map((st) => ({ ...st }))
      : DEFAULT_STEPS.map((st) => ({ ...st }));

  if (chipPatch?.clicks_delta) {
    clicks = Math.max(1, clicks + Number(chipPatch.clicks_delta));
  }
  if (chipPatch?.second_pour_delta_s && steps.length > 1) {
    steps[1] = {
      ...steps[1],
      at_s: Math.max(
        steps[0].at_s + 10,
        Number(steps[1].at_s) + Number(chipPatch.second_pour_delta_s),
      ),
    };
  }
  if (chipPatch?.temp_delta_c) {
    waterTempC = Math.max(80, Math.min(100, Number(waterTempC) + Number(chipPatch.temp_delta_c)));
  }

  const beanName = [s.bean?.roaster, s.bean?.origin].filter(Boolean).join(" — ");
  return {
    dripper,
    filterShape: s.hardware?.filter_shape || "cone",
    bean: beanName || "",
    roastDate: s.bean?.roast_date || "",
    grinder: s.hardware?.grinder || "Comandante C40",
    clicks,
    kettle: s.hardware?.kettle || "Fellow Stagg EKG",
    waterName: s.water?.name || "Tap water",
    waterMl: s.recipe?.water_g ?? 250,
    tempC: waterTempC,
    tdsPpm: s.water?.tds_ppm ?? 130,
    coffeeG: s.recipe?.dose_g ?? 15,
    steps,
  };
}

function buildInlineProgress(phase, uploadPct, job, hasFile) {
  if (phase === "idle") {
    return {
      pct: 0,
      headline: hasFile ? "ready to start analysis…" : "waiting for a brew video…",
      steps: [
        { title: "Upload", state: "pending" },
        { title: "Remove audio", state: "pending" },
        { title: "Track dripper and water", state: "pending" },
        { title: "Find pour phases", state: "pending" },
        { title: "Write brew note", state: "pending" },
      ],
    };
  }

  if (phase === "uploading") {
    return {
      pct: Math.max(4, Math.round(uploadPct * 0.25)),
      headline: `uploading video (${Math.round(uploadPct)}%)…`,
      steps: [
        { title: "Upload", state: "active" },
        { title: "Remove audio", state: "pending" },
        { title: "Track dripper and water", state: "pending" },
        { title: "Find pour phases", state: "pending" },
        { title: "Write brew note", state: "pending" },
      ],
    };
  }

  if (phase === "done" || job?.status === "succeeded") {
    return {
      pct: 100,
      headline: "your brew story is ready!",
      steps: [
        { title: "Upload", state: "done" },
        { title: "Remove audio", state: "done" },
        { title: "Track dripper and water", state: "done" },
        { title: "Find pour phases", state: "done" },
        { title: "Write brew note", state: "done" },
      ],
    };
  }

  const jobPct = job?.progress || 0;
  const stage = job?.stage || "";
  const trackingActive =
    jobPct < 0.78 ||
    stage.includes("tracking") ||
    stage.includes("decoding") ||
    stage.includes("prompt");
  const phasesActive = !trackingActive && jobPct < 0.88;
  const noteActive = !trackingActive && !phasesActive;

  return {
    pct: Math.max(28, Math.min(99, Math.round(25 + jobPct * 75))),
    headline: noteActive
      ? "writing your brew note…"
      : phasesActive
        ? "finding pour phases…"
        : "tracking the pour…",
    steps: [
      { title: "Upload", state: "done" },
      { title: "Remove audio", state: "done" },
      { title: "Track dripper and water", state: trackingActive ? "active" : "done" },
      {
        title: "Find pour phases",
        state: phasesActive ? "active" : noteActive ? "done" : "pending",
      },
      { title: "Write brew note", state: noteActive ? "active" : "pending" },
    ],
  };
}

function formatFileSize(bytes) {
  if (!bytes) return "";
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}

export default function NewBrewPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const mobileFileInputRef = useRef(null);
  const desktopFileInputRef = useRef(null);

  const [dripper, setDripper] = useState("v60");
  const [filterShape, setFilterShape] = useState("cone");
  const [bean, setBean] = useState("");
  const [roastDate, setRoastDate] = useState("");
  const [grinder, setGrinder] = useState("Comandante C40");
  const [clicks, setClicks] = useState(22);
  const [kettle, setKettle] = useState("Fellow Stagg EKG");
  const [waterName, setWaterName] = useState("Tap water");
  const [waterMl, setWaterMl] = useState(250);
  const [tempC, setTempC] = useState(93);
  const [tdsPpm, setTdsPpm] = useState(130);
  const [coffeeG, setCoffeeG] = useState(15);
  const [steps, setSteps] = useState(DEFAULT_STEPS);
  const [showRecipe, setShowRecipe] = useState(false);
  const [appliedBanner, setAppliedBanner] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Desktop drag-and-drop + inline progress states (Page 13)
  const [selectedFile, setSelectedFile] = useState(null);
  const [dragActive, setDragActive] = useState(false);
  const [inlinePhase, setInlinePhase] = useState("idle"); // idle | uploading | analyzing | done
  const [uploadPct, setUploadPct] = useState(0);
  const [activeBrewId, setActiveBrewId] = useState(null);
  const [activeJob, setActiveJob] = useState(null);

  useEffect(() => {
    const brewAgain = location.state?.brewAgainFrom;
    if (brewAgain) {
      const pre = applyBrewAgain(brewAgain, location.state?.actionPatch || null);
      setDripper(pre.dripper);
      setFilterShape(pre.filterShape);
      setBean(pre.bean);
      setRoastDate(pre.roastDate);
      setGrinder(pre.grinder);
      setClicks(pre.clicks);
      setKettle(pre.kettle);
      setWaterName(pre.waterName);
      setWaterMl(pre.waterMl);
      setTempC(pre.tempC);
      setTdsPpm(pre.tdsPpm);
      setCoffeeG(pre.coffeeG);
      setSteps(pre.steps);
      setAppliedBanner(location.state?.chipLabel || "Recipe copied from previous brew");
      return;
    }

    getMyGear()
      .then((profile) => {
        const items = hydrateGearItems(profile);
        const defDrip = items.find((i) => i.category === "dripper" && i.is_default);
        if (defDrip) {
          const lower = defDrip.name.toLowerCase();
          if (lower.includes("origami")) setDripper("origami");
          else if (lower.includes("switch")) setDripper("hario_switch");
          else setDripper("v60");
        }
        const defGrinder = items.find((i) => i.category === "grinder" && i.is_default);
        if (defGrinder) {
          setGrinder(defGrinder.name);
          if (defGrinder.usual_clicks != null) setClicks(defGrinder.usual_clicks);
        }
        const defKettle = items.find((i) => i.category === "kettle" && i.is_default);
        if (defKettle) setKettle(defKettle.name);
        const defWater = items.find((i) => i.category === "water" && i.is_default);
        if (defWater) {
          setWaterName(defWater.name);
          if (defWater.tds_ppm != null) setTdsPpm(defWater.tds_ppm);
        }
      })
      .catch(() => {
        // Keep clean defaults when offline or uninitialized
      });
  }, [location.state]);

  // Poll inline desktop analysis job until completion
  useEffect(() => {
    if (inlinePhase !== "analyzing" || !activeBrewId) return;
    let mounted = true;

    async function poll() {
      try {
        if (activeJob?.job_id) {
          const updated = await getJobStatus(activeJob.job_id);
          if (!mounted) return;
          setActiveJob(updated);
          if (updated.status === "succeeded") {
            setInlinePhase("done");
            setBusy(false);
          } else if (updated.status === "failed") {
            setError(updated.error || "Analysis failed.");
            setInlinePhase("idle");
            setBusy(false);
          }
        } else {
          const detail = await getBrew(activeBrewId);
          if (!mounted) return;
          if (detail.latest_job) {
            setActiveJob(detail.latest_job);
            if (detail.latest_job.status === "succeeded") {
              setInlinePhase("done");
              setBusy(false);
            }
          }
        }
      } catch {
        // Ignore transient poll errors
      }
    }

    poll();
    const timer = setInterval(poll, 1800);
    return () => {
      mounted = false;
      clearInterval(timer);
    };
  }, [inlinePhase, activeBrewId, activeJob?.job_id]);

  function buildPayload() {
    const trimmedBean = bean.trim();
    const cleanedSteps = [...steps]
      .sort((a, b) => Number(a.at_s) - Number(b.at_s))
      .map((s) => ({
        at_s: Math.max(0, Number(s.at_s) || 0),
        target_g: s.target_g === "" || s.target_g == null ? null : Number(s.target_g),
        valve: dripper === "hario_switch" ? s.valve || "closed" : null,
        note: s.note || null,
      }));

    return {
      label: trimmedBean
        ? `${trimmedBean} · ${DRIPPERS.find((d) => d.id === dripper)?.label || dripper}`
        : null,
      setup: {
        hardware: {
          dripper,
          filter: "paper",
          filter_shape: dripper === "origami" ? filterShape : "cone",
          grinder: grinder.trim() || null,
          grind_setting: `${clicks} clicks`,
          kettle: kettle.trim() || null,
        },
        bean:
          trimmedBean || roastDate
            ? {
                origin: trimmedBean || null,
                roast_date: roastDate || null,
              }
            : null,
        water: {
          name: waterName.trim() || null,
          tds_ppm: tdsPpm === "" ? null : Number(tdsPpm),
        },
        recipe: {
          dose_g: Number(coffeeG) > 0 ? Number(coffeeG) : null,
          water_g: Number(waterMl) > 0 ? Number(waterMl) : null,
          water_temp_c: tempC === "" ? null : Number(tempC),
          steps: cleanedSteps,
        },
      },
    };
  }

  async function handleStartRecord() {
    setBusy(true);
    setError("");
    try {
      const created = await createBrew(buildPayload());
      navigate(`/brews/${created.brew_id}/capture`, {
        state: { brewLabel: created.label },
      });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveDraft() {
    setBusy(true);
    setError("");
    try {
      const created = await createBrew(buildPayload());
      navigate(`/brews/${created.brew_id}`);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  const MAX_VIDEO_BYTES = 500 * 1024 * 1024;

  async function handleMobileLibraryFile(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > MAX_VIDEO_BYTES) {
      setError("Video is larger than the 500 MB limit. Please trim or compress it first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const created = await createBrew(buildPayload());
      navigate(`/brews/${created.brew_id}/progress`, {
        state: { pendingFile: file, brewLabel: created.label },
      });
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  function handleDesktopSelectFile(file) {
    if (!file) return;
    if (file.size > MAX_VIDEO_BYTES) {
      setError("Video is larger than the 500 MB limit. Please trim or compress it first.");
      return;
    }
    setError("");
    setSelectedFile(file);
    if (inlinePhase === "done") {
      setInlinePhase("idle");
      setUploadPct(0);
      setActiveBrewId(null);
      setActiveJob(null);
    }
  }

  async function handleDesktopStartAnalysis() {
    if (!selectedFile) {
      desktopFileInputRef.current?.click();
      return;
    }
    setBusy(true);
    setError("");
    setInlinePhase("uploading");
    setUploadPct(0);
    try {
      const created = await createBrew(buildPayload());
      setActiveBrewId(created.brew_id);
      await uploadBrewMedia(created.brew_id, "raw_video", selectedFile, {
        onProgress: (fraction) => setUploadPct(Math.round(fraction * 100)),
      });
      setUploadPct(100);
      const detail = await getBrew(created.brew_id);
      setActiveJob(detail.latest_job || null);
      if (detail.latest_job?.status === "succeeded") {
        setInlinePhase("done");
        setBusy(false);
      } else {
        setInlinePhase("analyzing");
      }
    } catch (err) {
      setError(err.message);
      setInlinePhase("idle");
      setBusy(false);
    }
  }

  function handleDrop(event) {
    event.preventDefault();
    setDragActive(false);
    const file = event.dataTransfer?.files?.[0];
    if (file) {
      handleDesktopSelectFile(file);
    }
  }

  function updateStep(idx, patch) {
    setSteps((prev) => prev.map((st, i) => (i === idx ? { ...st, ...patch } : st)));
  }

  function addStep() {
    const last = steps[steps.length - 1];
    setSteps((prev) => [
      ...prev,
      {
        at_s: last ? Number(last.at_s) + 35 : 0,
        target_g: last?.target_g
          ? Math.min(Number(waterMl) || 250, Number(last.target_g) + 60)
          : 50,
        valve: "open",
        note: `pour ${prev.length}`,
      },
    ]);
  }

  function removeStep(idx) {
    setSteps((prev) => prev.filter((_, i) => i !== idx));
  }

  const ratioStr = formatRatio(Number(coffeeG), Number(waterMl));
  const progressView = buildInlineProgress(
    inlinePhase,
    uploadPct,
    activeJob,
    Boolean(selectedFile),
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", minHeight: "100dvh" }}>
      <div className="page-scroll no-nav">
        {/* Mobile Header (< 900px) */}
        <header className="screen-header mobile-only">
          <div className="screen-header-left">
            <button
              type="button"
              className="bt-icon-btn"
              aria-label="Go back"
              onClick={() => navigate(-1)}
            >
              <ArrowLeftIcon size={20} />
            </button>
            <div>
              <h1 className="font-display" style={{ margin: 0, fontSize: 28 }}>
                New brew
              </h1>
              <div className="font-hand" style={{ fontSize: 22, color: "var(--cobalt)" }}>
                set the bench
              </div>
            </div>
          </div>
        </header>

        {/* Desktop Header (>= 900px) — Wireframe Page 13 */}
        <header className="screen-header desktop-only-flex" style={{ marginBottom: 24 }}>
          <div>
            <div className="font-hand" style={{ fontSize: 25, color: "var(--cobalt)", lineHeight: 1 }}>
              set the bench
            </div>
            <h1 className="font-display" style={{ margin: "2px 0 0", fontSize: 36 }}>
              New brew
            </h1>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button
              type="button"
              className="bt-btn sm"
              style={{ minHeight: 46, padding: "8px 18px" }}
              disabled={busy}
              onClick={handleSaveDraft}
            >
              Save draft
            </button>
            <button
              type="button"
              className="bt-btn red white-text"
              style={{ minHeight: 46, padding: "8px 20px" }}
              disabled={busy}
              onClick={handleDesktopStartAnalysis}
            >
              <span>
                {inlinePhase === "uploading"
                  ? "Uploading…"
                  : inlinePhase === "analyzing"
                    ? "Analyzing…"
                    : "Start analysis"}
              </span>
              <ArrowRightIcon size={18} />
            </button>
          </div>
        </header>

        {appliedBanner && (
          <div
            className="bt-card yellow"
            style={{ padding: "10px 14px", marginBottom: 16, fontWeight: 700, fontSize: 14 }}
          >
            Brew again applied: {appliedBanner}
          </div>
        )}
        {error && <div className="bt-error">{error}</div>}

        {/* Responsive 2-Column Body (1 col on mobile, 2 cols on desktop) */}
        <div className="new-brew-desktop-grid">
          {/* LEFT COLUMN: Brew Setup Form */}
          <div className="new-brew-form-surface">
            {/* Dripper Cards */}
            <div style={{ marginBottom: 16 }}>
              <label className="bt-label">Dripper</label>
              <div className="dripper-grid">
                {DRIPPERS.map((item) => {
                  const selected = dripper === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`dripper-tile ${selected ? "selected" : ""}`}
                      onClick={() => {
                        setDripper(item.id);
                        if (item.id !== "origami") setFilterShape("cone");
                      }}
                    >
                      <DripperIcon type={item.id} size={34} />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </div>

              {dripper === "origami" && (
                <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                  {["cone", "wave"].map((shape) => (
                    <button
                      key={shape}
                      type="button"
                      className={`bt-pill tap ${filterShape === shape ? "yellow" : ""}`}
                      onClick={() => setFilterShape(shape)}
                    >
                      {shape === "cone" ? "Cone filter" : "Wave filter"}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Bean + Roast Date */}
            <div style={{ display: "grid", gridTemplateColumns: "1.3fr 1fr", gap: 12, marginBottom: 16 }}>
              <div>
                <label className="bt-label" htmlFor="bean-input">Bean</label>
                <input
                  id="bean-input"
                  className="bt-input"
                  placeholder="Ethiopia Guji"
                  value={bean}
                  onChange={(e) => setBean(e.target.value)}
                />
              </div>
              <div>
                <label className="bt-label" htmlFor="roast-input">Roast date</label>
                <input
                  id="roast-input"
                  type="date"
                  className="bt-input"
                  value={roastDate}
                  onChange={(e) => setRoastDate(e.target.value)}
                />
              </div>
            </div>

            {/* Grinder + Clicks Stepper */}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1.25fr auto",
                gap: 12,
                alignItems: "end",
                marginBottom: 16,
              }}
            >
              <div>
                <label className="bt-label" htmlFor="grinder-input">Grinder</label>
                <input
                  id="grinder-input"
                  className="bt-input"
                  value={grinder}
                  onChange={(e) => setGrinder(e.target.value)}
                />
              </div>
              <div>
                <label className="bt-label" style={{ textAlign: "center" }}>Clicks</label>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <button
                    type="button"
                    className="stepper-btn"
                    aria-label="Finer click"
                    onClick={() => setClicks((c) => Math.max(1, c - 1))}
                  >
                    −
                  </button>
                  <input
                    aria-label="Grind clicks"
                    type="number"
                    className="bt-input font-mono"
                    style={{ width: 62, textAlign: "center", padding: "10px 6px" }}
                    value={clicks}
                    onChange={(e) => setClicks(Math.max(1, Number(e.target.value) || 1))}
                  />
                  <button
                    type="button"
                    className="stepper-btn"
                    aria-label="Coarser click"
                    onClick={() => setClicks((c) => Math.min(200, c + 1))}
                  >
                    +
                  </button>
                </div>
              </div>
            </div>

            {/* 2x2 Metrics Grid (Water ml, Temp °C, Water TDS ppm, Coffee g) */}
            <div className="new-brew-metrics-desktop-2x2" style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 12, marginBottom: 18 }}>
              <div>
                <label className="bt-label" htmlFor="water-ml">Water ml</label>
                <input
                  id="water-ml"
                  type="number"
                  inputMode="decimal"
                  className="bt-input font-mono"
                  value={waterMl}
                  onChange={(e) => setWaterMl(e.target.value)}
                />
              </div>
              <div>
                <label className="bt-label" htmlFor="temp-c">Temperature °C</label>
                <input
                  id="temp-c"
                  type="number"
                  inputMode="decimal"
                  className="bt-input font-mono"
                  value={tempC}
                  onChange={(e) => setTempC(e.target.value)}
                />
              </div>
              <div>
                <label className="bt-label" htmlFor="tds-ppm">Water TDS ppm</label>
                <input
                  id="tds-ppm"
                  type="number"
                  inputMode="decimal"
                  className="bt-input font-mono"
                  value={tdsPpm}
                  onChange={(e) => setTdsPpm(e.target.value)}
                />
              </div>
              <div>
                <label className="bt-label" htmlFor="coffee-g">Coffee g</label>
                <input
                  id="coffee-g"
                  type="number"
                  inputMode="decimal"
                  step="0.5"
                  className="bt-input font-mono"
                  value={coffeeG}
                  onChange={(e) => setCoffeeG(e.target.value)}
                />
              </div>
            </div>

            {/* Ratio Pill + Planned Recipe Row */}
            <div className="new-brew-bottom-bar" style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "stretch" }}>
              <div
                className="bt-card cobalt"
                style={{
                  minHeight: 52,
                  padding: "8px 18px",
                  borderRadius: 999,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 14,
                  flex: "0 1 auto",
                }}
              >
                <span style={{ fontSize: 12, fontWeight: 700, letterSpacing: "0.08em", opacity: 0.9 }}>
                  RATIO
                </span>
                <span className="font-display" style={{ fontSize: 20 }}>
                  {ratioStr.replace(":", " : ")}
                </span>
              </div>

              <button
                type="button"
                className="bt-card"
                onClick={() => setShowRecipe((v) => !v)}
                style={{
                  flex: 1,
                  minWidth: 210,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "12px 16px",
                  cursor: "pointer",
                  textAlign: "left",
                }}
              >
                <div>
                  <span style={{ fontWeight: 700, fontSize: 15.5 }}>Planned recipe</span>
                  <span style={{ marginLeft: 10, color: "var(--ink-soft)", fontSize: 14 }}>
                    {steps.length} pours · {waterMl || 0} g
                  </span>
                </div>
                <span style={{ fontWeight: 700, fontSize: 18 }}>{showRecipe ? "▾" : "›"}</span>
              </button>
            </div>

            {showRecipe && (
              <div className="bt-card" style={{ marginTop: 14, background: "var(--paper)" }}>
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    marginBottom: 12,
                  }}
                >
                  <span className="kicker">Pour steps</span>
                  <button type="button" className="bt-btn yellow sm" onClick={addStep}>
                    + Add step
                  </button>
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  {steps.map((st, idx) => (
                    <div
                      key={idx}
                      style={{
                        border: "2px solid var(--ink)",
                        borderRadius: 12,
                        padding: 10,
                        background: "var(--card)",
                        display: "grid",
                        gridTemplateColumns: "1fr 1fr auto",
                        gap: 8,
                        alignItems: "end",
                      }}
                    >
                      <div>
                        <label className="bt-label">At (sec)</label>
                        <input
                          type="number"
                          className="bt-input font-mono"
                          value={st.at_s}
                          onChange={(e) => updateStep(idx, { at_s: Number(e.target.value) })}
                        />
                      </div>
                      <div>
                        <label className="bt-label">Target (g)</label>
                        <input
                          type="number"
                          className="bt-input font-mono"
                          value={st.target_g ?? ""}
                          onChange={(e) => updateStep(idx, { target_g: e.target.value })}
                        />
                      </div>
                      <button
                        type="button"
                        className="bt-btn sm"
                        style={{ background: "var(--paper)" }}
                        onClick={() => removeStep(idx)}
                        aria-label="Remove step"
                      >
                        ✕
                      </button>
                      <div style={{ gridColumn: "1 / -1", display: "flex", gap: 8 }}>
                        <input
                          className="bt-input"
                          placeholder="Note (e.g. bloom, spiral pour)"
                          value={st.note || ""}
                          onChange={(e) => updateStep(idx, { note: e.target.value })}
                        />
                        {dripper === "hario_switch" && (
                          <select
                            className="bt-select"
                            style={{ width: 120 }}
                            value={st.valve || "closed"}
                            onChange={(e) => updateStep(idx, { valve: e.target.value })}
                          >
                            <option value="closed">Closed</option>
                            <option value="open">Open</option>
                          </select>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* RIGHT COLUMN (Desktop Only): Dropzone + Cobalt Live Progress Panel — Wireframe Page 13 */}
          <div className="desktop-only-flex" style={{ flexDirection: "column", gap: 18 }}>
            <div
              className={`dropzone-card ${dragActive ? "drag-active" : ""}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragEnter={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={handleDrop}
            >
              <input
                ref={desktopFileInputRef}
                type="file"
                accept="video/*"
                style={{ display: "none" }}
                onChange={(e) => handleDesktopSelectFile(e.target.files?.[0])}
              />

              <div style={{ display: "flex", justifyContent: "center", marginBottom: 10 }}>
                <CompactPourIcon size={64} color="#16140F" />
              </div>

              <div className="font-display" style={{ fontSize: 19, marginBottom: 6 }}>
                {selectedFile ? selectedFile.name : "Drop a brew video here"}
              </div>
              <p style={{ margin: "0 auto 16px", fontSize: 13.5, color: "var(--ink-soft)", maxWidth: 290 }}>
                {selectedFile
                  ? `${formatFileSize(selectedFile.size)} selected · Audio will be removed after upload.`
                  : "MP4 or MOV, up to 500 MB. Audio is removed after upload."}
              </p>

              <div style={{ display: "flex", justifyContent: "center", gap: 10, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="bt-btn yellow sm"
                  disabled={busy}
                  onClick={() => desktopFileInputRef.current?.click()}
                >
                  {selectedFile ? "Change video" : "Choose video"}
                </button>
                <button
                  type="button"
                  className="bt-btn sm"
                  disabled={busy}
                  onClick={handleStartRecord}
                >
                  <CameraIcon size={16} />
                  <span>Record</span>
                </button>
              </div>
            </div>

            {/* Inline Cobalt Progress Panel */}
            <div className="bt-card cobalt" style={{ padding: 20 }}>
              <div
                style={{
                  display: "flex",
                  alignItems: "baseline",
                  justifyContent: "space-between",
                  gap: 10,
                  marginBottom: 12,
                }}
              >
                <span className="font-display" style={{ fontSize: 38, lineHeight: 1 }}>
                  {progressView.pct}%
                </span>
                <span className="font-hand" style={{ fontSize: 25, color: "#FFFFFF" }}>
                  {progressView.headline}
                </span>
              </div>

              <div className="progress-track" style={{ marginBottom: 18 }}>
                <div className="progress-fill" style={{ width: `${progressView.pct}%` }} />
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: 11 }}>
                {progressView.steps.map((st) => (
                  <div key={st.title} style={{ display: "flex", alignItems: "center", gap: 12 }}>
                    {st.state === "done" ? (
                      <span
                        style={{
                          width: 24,
                          height: 24,
                          borderRadius: "50%",
                          background: "var(--mint)",
                          border: "2px solid var(--ink)",
                          display: "inline-flex",
                          alignItems: "center",
                          justifyContent: "center",
                          flexShrink: 0,
                        }}
                      >
                        <CheckIcon size={13} color="#16140F" />
                      </span>
                    ) : st.state === "active" ? (
                      <span
                        style={{
                          width: 24,
                          height: 24,
                          borderRadius: "50%",
                          background: "var(--yellow)",
                          border: "2px solid var(--ink)",
                          display: "inline-flex",
                          alignItems: "center",
                          justifyContent: "center",
                          flexShrink: 0,
                        }}
                      >
                        <span
                          style={{
                            width: 7,
                            height: 7,
                            borderRadius: "50%",
                            background: "var(--ink)",
                          }}
                        />
                      </span>
                    ) : (
                      <span
                        style={{
                          width: 24,
                          height: 24,
                          borderRadius: "50%",
                          border: "2px dashed rgba(255,255,255,0.55)",
                          display: "inline-block",
                          flexShrink: 0,
                        }}
                      />
                    )}
                    <span
                      style={{
                        fontSize: 14.5,
                        fontWeight: st.state === "pending" ? 500 : 700,
                        color: st.state === "pending" ? "rgba(255,255,255,0.72)" : "#FFFFFF",
                      }}
                    >
                      {st.title}
                    </span>
                  </div>
                ))}
              </div>

              {inlinePhase === "done" && activeBrewId && (
                <Link
                  to={`/brews/${activeBrewId}`}
                  className="bt-btn yellow full"
                  style={{ marginTop: 18, minHeight: 46 }}
                >
                  <span>Open brew review</span>
                  <ArrowRightIcon size={18} />
                </Link>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Mobile Sticky Bottom Action Bar (< 900px) */}
      <div className="sticky-footer-bar mobile-sticky-only">
        <button
          type="button"
          className="bt-btn red white-text full"
          disabled={busy}
          onClick={handleStartRecord}
        >
          <CameraIcon size={20} />
          <span>{busy ? "Preparing…" : "Record brew"}</span>
        </button>

        <input
          ref={mobileFileInputRef}
          type="file"
          accept="video/*"
          style={{ display: "none" }}
          onChange={handleMobileLibraryFile}
        />
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: 10,
            marginTop: 10,
          }}
        >
          <button
            type="button"
            className="bt-btn sm yellow"
            style={{ width: "100%" }}
            disabled={busy}
            onClick={() => mobileFileInputRef.current?.click()}
          >
            Upload video
          </button>
          <button
            type="button"
            className="bt-btn sm"
            style={{ width: "100%" }}
            disabled={busy}
            onClick={handleSaveDraft}
          >
            Save draft
          </button>
        </div>
      </div>
    </div>
  );
}
