import { useState } from "react";

const PHASES = [
  "setup",
  "rinse",
  "dose",
  "bloom",
  "pour_pulse",
  "immersion_steep",
  "swirl",
  "drawdown",
  "finished",
];

export default function PhaseEditor({ steps, currentTimeS, onSave, saving }) {
  const [rows, setRows] = useState(steps || []);

  function updateRow(idx, patch) {
    setRows((prev) =>
      prev.map((row, i) => {
        if (i !== idx) return row;
        const next = { ...row, ...patch, source: "user" };
        if (!Number.isFinite(next.start_s) || next.start_s < 0) next.start_s = 0;
        if (!Number.isFinite(next.end_s) || next.end_s < next.start_s) {
          next.end_s = next.start_s;
        }
        return next;
      }),
    );
  }

  function addRow() {
    const lastEnd = rows.length ? rows[rows.length - 1].end_s : Number(currentTimeS.toFixed(1));
    setRows((prev) => [
      ...prev,
      {
        phase: "pour_pulse",
        start_s: lastEnd,
        end_s: Number((lastEnd + 10).toFixed(1)),
        source: "user",
        water_added_g: null,
        avg_flow_gs: null,
        avg_pour_height_cm: null,
        pour_pattern: null,
        valve_state: "closed",
        swirl_detected: null,
      },
    ]);
  }

  function removeRow(idx) {
    setRows((prev) => prev.filter((_, i) => i !== idx));
  }

  return (
    <div className="bt-card" style={{ padding: 14, overflow: "hidden" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 10,
          flexWrap: "wrap",
          marginBottom: 14,
        }}
      >
        <div style={{ minWidth: 0 }}>
          <div className="kicker">User-Corrected Ground Truth</div>
          <h2 className="font-display" style={{ margin: "2px 0 0", fontSize: 18 }}>
            Phase Timeline
          </h2>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="bt-btn sm" onClick={addRow}>
            + Add phase
          </button>
          <button
            type="button"
            className="bt-btn sm yellow"
            disabled={saving}
            onClick={() =>
              onSave(
                rows.map((r) => {
                  const s = Number.isFinite(r.start_s) ? Math.max(0, r.start_s) : 0;
                  const e = Number.isFinite(r.end_s) ? Math.max(s, r.end_s) : s;
                  return { ...r, start_s: s, end_s: e };
                }),
              )
            }
          >
            {saving ? "Saving…" : "Save phases"}
          </button>
        </div>
      </div>

      {rows.length === 0 ? (
        <div
          style={{
            padding: "18px 12px",
            textAlign: "center",
            fontSize: 13.5,
            color: "var(--ink-soft)",
            border: "2px dashed var(--ink)",
            borderRadius: 12,
          }}
        >
          No phases yet — tap “+ Add phase” or run analysis to seed phases.
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {rows.map((row, idx) => (
            <div
              key={idx}
              style={{
                background: "var(--paper)",
                border: "2px solid var(--ink)",
                borderRadius: 14,
                padding: 12,
                display: "flex",
                flexDirection: "column",
                gap: 10,
                minWidth: 0,
              }}
            >
              {/* Row 1: Phase selector + source badge + delete */}
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  minWidth: 0,
                }}
              >
                <select
                  aria-label={`Phase ${idx + 1}`}
                  className="bt-select"
                  style={{ flex: 1, minWidth: 0, minHeight: 42, padding: "6px 10px" }}
                  value={row.phase}
                  onChange={(e) => updateRow(idx, { phase: e.target.value })}
                >
                  {PHASES.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
                <span
                  className={`bt-pill ${row.source === "user" ? "mint" : ""}`}
                  style={{ fontSize: 11.5, padding: "3px 9px", flexShrink: 0 }}
                >
                  {row.source}
                </span>
                <button
                  type="button"
                  className="bt-btn sm"
                  aria-label={`Remove phase ${idx + 1}`}
                  style={{
                    minWidth: 40,
                    minHeight: 40,
                    padding: "4px 10px",
                    background: "#ffe2df",
                    flexShrink: 0,
                  }}
                  onClick={() => removeRow(idx)}
                >
                  ✕
                </button>
              </div>

              {/* Row 2: Start (s) & End (s) side-by-side, strictly bounded */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(2, minmax(0, 1fr))",
                  gap: 8,
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <label className="bt-label" style={{ marginBottom: 4 }}>
                    Start (s)
                  </label>
                  <div style={{ display: "flex", gap: 4, minWidth: 0 }}>
                    <input
                      type="number"
                      step="0.1"
                      min="0"
                      className="bt-input font-mono"
                      style={{ flex: 1, minWidth: 0, minHeight: 42, padding: "6px 8px" }}
                      value={row.start_s}
                      onChange={(e) => updateRow(idx, { start_s: Number(e.target.value) })}
                    />
                    <button
                      type="button"
                      className="bt-btn sm"
                      style={{ minHeight: 42, padding: "4px 9px", flexShrink: 0 }}
                      title="Set start to current video time"
                      onClick={() => updateRow(idx, { start_s: Number(currentTimeS.toFixed(1)) })}
                    >
                      @t
                    </button>
                  </div>
                </div>

                <div style={{ minWidth: 0 }}>
                  <label className="bt-label" style={{ marginBottom: 4 }}>
                    End (s)
                  </label>
                  <div style={{ display: "flex", gap: 4, minWidth: 0 }}>
                    <input
                      type="number"
                      step="0.1"
                      min="0"
                      className="bt-input font-mono"
                      style={{ flex: 1, minWidth: 0, minHeight: 42, padding: "6px 8px" }}
                      value={row.end_s}
                      onChange={(e) => updateRow(idx, { end_s: Number(e.target.value) })}
                    />
                    <button
                      type="button"
                      className="bt-btn sm"
                      style={{ minHeight: 42, padding: "4px 9px", flexShrink: 0 }}
                      title="Set end to current video time"
                      onClick={() => updateRow(idx, { end_s: Number(currentTimeS.toFixed(1)) })}
                    >
                      @t
                    </button>
                  </div>
                </div>
              </div>

              {/* Row 3: Valve state */}
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <label className="bt-label" style={{ margin: 0, flexShrink: 0 }}>
                  Valve
                </label>
                <select
                  aria-label={`Valve state for phase ${idx + 1}`}
                  className="bt-select"
                  style={{ flex: 1, minWidth: 0, minHeight: 40, padding: "5px 10px" }}
                  value={row.valve_state || ""}
                  onChange={(e) =>
                    updateRow(idx, { valve_state: e.target.value || null })
                  }
                >
                  <option value="">— (open dripper)</option>
                  <option value="closed">closed</option>
                  <option value="open">open</option>
                </select>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
