import { useState } from "react";
import { Link } from "react-router-dom";

const CATEGORY_CATALOG = {
  dripper: ["Origami", "Hario V60", "Hario Switch", "other"],
  filter_shape: ["cone", "wave"],
  kettle: ["Fellow Stagg EKG", "Hario Buono", "other gooseneck"],
  scale: ["Acaia", "Timemore", "Hario", "other"],
};

function formatTime(seconds) {
  if (seconds == null) return "unknown";
  const total = Math.max(0, Math.round(seconds));
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export default function BrewNoteCard({
  brewId,
  brewNote,
  detectedEquipment = [],
  jobStatus,
  needsManualPrompts = false,
  onSaveEquipment,
  savingEquipment,
  onSuggestionFeedback,
  onBrewAgain,
}) {
  const [editingIndex, setEditingIndex] = useState(null);
  const [draftLabel, setDraftLabel] = useState("");

  function openEditor(idx, item) {
    setEditingIndex(idx);
    setDraftLabel(item.label === "unknown" ? "" : item.label);
  }

  async function submitCorrection(e) {
    e.preventDefault();
    const cleaned = draftLabel.trim();
    if (!cleaned || editingIndex == null) return;
    const updated = detectedEquipment.map((item, idx) =>
      idx === editingIndex
        ? { ...item, label: cleaned, confidence: 1.0, source: "user" }
        : item,
    );
    await onSaveEquipment(updated);
    setEditingIndex(null);
    setDraftLabel("");
  }

  const editingItem = editingIndex != null ? detectedEquipment[editingIndex] : null;
  const quickChoices = editingItem ? CATEGORY_CATALOG[editingItem.category] || [] : [];

  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 12,
        }}
      >
        <div>
          <div className="section-kicker">Equipment & Extraction Method</div>
          <h2 style={{ margin: "2px 0 0", fontSize: 18 }}>Brew note</h2>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          {brewNote && <span className="pill">{brewNote.generated_by}</span>}
          {onBrewAgain && (
            <button type="button" className="btn small primary" onClick={onBrewAgain}>
              Brew again
            </button>
          )}
        </div>
      </div>

      {needsManualPrompts && brewId && (
        <div
          style={{
            marginBottom: 12,
            padding: "8px 10px",
            borderRadius: 6,
            border: "1px solid var(--warn, #b45309)",
            fontSize: 13,
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 8,
          }}
        >
          <span>Automatic gear detection had low confidence. Manual prompting is available.</span>
          <Link className="btn small" to={`/brews/${brewId}/prompt`}>
            Edit Prompts
          </Link>
        </div>
      )}

      <div style={{ marginBottom: 14 }}>
        <div className="section-kicker" style={{ marginBottom: 6 }}>
          Detected Gear (tap chip to correct)
        </div>
        {detectedEquipment.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--muted)" }}>
            No equipment detected yet.
          </div>
        ) : (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {detectedEquipment.map((item, idx) => {
              const isUnknown = item.label === "unknown";
              const isUser = item.source === "user";
              return (
                <button
                  key={`${item.category}-${idx}`}
                  type="button"
                  className={`pill ${isUnknown ? "warn" : isUser ? "ok" : ""}`}
                  style={{ cursor: "pointer", border: "1px solid var(--line-2)" }}
                  onClick={() => openEditor(idx, item)}
                >
                  <span>{item.category.replace("_", " ")}:</span>{" "}
                  <strong>{item.label}</strong>{" "}
                  <span className="mono" style={{ opacity: 0.75 }}>
                    {isUser ? "user" : `${Math.round(item.confidence * 100)}%`}
                  </span>
                </button>
              );
            })}
          </div>
        )}

        {editingItem && (
          <form
            onSubmit={submitCorrection}
            style={{
              marginTop: 10,
              padding: 12,
              background: "var(--bg-soft, #f7f7f8)",
              border: "1px solid var(--line)",
              borderRadius: 6,
            }}
          >
            <div style={{ fontSize: 13, marginBottom: 8 }}>
              Correct <strong>{editingItem.category.replace("_", " ")}</strong>
            </div>
            {quickChoices.length > 0 && (
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
                {quickChoices.map((choice) => (
                  <button
                    key={choice}
                    type="button"
                    className="btn small"
                    onClick={() => setDraftLabel(choice)}
                  >
                    {choice}
                  </button>
                ))}
              </div>
            )}
            <div style={{ display: "flex", gap: 8 }}>
              <input
                value={draftLabel}
                onChange={(e) => setDraftLabel(e.target.value)}
                placeholder="Enter equipment label"
              />
              <button
                type="submit"
                className="btn primary small"
                disabled={savingEquipment || !draftLabel.trim()}
              >
                {savingEquipment ? "Saving…" : "Save"}
              </button>
              <button
                type="button"
                className="btn small"
                onClick={() => setEditingIndex(null)}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </div>

      {!brewNote ? (
        <div style={{ fontSize: 13.5, color: "var(--muted)" }}>
          {jobStatus === "queued" || jobStatus === "running"
            ? "Analysis is running… Brew note will appear automatically when it finishes."
            : "Upload or analyze a brew video to generate the brew note."}
        </div>
      ) : (
        <>
          <p style={{ margin: "0 0 14px", fontSize: 14.5, lineHeight: 1.5 }}>
            {brewNote.summary}
          </p>

          <div className="grid-2">
            <div>
              <div className="section-kicker" style={{ marginBottom: 6 }}>
                Method Timeline
              </div>
              {brewNote.timeline.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--muted)" }}>
                  No measurable timeline events.
                </div>
              ) : (
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13.5 }}>
                  {brewNote.timeline.map((step, idx) => (
                    <li key={`${step.event}-${idx}`} style={{ marginBottom: 6 }}>
                      <span className="mono">{formatTime(step.start_s)}</span>{" "}
                      <span>{step.detail || step.event}</span>{" "}
                      <span
                        className={`pill ${
                          step.tag === "measured" ? "ok" : step.tag === "unknown" ? "warn" : ""
                        }`}
                        style={{ fontSize: 11, padding: "1px 6px" }}
                      >
                        {step.tag}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div>
              <div className="section-kicker" style={{ marginBottom: 6 }}>
                Suggestions
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13.5 }}>
                {brewNote.suggestions.map((sug, idx) => (
                  <li key={idx} style={{ marginBottom: 8 }}>
                    <div>{sug.text}</div>
                    <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 3 }}>
                      {sug.based_on.map((fact) => (
                        <span
                          key={fact}
                          className="mono"
                          style={{
                            fontSize: 11,
                            color: "var(--muted)",
                            border: "1px solid var(--line)",
                            borderRadius: 4,
                            padding: "1px 5px",
                          }}
                        >
                          {fact}
                        </span>
                      ))}
                    </div>
                    {onSuggestionFeedback && (
                      <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                        <button
                          type="button"
                          className={`btn small ${sug.helpful === true ? "primary" : ""}`}
                          onClick={() =>
                            onSuggestionFeedback(idx, sug.helpful === true ? null : true)
                          }
                        >
                          Helpful
                        </button>
                        <button
                          type="button"
                          className={`btn small ${sug.helpful === false ? "primary" : ""}`}
                          onClick={() =>
                            onSuggestionFeedback(idx, sug.helpful === false ? null : false)
                          }
                        >
                          Not helpful
                        </button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {brewNote.plan_vs_actual?.length > 0 && (
            <div style={{ marginTop: 14, paddingTop: 12, borderTop: "1px solid var(--line)" }}>
              <div className="section-kicker" style={{ marginBottom: 6 }}>
                Plan vs Actual
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                {brewNote.plan_vs_actual.map((line, idx) => (
                  <li key={idx} style={{ marginBottom: 4 }}>
                    {line}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {brewNote.bean_comparison && (
            <div style={{ marginTop: 14, paddingTop: 12, borderTop: "1px solid var(--line)" }}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: 6,
                }}
              >
                <div className="section-kicker">
                  Since Last Brew ({brewNote.bean_comparison.previous_brew_label || brewNote.bean_comparison.previous_brew_id})
                </div>
                {brewNote.bean_comparison.overall_score_delta != null && (
                  <span
                    className={`pill ${
                      brewNote.bean_comparison.overall_score_delta > 0
                        ? "ok"
                        : brewNote.bean_comparison.overall_score_delta < 0
                          ? "bad"
                          : ""
                    }`}
                  >
                    Score{" "}
                    {brewNote.bean_comparison.overall_score_delta > 0
                      ? `+${brewNote.bean_comparison.overall_score_delta}`
                      : brewNote.bean_comparison.overall_score_delta}
                  </span>
                )}
              </div>
              {brewNote.bean_comparison.changes?.length > 0 ? (
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                  {brewNote.bean_comparison.changes.map((chg, idx) => (
                    <li key={idx} style={{ marginBottom: 4 }}>
                      {chg}
                    </li>
                  ))}
                </ul>
              ) : (
                <div style={{ fontSize: 13, color: "var(--muted)" }}>
                  Same parameters as previous brew of this bean.
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
