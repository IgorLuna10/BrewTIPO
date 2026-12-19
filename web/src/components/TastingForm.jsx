import { useState } from "react";

const RATING_KEYS = [
  ["acidity", "Acidity"],
  ["sweetness", "Sweetness"],
  ["mouthfeel", "Mouthfeel"],
  ["clarity", "Clarity"],
  ["aftertaste", "Aftertaste"],
  ["overall", "Overall"],
];

export default function TastingForm({ setup, sensory, consent, onSave, saving }) {
  const [beverageG, setBeverageG] = useState(sensory?.result?.beverage_g ?? 210);
  const [tdsPercent, setTdsPercent] = useState(sensory?.result?.tds_percent ?? "");
  const [ratings, setRatings] = useState(
    sensory?.ratings ?? {
      scale: "1-9 liking",
      acidity: 7,
      sweetness: 7,
      mouthfeel: 6,
      clarity: 7,
      aftertaste: 7,
      overall: 7,
    },
  );
  const [defects, setDefects] = useState(
    sensory?.defects ?? { scale: "0-3 intensity", bitterness: 0, astringency: 0 },
  );
  const [notesText, setNotesText] = useState((sensory?.flavor_notes ?? []).join(", "));
  const [comments, setComments] = useState(sensory?.comments ?? "");
  const [datasetUse, setDatasetUse] = useState(consent?.dataset_use ?? false);

  const dose = setup?.recipe?.dose_g ?? null;
  const water = setup?.recipe?.water_g ?? null;
  const previewRatio = dose && water ? (water / dose).toFixed(2) : null;
  const parsedTds = tdsPercent === "" ? null : Number(tdsPercent);
  const previewEy =
    parsedTds && beverageG > 0 && dose ? ((parsedTds * beverageG) / dose).toFixed(2) : null;

  function handleSubmit(e) {
    e.preventDefault();
    onSave({
      taster_id: "igor",
      tasted_at: new Date().toISOString(),
      blind: false,
      beverage_g: Number(beverageG),
      tds_percent: parsedTds,
      ratings: { ...ratings, scale: "1-9 liking" },
      defects: { ...defects, scale: "0-3 intensity" },
      flavor_notes: notesText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      comments,
      dataset_use: datasetUse,
    });
  }

  return (
    <form className="card" onSubmit={handleSubmit}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
        <div>
          <div className="section-kicker">SCA CVA 1–9 Liking + Defects</div>
          <h2 style={{ margin: "2px 0 0", fontSize: 18 }}>Coffee Tasting & Dataset Consent</h2>
        </div>
        <button type="submit" className="btn primary" disabled={saving}>
          {saving ? "Saving…" : "Save Tasting Log"}
        </button>
      </div>

      <div className="grid-2" style={{ marginBottom: 14 }}>
        <div>
          <label htmlFor="beverage-g">Beverage Weight (g)</label>
          <input
            id="beverage-g"
            type="number"
            step="0.1"
            min="1"
            className="mono"
            value={beverageG}
            onChange={(e) => setBeverageG(Number(e.target.value))}
            required
          />
        </div>
        <div>
          <label htmlFor="tds-pct">TDS % (optional)</label>
          <input
            id="tds-pct"
            type="number"
            step="0.01"
            min="0.1"
            max="25"
            className="mono"
            placeholder="e.g. 1.38"
            value={tdsPercent}
            onChange={(e) => setTdsPercent(e.target.value)}
          />
        </div>
      </div>

      <div style={{ display: "flex", gap: 10, marginBottom: 16, flexWrap: "wrap" }}>
        <span className="pill">
          Computed Brew Ratio: {previewRatio ? `1:${previewRatio}` : "—"}
        </span>
        <span className="pill">
          Extraction Yield: {previewEy ? `${previewEy}%` : "—"}
        </span>
      </div>

      <div className="grid-2" style={{ marginBottom: 16 }}>
        {RATING_KEYS.map(([key, label]) => (
          <div key={key}>
            <label htmlFor={`rate-${key}`}>
              {label}: <span className="mono">{ratings[key]}/9</span>
            </label>
            <input
              id={`rate-${key}`}
              type="range"
              min="1"
              max="9"
              step="1"
              value={ratings[key]}
              onChange={(e) =>
                setRatings((prev) => ({ ...prev, [key]: Number(e.target.value) }))
              }
            />
          </div>
        ))}
      </div>

      <div className="grid-2" style={{ marginBottom: 14 }}>
        <div>
          <label htmlFor="def-bit">Bitterness (0–3): {defects.bitterness}</label>
          <input
            id="def-bit"
            type="range"
            min="0"
            max="3"
            step="1"
            value={defects.bitterness}
            onChange={(e) =>
              setDefects((prev) => ({ ...prev, bitterness: Number(e.target.value) }))
            }
          />
        </div>
        <div>
          <label htmlFor="def-ast">Astringency (0–3): {defects.astringency}</label>
          <input
            id="def-ast"
            type="range"
            min="0"
            max="3"
            step="1"
            value={defects.astringency}
            onChange={(e) =>
              setDefects((prev) => ({ ...prev, astringency: Number(e.target.value) }))
            }
          />
        </div>
      </div>

      <div style={{ marginBottom: 12 }}>
        <label htmlFor="flavor-notes">Flavor Notes (comma-separated)</label>
        <input
          id="flavor-notes"
          value={notesText}
          onChange={(e) => setNotesText(e.target.value)}
          placeholder="bergamot, jasmine, peach"
        />
      </div>

      <div style={{ marginBottom: 14 }}>
        <label htmlFor="tasting-comments">Tasting Comments</label>
        <textarea
          id="tasting-comments"
          rows={3}
          value={comments}
          onChange={(e) => setComments(e.target.value)}
        />
      </div>

      <label style={{ display: "inline-flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
        <input
          type="checkbox"
          style={{ width: "auto" }}
          checked={datasetUse}
          onChange={(e) => setDatasetUse(e.target.checked)}
        />
        <span>Consent to export this brew (audio-stripped) into commercial-safe BrewDataset/</span>
      </label>
    </form>
  );
}
