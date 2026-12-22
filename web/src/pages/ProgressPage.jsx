import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { getBrew, getJobStatus, startAnalysis, uploadBrewMedia } from "../api/client.js";
import { CheckIcon, CompactPourIcon } from "../components/Icons.jsx";

function stepStateForProgress(uploadPct, job) {
  const status = job?.status || "queued";
  const stage = job?.stage || "";
  const pct = job?.progress || 0;

  if (uploadPct < 100) {
    return {
      overallPct: Math.round(uploadPct * 0.25),
      headline: "uploading your brew…",
      steps: [
        { title: "Upload", sub: `${Math.round(uploadPct)}% sent · keep tab open`, state: "active" },
        { title: "Remove audio", sub: "Voices never stored", state: "pending" },
        { title: "Track dripper and water", sub: "Waiting for upload", state: "pending" },
        { title: "Find pour phases", sub: "", state: "pending" },
        { title: "Write brew note", sub: "", state: "pending" },
      ],
    };
  }

  if (status === "succeeded") {
    return {
      overallPct: 100,
      headline: "your brew story is ready!",
      steps: [
        { title: "Upload", sub: "Video saved", state: "done" },
        { title: "Remove audio", sub: "Voices never stored", state: "done" },
        { title: "Track dripper and water", sub: "Complete", state: "done" },
        { title: "Find pour phases", sub: "Complete", state: "done" },
        { title: "Write brew note", sub: "Complete", state: "done" },
      ],
    };
  }

  const trackingActive = pct < 0.78 || stage.includes("tracking") || stage.includes("decoding") || stage.includes("prompt");
  const phasesActive = !trackingActive && pct < 0.88;
  const noteActive = !trackingActive && !phasesActive;

  let headline = "tracking the pour…";
  if (stage === "queued" || stage === "starting") {
    headline = "starting analysis…";
  } else if (stage === "decoding_video" || stage === "locating_dripper") {
    headline = "locating your dripper…";
  } else if (stage === "stabilizing_dripper" || stage === "locking_coffee_bed") {
    headline = "locking onto the coffee bed…";
  } else if (stage === "mapping_water_impacts") {
    headline = "mapping where water landed…";
  } else if (stage === "classifying_pour_patterns" || stage === "rendering_pour_map") {
    headline = "building your pour map…";
  } else if (stage === "auto_prompting" || stage === "initializing_tracker") {
    headline = "finding dripper and kettle…";
  } else if (stage === "rendering_overlay") {
    headline = "rendering pour overlay…";
  } else if (noteActive) {
    headline = "writing your brew note…";
  } else if (phasesActive) {
    headline = "finding pour phases…";
  }

  return {
    overallPct: Math.max(26, Math.min(99, Math.round(25 + pct * 75))),
    headline,
    steps: [
      { title: "Upload", sub: "Video received", state: "done" },
      { title: "Remove audio", sub: "Voices never stored", state: "done" },
      {
        title: "Track dripper and water",
        sub: trackingActive ? "Working on it now" : "Complete",
        state: trackingActive ? "active" : "done",
      },
      {
        title: "Find pour phases",
        sub: phasesActive ? "Working on it now" : noteActive ? "Complete" : "",
        state: phasesActive ? "active" : noteActive ? "done" : "pending",
      },
      {
        title: "Write brew note",
        sub: noteActive ? "Working on it now" : "",
        state: noteActive ? "active" : "pending",
      },
    ],
  };
}

export default function ProgressPage() {
  const { id } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const startedUploadRef = useRef(false);

  const [uploadPct, setUploadPct] = useState(location.state?.pendingFile ? 0 : 100);
  const [job, setJob] = useState(null);
  const [trackerName, setTrackerName] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const file = location.state?.pendingFile;
    if (!file || startedUploadRef.current) return;
    startedUploadRef.current = true;

    uploadBrewMedia(id, "raw_video", file, {
      onProgress: (fraction) => setUploadPct(Math.round(fraction * 100)),
    })
      .then(() => {
        setUploadPct(100);
        return getBrew(id);
      })
      .then((detail) => {
        setTrackerName(detail.tracker_name || null);
        setJob(detail.latest_job || null);
        if (detail.latest_job?.status === "succeeded") {
          navigate(`/brews/${id}`, { replace: true });
        } else if (detail.latest_job?.status === "failed") {
          setError(detail.latest_job.error || "Analysis failed.");
        }
      })
      .catch((err) => {
        setError(err.message);
      });
  }, [id, location.state, navigate]);

  useEffect(() => {
    if (uploadPct < 100 || error) return;
    let active = true;

    async function poll() {
      try {
        if (job?.job_id) {
          const updated = await getJobStatus(job.job_id);
          if (!active) return;
          setJob(updated);
          if (updated.status === "succeeded") {
            navigate(`/brews/${id}`, { replace: true });
          } else if (updated.status === "failed") {
            setError(updated.error || "Analysis failed.");
          }
        } else {
          const detail = await getBrew(id);
          if (!active) return;
          setTrackerName(detail.tracker_name || null);
          setJob(detail.latest_job || null);
          if (detail.latest_job?.status === "succeeded") {
            navigate(`/brews/${id}`, { replace: true });
          } else if (detail.latest_job?.status === "failed") {
            setError(detail.latest_job.error || "Analysis failed.");
          }
        }
      } catch {
        // Ignore transient poll glitches
      }
    }

    poll();
    const timer = setInterval(poll, 2000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [id, uploadPct, job?.job_id, error, navigate]);

  async function handleRetry() {
    setError("");
    try {
      const next = await startAnalysis(id, {});
      setJob(next);
    } catch (err) {
      setError(err.message);
    }
  }

  const view = stepStateForProgress(uploadPct, job);
  const isPourMap = Boolean(trackerName && trackerName.startsWith("pour_map:"));
  const isSam2 = Boolean(trackerName && trackerName.includes("sam2"));
  const trackerPillLabel = isPourMap
    ? "Pour Map tracker"
    : isSam2
      ? "SAM 2.1 tracker"
      : trackerName === "mock_tracker"
        ? "Cloud analyzer"
        : "Pour Map engine";

  return (
    <div className="cobalt-screen">
      <div className="cobalt-screen-inner" style={{ maxWidth: 560 }}>
        <div>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 8,
            marginBottom: 18,
          }}
        >
          <span className="font-display" style={{ fontSize: 20, color: "#FFFFFF" }}>
            BrewTIPO
          </span>
          <span className={`bt-pill ${isPourMap || isSam2 ? "mint" : "yellow"}`} style={{ fontSize: 12.5 }}>
            {trackerPillLabel}
          </span>
        </div>

        <div style={{ display: "flex", justifyContent: "center", marginBottom: 4 }}>
          <CompactPourIcon size={86} color="#FFFFFF" />
        </div>

        <div style={{ textAlign: "center", marginBottom: 16 }}>
          <div className="font-display" style={{ fontSize: 64, lineHeight: 1 }}>
            {view.overallPct}%
          </div>
          <div className="font-hand" style={{ fontSize: 28, marginTop: 4 }}>
            {view.headline}
          </div>
        </div>

        <div className="progress-track" style={{ marginBottom: 20 }}>
          <div className="progress-fill" style={{ width: `${view.overallPct}%` }} />
        </div>

        {error && (
          <div className="bt-error" style={{ marginBottom: 14 }}>
            <div>{error}</div>
            <button
              type="button"
              className="bt-btn yellow sm"
              style={{ marginTop: 10 }}
              onClick={handleRetry}
            >
              Retry analysis
            </button>
          </div>
        )}

        <div className="bt-card" style={{ padding: "18px 16px" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            {view.steps.map((step) => (
              <div key={step.title} style={{ display: "flex", alignItems: "center", gap: 14 }}>
                {step.state === "done" ? (
                  <span
                    style={{
                      width: 30,
                      height: 30,
                      borderRadius: "50%",
                      background: "var(--mint)",
                      border: "2.5px solid var(--ink)",
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      flexShrink: 0,
                    }}
                  >
                    <CheckIcon size={15} color="#16140F" />
                  </span>
                ) : step.state === "active" ? (
                  <span
                    style={{
                      width: 30,
                      height: 30,
                      borderRadius: "50%",
                      background: "var(--yellow)",
                      border: "2.5px solid var(--ink)",
                      display: "inline-flex",
                      alignItems: "center",
                      justifyContent: "center",
                      flexShrink: 0,
                    }}
                  >
                    <span
                      style={{
                        width: 8,
                        height: 8,
                        borderRadius: "50%",
                        background: "var(--ink)",
                      }}
                    />
                  </span>
                ) : (
                  <span
                    style={{
                      width: 30,
                      height: 30,
                      borderRadius: "50%",
                      border: "2.5px dashed var(--ink-soft)",
                      display: "inline-block",
                      flexShrink: 0,
                    }}
                  />
                )}

                <div>
                  <div
                    style={{
                      fontWeight: 700,
                      fontSize: 15.5,
                      color: step.state === "pending" ? "var(--ink-soft)" : "var(--ink)",
                    }}
                  >
                    {step.title}
                  </div>
                  {step.sub && (
                    <div style={{ fontSize: 13, color: "var(--ink-soft)" }}>{step.sub}</div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div style={{ textAlign: "center", marginTop: 18 }}>
        <p style={{ margin: "0 0 12px", fontSize: 14, color: "rgba(255,255,255,0.9)" }}>
          Analysis keeps running on your server even if you lock your phone.
        </p>
        <Link
          to={`/brews/${id}`}
          style={{
            color: "#FFFFFF",
            fontWeight: 700,
            fontSize: 15,
            textDecoration: "underline",
          }}
        >
          See brew page now
        </Link>
      </div>
      </div>
    </div>
  );
}
