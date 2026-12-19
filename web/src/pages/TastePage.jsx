import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { getBrew, saveSensory } from "../api/client.js";
import { ArrowLeftIcon, CupRatingIcon } from "../components/Icons.jsx";
import {
  dripperLabel,
  getDefaultDatasetConsent,
  getTasterName,
  ratingOutOfFive,
} from "../utils/brewHelpers.js";

const SWEETNESS_WORDS = ["dry", "subtle", "balanced", "honey", "syrupy"];
const ACIDITY_WORDS = ["flat", "soft", "juicy", "bright", "sparkling"];
const BODY_WORDS = ["watery", "tea-like", "silky", "creamy", "syrupy"];
const BITTER_WORDS = ["none", "low", "medium", "high"];

const FLAVOUR_CHIPS = [
  "Berry",
  "Citrus",
  "Floral",
  "Cocoa",
  "Stone fruit",
  "Caramel",
  "Nutty",
  "Spice",
];

export default function TastePage() {
  const { id } = useParams();
  const navigate = useNavigate();

  const [brew, setBrew] = useState(null);
  const [overall, setOverall] = useState(4);
  const [sweetness, setSweetness] = useState(4);
  const [acidity, setAcidity] = useState(4);
  const [body, setBody] = useState(2);
  const [bitterness, setBitterness] = useState(1);
  const [selectedFlavours, setSelectedFlavours] = useState(["Berry", "Citrus"]);
  const [notes, setNotes] = useState("");

  // Optional lab metrics drawer
  const [showLab, setShowLab] = useState(false);
  const [beverageG, setBeverageG] = useState("");
  const [tdsPercent, setTdsPercent] = useState("");
  const [datasetUse, setDatasetUse] = useState(getDefaultDatasetConsent());

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    getBrew(id)
      .then((data) => {
        setBrew(data);
        if (data.sensory) {
          const s = data.sensory;
          const sc = s.ratings?.scale || "1-9 liking";
          setOverall(ratingOutOfFive(s.ratings?.overall, sc) || 4);
          setSweetness(ratingOutOfFive(s.ratings?.sweetness, sc) || 3);
          setAcidity(ratingOutOfFive(s.ratings?.acidity, sc) || 3);
          setBody(ratingOutOfFive(s.ratings?.body ?? s.ratings?.mouthfeel, sc) || 2);
          setBitterness(s.defects?.bitterness ?? 1);
          setSelectedFlavours(s.flavor_notes || []);
          setNotes(s.comments || "");
          if (s.result?.beverage_g != null) setBeverageG(String(s.result.beverage_g));
          if (s.result?.tds_percent != null) setTdsPercent(String(s.result.tds_percent));
        }
        if (data.dataset_consent?.dataset_use != null) {
          setDatasetUse(Boolean(data.dataset_consent.dataset_use));
        }
      })
      .catch((err) => setError(err.message));
  }, [id]);

  function toggleFlavour(flavour) {
    setSelectedFlavours((prev) =>
      prev.includes(flavour) ? prev.filter((f) => f !== flavour) : [...prev, flavour],
    );
  }

  async function handleSave(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const parsedBev = beverageG.trim() === "" ? null : Number(beverageG);
      const parsedTds = tdsPercent.trim() === "" ? null : Number(tdsPercent);

      await saveSensory(id, {
        taster_id: getTasterName(),
        tasted_at: new Date().toISOString(),
        blind: false,
        beverage_g: parsedBev && parsedBev > 0 ? parsedBev : null,
        tds_percent: parsedTds && parsedTds > 0 ? parsedTds : null,
        ratings: {
          scale: "1-5 quick",
          overall,
          sweetness,
          acidity,
          body,
          mouthfeel: body,
        },
        defects: {
          scale: "0-3 intensity",
          bitterness,
          astringency: 0,
        },
        flavor_notes: selectedFlavours,
        comments: notes.trim(),
        dataset_use: datasetUse,
      });
      navigate(`/brews/${id}`);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  const subLine = brew
    ? `${brew.label} · ${dripperLabel(brew.setup?.hardware?.dripper, true)}`
    : "Rate your cup";

  return (
    <form
      onSubmit={handleSave}
      style={{ display: "flex", flexDirection: "column", minHeight: "100dvh" }}
    >
      <div className="page-scroll no-nav">
        <header className="screen-header">
          <div className="screen-header-left">
            <button
              type="button"
              className="bt-icon-btn"
              aria-label="Back"
              onClick={() => navigate(-1)}
            >
              <ArrowLeftIcon size={20} />
            </button>
            <div>
              <h1 className="font-display" style={{ margin: 0, fontSize: 28 }}>
                Taste it
              </h1>
              <div className="font-hand" style={{ fontSize: 22, color: "var(--cobalt)" }}>
                {subLine}
              </div>
            </div>
          </div>
        </header>

        {error && <div className="bt-error">{error}</div>}

        <div className="taste-desktop-grid">
          <div>
            {/* Overall 1-5 Cup Selector Card */}
            <section className="bt-card yellow" style={{ marginBottom: 16 }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: 12,
            }}
          >
            <span className="kicker" style={{ color: "var(--ink)" }}>Overall</span>
            <span className="font-hand" style={{ fontSize: 32 }}>
              {overall} / 5
            </span>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
            {[1, 2, 3, 4, 5].map((val) => (
              <button
                key={val}
                type="button"
                aria-label={`Rate ${val} out of 5`}
                onClick={() => setOverall(val)}
                style={{
                  minWidth: 48,
                  minHeight: 48,
                  background: "transparent",
                  border: 0,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  cursor: "pointer",
                }}
              >
                <CupRatingIcon filled={val <= overall} size={32} />
              </button>
            ))}
          </div>
        </section>

        {/* Tactile Sliders Card */}
        <section className="bt-card" style={{ marginBottom: 18 }}>
          {[
            {
              label: "Sweetness",
              value: sweetness,
              min: 1,
              max: 5,
              word: SWEETNESS_WORDS[sweetness - 1],
              onChange: setSweetness,
            },
            {
              label: "Acidity",
              value: acidity,
              min: 1,
              max: 5,
              word: ACIDITY_WORDS[acidity - 1],
              onChange: setAcidity,
            },
            {
              label: "Body",
              value: body,
              min: 1,
              max: 5,
              word: BODY_WORDS[body - 1],
              onChange: setBody,
            },
            {
              label: "Bitterness",
              value: bitterness,
              min: 0,
              max: 3,
              word: BITTER_WORDS[bitterness],
              onChange: setBitterness,
            },
          ].map((row, idx, arr) => {
            const pct = ((row.value - row.min) / (row.max - row.min)) * 100;
            return (
              <div
                key={row.label}
                style={{ marginBottom: idx === arr.length - 1 ? 0 : 18 }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "baseline",
                  }}
                >
                  <span className="kicker">{row.label}</span>
                  <span className="font-hand" style={{ fontSize: 24 }}>
                    {row.word}
                  </span>
                </div>
                <input
                  type="range"
                  className="bt-slider"
                  min={row.min}
                  max={row.max}
                  step={1}
                  value={row.value}
                  aria-label={row.label}
                  onChange={(e) => row.onChange(Number(e.target.value))}
                  style={{
                    background: `linear-gradient(to right, var(--cobalt) ${pct}%, #ded6c4 ${pct}%)`,
                  }}
                />
              </div>
            );
          })}
        </section>
          </div>

          <div>
            {/* Flavours Multi-Select Pills */}
            <section style={{ marginBottom: 18 }}>
          <label className="bt-label">Flavours</label>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {FLAVOUR_CHIPS.map((flavour) => {
              const active = selectedFlavours.includes(flavour);
              return (
                <button
                  key={flavour}
                  type="button"
                  className={`bt-pill tap ${active ? "yellow" : ""}`}
                  onClick={() => toggleFlavour(flavour)}
                >
                  {flavour}
                </button>
              );
            })}
          </div>
        </section>

        {/* Notes */}
        <section style={{ marginBottom: 16 }}>
          <label className="bt-label" htmlFor="taste-notes">Notes</label>
          <textarea
            id="taste-notes"
            className="bt-textarea"
            placeholder="Blueberry on the finish, clean and juicy."
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </section>

        {/* Optional Lab Metrics & Dataset Consent */}
        <button
          type="button"
          className="bt-card"
          onClick={() => setShowLab((v) => !v)}
          style={{
            width: "100%",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            padding: "12px 14px",
            cursor: "pointer",
            textAlign: "left",
          }}
        >
          <span style={{ fontWeight: 700, fontSize: 14.5 }}>
            Optional lab metrics & dataset consent
          </span>
          <span>{showLab ? "▾" : "›"}</span>
        </button>

        {showLab && (
          <div className="bt-card" style={{ marginTop: 10 }}>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 12 }}>
              <div>
                <label className="bt-label" htmlFor="bev-g">Yield (g)</label>
                <input
                  id="bev-g"
                  type="number"
                  inputMode="decimal"
                  className="bt-input font-mono"
                  placeholder="212"
                  value={beverageG}
                  onChange={(e) => setBeverageG(e.target.value)}
                />
              </div>
              <div>
                <label className="bt-label" htmlFor="tds-pct">TDS %</label>
                <input
                  id="tds-pct"
                  type="number"
                  inputMode="decimal"
                  step="0.01"
                  className="bt-input font-mono"
                  placeholder="1.38"
                  value={tdsPercent}
                  onChange={(e) => setTdsPercent(e.target.value)}
                />
              </div>
            </div>

            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                cursor: "pointer",
                minHeight: 44,
                fontSize: 14,
                fontWeight: 600,
              }}
            >
              <input
                type="checkbox"
                checked={datasetUse}
                onChange={(e) => setDatasetUse(e.target.checked)}
                style={{ width: 22, height: 22, accentColor: "var(--cobalt)" }}
              />
              <span>Allow export of this audio-stripped brew into BrewDataset</span>
            </label>
          </div>
        )}

            <div className="desktop-only" style={{ marginTop: 18 }}>
              <button type="submit" className="bt-btn red white-text full" disabled={saving}>
                {saving ? "Saving…" : "Save tasting"}
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Sticky Save CTA (Mobile Only) */}
      <div className="sticky-footer-bar mobile-sticky-only">
        <button type="submit" className="bt-btn red full" disabled={saving}>
          {saving ? "Saving…" : "Save tasting"}
        </button>
      </div>
    </form>
  );
}
