import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  frameImageUrl,
  getBrew,
  listBrews,
  savePrompts,
  startAnalysis,
} from "../api/client.js";
import { ArrowLeftIcon } from "../components/Icons.jsx";
import PromptCanvas from "../components/PromptCanvas.jsx";

const PRESET_LABELS = [
  "kettle",
  "dripper",
  "paper_filter",
  "server",
  "scale",
];

export default function PromptPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [brew, setBrew] = useState(null);
  const [timeS, setTimeS] = useState(0);
  const [activeLabel, setActiveLabel] = useState("dripper");
  const [positive, setPositive] = useState(true);
  const [prompts, setPrompts] = useState([]);
  const [tracker, setTracker] = useState("sam2.1_hiera_small");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getBrew(id)
      .then((data) => {
        setBrew(data);
        setPrompts(data.prompts || []);
      })
      .catch((err) => setError(err.message));
  }, [id]);

  const activeFrame = Math.round(timeS * 10);
  const maxScrubS = Math.max(
    30,
    Math.ceil(brew?.total_brew_time_s || 240),
  );

  function handleAddPoint(label, point) {
    setPrompts((prev) => {
      const idx = prev.findIndex((p) => p.label === label && p.frame === activeFrame);
      if (idx >= 0) {
        return prev.map((p, i) =>
          i === idx ? { ...p, points: [...p.points, point] } : p,
        );
      }
      return [...prev, { label, frame: activeFrame, points: [point] }];
    });
  }

  function handleUndoLast() {
    setPrompts((prev) => {
      if (prev.length === 0) return prev;
      const copy = prev.map((p) => ({ ...p, points: [...p.points] }));
      const last = copy[copy.length - 1];
      last.points.pop();
      if (last.points.length === 0) {
        copy.pop();
      }
      return copy;
    });
  }

  async function handleReusePrevious() {
    setError("");
    try {
      const all = await listBrews();
      for (const item of all) {
        if (item.brew_id === id) continue;
        const other = await getBrew(item.brew_id);
        if (other.prompts && other.prompts.length > 0) {
          setPrompts(other.prompts);
          return;
        }
      }
      setError("No earlier brew with saved prompts found.");
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleAnalyze() {
    setBusy(true);
    setError("");
    try {
      await savePrompts(id, prompts);
      await startAnalysis(id, { tracker, analysis_fps: 10, tau: 0.8, n_samples: 8 });
      navigate(`/brews/${id}/progress`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", minHeight: "100dvh" }}>
      <div className="page-scroll no-nav">
        <header className="screen-header">
          <div className="screen-header-left">
            <button
              type="button"
              className="bt-icon-btn"
              aria-label="Back to brew"
              onClick={() => navigate(`/brews/${id}`)}
            >
              <ArrowLeftIcon size={20} />
            </button>
            <div>
              <h1 className="font-display" style={{ margin: 0, fontSize: 24 }}>
                SAM prompts
              </h1>
              <div className="font-hand" style={{ fontSize: 21, color: "var(--cobalt)" }}>
                tap objects to track
              </div>
            </div>
          </div>
          <button type="button" className="bt-btn sm" onClick={handleReusePrevious}>
            Reuse
          </button>
        </header>

        {error && <div className="bt-error">{error}</div>}

        <div className="bt-card" style={{ marginBottom: 14 }}>
          <label className="bt-label" htmlFor="frame-time">
            Frame {activeFrame} · {timeS.toFixed(1)}s
          </label>
          <input
            id="frame-time"
            type="range"
            className="bt-slider"
            min="0"
            max={maxScrubS}
            step="0.5"
            value={timeS}
            onChange={(e) => setTimeS(Number(e.target.value))}
          />

          <div style={{ marginTop: 10 }}>
            {brew?.media.some((m) => m.kind === "raw_video") ? (
              <PromptCanvas
                frameUrl={frameImageUrl(id, timeS)}
                prompts={prompts}
                activeFrame={activeFrame}
                activeLabel={activeLabel}
                positive={positive}
                onAddPoint={handleAddPoint}
              />
            ) : (
              <div style={{ padding: 24, textAlign: "center", color: "var(--ink-soft)" }}>
                Upload a video first before prompting frames.
              </div>
            )}
          </div>
        </div>

        <div className="bt-card" style={{ marginBottom: 14 }}>
          <div className="kicker" style={{ marginBottom: 8 }}>Object label</div>
          <div className="h-scroll" style={{ marginBottom: 12 }}>
            {PRESET_LABELS.map((lbl) => (
              <button
                key={lbl}
                type="button"
                className={`bt-pill tap ${activeLabel === lbl ? "yellow" : ""}`}
                onClick={() => setActiveLabel(lbl)}
              >
                {lbl}
              </button>
            ))}
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
            <button
              type="button"
              className={`bt-pill tap ${positive ? "mint" : ""}`}
              onClick={() => setPositive(true)}
            >
              + Foreground
            </button>
            <button
              type="button"
              className={`bt-pill tap ${!positive ? "red" : ""}`}
              onClick={() => setPositive(false)}
            >
              − Background
            </button>
            <button type="button" className="bt-pill tap" onClick={handleUndoLast}>
              Undo
            </button>
            <button type="button" className="bt-pill tap" onClick={() => setPrompts([])}>
              Clear
            </button>
          </div>

          <div style={{ marginBottom: 12 }}>
            <label className="bt-label" htmlFor="tracker-select">Tracker</label>
            <select
              id="tracker-select"
              className="bt-select"
              value={tracker}
              onChange={(e) => setTracker(e.target.value)}
            >
              <option value="sam2.1_hiera_small">SAM 2.1 Hiera Small (MPS)</option>
              <option value="sam2.1_hiera_base_plus">SAM 2.1 Hiera Base+ (MPS)</option>
              <option value="mock">Mock Tracker (Fast CPU Test)</option>
            </select>
          </div>

          <div className="kicker" style={{ marginBottom: 6 }}>
            Saved prompts ({prompts.length})
          </div>
          {prompts.length === 0 ? (
            <div style={{ fontSize: 13.5, color: "var(--ink-soft)" }}>
              Tap the dripper or kettle in the frame above.
            </div>
          ) : (
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13.5 }}>
              {prompts.map((p, idx) => (
                <li key={idx} className="font-mono">
                  {p.label} @ f{p.frame} ({p.points.length} pt)
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="sticky-footer-bar">
        <button
          type="button"
          className="bt-btn red full"
          disabled={busy || prompts.length === 0}
          onClick={handleAnalyze}
        >
          {busy ? "Queuing…" : "Save prompts & analyze"}
        </button>
      </div>
    </div>
  );
}
