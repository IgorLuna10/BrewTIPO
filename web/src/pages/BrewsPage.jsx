import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { createBrew, listBrews, startAnalysis, uploadBrewMedia } from "../api/client.js";

const DEFAULT_SETUP = {
  dripper: "origami",
  filter: "cafec_abaca",
  filter_shape: "wave",
  roaster: "Example Roasters",
  origin: "Ethiopia Guji",
  process: "washed",
  roast_level: "light",
  water: "Volvic",
  dose_g: 15,
  water_g: 250,
  water_temp_c: 93,
};

function applyTopSuggestionToSetup(brew) {
  const s = brew?.setup || {};
  const dripper = s.hardware?.dripper || DEFAULT_SETUP.dripper;
  const topText = brew?.brew_note?.suggestions?.[0]?.text || "";
  const lower = topText.toLowerCase();
  let waterG = s.recipe?.water_g ?? DEFAULT_SETUP.water_g;
  let waterTempC = s.recipe?.water_temp_c ?? DEFAULT_SETUP.water_temp_c;
  const steps = Array.isArray(s.recipe?.steps)
    ? s.recipe.steps.map((st) => ({ ...st }))
    : [];

  if (lower.includes("lower brew temperature") || lower.includes("temperature by 2")) {
    waterTempC = Math.max(85, Number(waterTempC) - 2);
  } else if (lower.includes("shorter bloom") && steps.length > 1) {
    steps[1] = { ...steps[1], at_s: Math.max(steps[0].at_s + 5, steps[1].at_s - 10) };
  } else if (lower.includes("slightly longer bloom") && steps.length > 1) {
    steps[1] = { ...steps[1], at_s: steps[1].at_s + 10 };
  } else if (lower.includes("finer grind")) {
    // Keep water_g; note carries grind suggestion cleanly
  }

  return {
    form: {
      dripper,
      filter: s.hardware?.filter || DEFAULT_SETUP.filter,
      filter_shape: s.hardware?.filter_shape || (dripper === "origami" ? "wave" : "cone"),
      roaster: s.bean?.roaster || "",
      origin: s.bean?.origin || "",
      process: s.bean?.process || "",
      roast_level: s.bean?.roast_level || "light",
      water: s.water?.name || DEFAULT_SETUP.water,
      dose_g: s.recipe?.dose_g ?? DEFAULT_SETUP.dose_g,
      water_g: waterG,
      water_temp_c: waterTempC,
    },
    steps,
    appliedSuggestion: topText,
  };
}

export default function BrewsPage() {
  const location = useLocation();
  const [brews, setBrews] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState(DEFAULT_SETUP);
  const [plannedSteps, setPlannedSteps] = useState([]);
  const [appliedSuggestion, setAppliedSuggestion] = useState("");
  const [videoFile, setVideoFile] = useState(null);
  const [bedFile, setBedFile] = useState(null);
  const [creating, setCreating] = useState(false);

  async function refresh({ silent = false } = {}) {
    if (!silent) setLoading(true);
    setError("");
    try {
      const items = await listBrews();
      setBrews(items);
    } catch (err) {
      setError(err.message);
    } finally {
      if (!silent) setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  useEffect(() => {
    const sourceBrew = location.state?.brewAgainFrom;
    if (!sourceBrew) return;
    const prefill = applyTopSuggestionToSetup(sourceBrew);
    setForm(prefill.form);
    setPlannedSteps(prefill.steps);
    setAppliedSuggestion(prefill.appliedSuggestion);
    setShowNew(true);
  }, [location.state]);

  useEffect(() => {
    const hasPending = brews.some(
      (b) => b.job_status === "queued" || b.job_status === "running",
    );
    if (!hasPending) return;
    const timer = setInterval(() => {
      refresh({ silent: true });
    }, 2500);
    return () => clearInterval(timer);
  }, [brews]);

  async function handleRetry(brewId) {
    setError("");
    try {
      await startAnalysis(brewId, {});
      await refresh({ silent: true });
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreate(e) {
    e.preventDefault();
    setCreating(true);
    setError("");
    try {
      const created = await createBrew({
        setup: {
          hardware: {
            dripper: form.dripper,
            filter: form.filter,
            filter_shape: form.filter_shape,
            grinder: "comandante_c40",
            grind_setting: "22 clicks",
            kettle: "fellow_stagg_ekg",
          },
          bean: {
            roaster: form.roaster,
            origin: form.origin,
            process: form.process,
            roast_level: form.roast_level,
          },
          water: { name: form.water, tds_ppm: 130 },
          recipe: {
            dose_g: Number(form.dose_g),
            water_g: Number(form.water_g),
            water_temp_c: Number(form.water_temp_c),
            steps: plannedSteps,
          },
        },
      });
      if (videoFile) {
        await uploadBrewMedia(created.brew_id, "raw_video", videoFile);
      }
      if (bedFile) {
        await uploadBrewMedia(created.brew_id, "bed_photo", bedFile);
      }
      setShowNew(false);
      setPlannedSteps([]);
      setAppliedSuggestion("");
      await refresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setCreating(false);
    }
  }

  return (
    <section>
      <div className="section-head">
        <div>
          <div className="section-kicker">Brew Notebook · Mac LAN Workspace</div>
          <h1 className="section-title">Recorded Pour-Over Sessions</h1>
        </div>
        <button
          type="button"
          className="btn primary"
          onClick={() => setShowNew((v) => !v)}
        >
          {showNew ? "Close Form" : "+ New Brew Upload"}
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {showNew && (
        <form className="card" onSubmit={handleCreate} style={{ marginBottom: 20 }}>
          <div className="section-kicker" style={{ marginBottom: 10 }}>
            Manual / Desktop Upload
          </div>
          {appliedSuggestion && (
            <div
              style={{
                marginBottom: 12,
                padding: "8px 10px",
                borderRadius: 6,
                border: "1px solid var(--line-2)",
                fontSize: 13,
              }}
            >
              <strong>Brew again · Top suggestion applied:</strong> {appliedSuggestion}
            </div>
          )}
          <div className="grid-2" style={{ marginBottom: 12 }}>
            <div>
              <label>Dripper</label>
              <select
                value={form.dripper}
                onChange={(e) => {
                  const dripper = e.target.value;
                  setForm((f) => ({
                    ...f,
                    dripper,
                    filter_shape: dripper === "origami" ? f.filter_shape : "cone",
                  }));
                }}
              >
                <option value="origami">Origami</option>
                <option value="v60">Hario V60</option>
                <option value="hario_switch">Hario Switch</option>
              </select>
            </div>
            <div>
              <label>Filter Shape</label>
              <select
                value={form.filter_shape}
                disabled={form.dripper !== "origami"}
                onChange={(e) => setForm((f) => ({ ...f, filter_shape: e.target.value }))}
              >
                <option value="cone">cone</option>
                <option value="wave">wave</option>
              </select>
            </div>
            <div>
              <label>Roaster</label>
              <input value={form.roaster} onChange={(e) => setForm((f) => ({ ...f, roaster: e.target.value }))} />
            </div>
            <div>
              <label>Origin</label>
              <input value={form.origin} onChange={(e) => setForm((f) => ({ ...f, origin: e.target.value }))} />
            </div>
            <div>
              <label>Video (H.264 MP4/MOV)</label>
              <input type="file" accept="video/*" onChange={(e) => setVideoFile(e.target.files?.[0] || null)} />
            </div>
            <div>
              <label>Spent Bed Photo (JPG/PNG)</label>
              <input type="file" accept="image/*" onChange={(e) => setBedFile(e.target.files?.[0] || null)} />
            </div>
          </div>
          <button type="submit" className="btn primary" disabled={creating}>
            {creating ? "Uploading…" : "Create Brew"}
          </button>
        </form>
      )}

      {loading ? (
        <div className="card">Loading brews…</div>
      ) : brews.length === 0 ? (
        <div className="card">
          <p style={{ margin: 0, color: "var(--muted)" }}>
            No brews recorded yet. Capture on iPhone or click “+ New Brew Upload” above.
          </p>
        </div>
      ) : (
        <div className="card" style={{ padding: 0, overflowX: "auto" }}>
          <table className="table">
            <thead>
              <tr>
                <th>Brew</th>
                <th>Dripper</th>
                <th>Bean</th>
                <th>Analysis</th>
                <th>Rating</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {brews.map((b) => (
                <tr key={b.brew_id}>
                  <td>
                    <div style={{ fontWeight: 600 }}>{b.label}</div>
                    <div className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>
                      {b.brew_id}
                    </div>
                  </td>
                  <td>
                    <span className="pill">{b.dripper || "—"}</span>
                  </td>
                  <td>{b.bean_summary}</td>
                  <td>
                    <span
                      className={`pill ${
                        b.job_status === "succeeded"
                          ? "ok"
                          : b.job_status === "failed"
                            ? "bad"
                            : b.job_status === "running" || b.job_status === "queued"
                              ? "warn"
                              : ""
                      }`}
                    >
                      {b.job_status === "running" && b.analysis_progress != null
                        ? `analysing ${Math.round(b.analysis_progress * 100)}%`
                        : b.job_status === "succeeded" && b.has_brew_note
                          ? "note ready"
                          : b.job_status}
                    </span>
                  </td>
                  <td className="mono">
                    {b.overall_rating ? `${b.overall_rating}/9` : "—"}
                  </td>
                  <td>
                    <div style={{ display: "flex", gap: 6 }}>
                      {b.job_status === "failed" && (
                        <button
                          type="button"
                          className="btn small primary"
                          onClick={() => handleRetry(b.brew_id)}
                        >
                          Retry
                        </button>
                      )}
                      <Link className="btn small" to={`/brews/${b.brew_id}/prompt`}>
                        Prompt
                      </Link>
                      <Link className="btn small primary" to={`/brews/${b.brew_id}`}>
                        Inspect
                      </Link>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
