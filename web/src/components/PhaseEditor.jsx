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
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
        <div>
          <div className="section-kicker">User-Corrected Ground Truth</div>
          <h2 style={{ margin: "2px 0 0", fontSize: 18 }}>Phase Timeline</h2>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" className="btn small" onClick={addRow}>
            + Add Phase
          </button>
          <button
            type="button"
            className="btn small primary"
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
            {saving ? "Saving…" : "Save Phases"}
          </button>
        </div>
      </div>

      <table className="table">
        <thead>
          <tr>
            <th>Phase</th>
            <th>Start (s)</th>
            <th>End (s)</th>
            <th>Valve</th>
            <th>Source</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => (
            <tr key={idx}>
              <td>
                <select
                  value={row.phase}
                  onChange={(e) => updateRow(idx, { phase: e.target.value })}
                >
                  {PHASES.map((p) => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
                </select>
              </td>
              <td>
                <div style={{ display: "flex", gap: 4 }}>
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    className="mono"
                    value={row.start_s}
                    onChange={(e) => updateRow(idx, { start_s: Number(e.target.value) })}
                  />
                  <button
                    type="button"
                    className="btn small"
                    title="Set start to current video time"
                    onClick={() => updateRow(idx, { start_s: Number(currentTimeS.toFixed(1)) })}
                  >
                    @t
                  </button>
                </div>
              </td>
              <td>
                <div style={{ display: "flex", gap: 4 }}>
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    className="mono"
                    value={row.end_s}
                    onChange={(e) => updateRow(idx, { end_s: Number(e.target.value) })}
                  />
                  <button
                    type="button"
                    className="btn small"
                    title="Set end to current video time"
                    onClick={() => updateRow(idx, { end_s: Number(currentTimeS.toFixed(1)) })}
                  >
                    @t
                  </button>
                </div>
              </td>
              <td>
                <select
                  value={row.valve_state || ""}
                  onChange={(e) =>
                    updateRow(idx, { valve_state: e.target.value || null })
                  }
                >
                  <option value="">—</option>
                  <option value="closed">closed</option>
                  <option value="open">open</option>
                </select>
              </td>
              <td>
                <span className={`pill ${row.source === "user" ? "ok" : ""}`}>
                  {row.source}
                </span>
              </td>
              <td>
                <button type="button" className="btn small" onClick={() => removeRow(idx)}>
                  Remove
                </button>
              </td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr>
              <td colSpan={6} style={{ color: "var(--muted)", textAlign: "center" }}>
                No phases yet — click “+ Add Phase” or run analysis to seed phases.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
