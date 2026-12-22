import { useMemo, useState } from "react";
import { downloadPourMapPdf, pourMapPdfUrl } from "../api/client.js";
import { formatDuration } from "../utils/brewHelpers.js";

const PATTERN_LABELS = {
  center: "Center",
  circular: "Circular",
  spiral_out: "Spiral Out",
  spiral_in: "Spiral In",
  wall_bypass: "Wall Bypass",
  mixed: "Mixed",
};

const PATTERN_PILL_STYLE = {
  center: "yellow",
  circular: "mint",
  spiral_out: "sky",
  spiral_in: "sky",
  wall_bypass: "red",
  mixed: "",
};

function formatPattern(pattern) {
  return PATTERN_LABELS[pattern] || "Mixed";
}

const BED_SIZE = 280;
const BED_CENTER = BED_SIZE / 2;
const BED_RADIUS = 116;

function BedSvg({ episodes, quadrantPct }) {
  const size = BED_SIZE;
  const c = BED_CENTER;
  const rad = BED_RADIUS;

  // Build thermal density blobs by binning impact points into a 24x24 grid
  const heatBlobs = useMemo(() => {
    const bins = new Map();
    for (const ep of episodes) {
      for (const pt of ep.points || []) {
        const [, nx, ny, strength = 1] = pt;
        const bx = Math.round(nx * 10);
        const by = Math.round(ny * 10);
        const key = `${bx},${by}`;
        const prev = bins.get(key) || { x: bx / 10, y: by / 10, w: 0 };
        prev.w += Math.max(0.5, Math.min(2.0, strength));
        bins.set(key, prev);
      }
    }
    const vals = Array.from(bins.values());
    const maxW = vals.reduce((m, v) => Math.max(m, v.w), 1);
    return vals.map((v) => {
      const norm = v.w / maxW;
      // Turbo-inspired warm thermal ramp: teal -> yellow -> coral-red
      const fill =
        norm > 0.72
          ? "rgba(240, 72, 58, 0.72)"
          : norm > 0.42
            ? "rgba(255, 210, 63, 0.58)"
            : "rgba(72, 202, 228, 0.40)";
      return {
        cx: BED_CENTER + v.x * BED_RADIUS,
        cy: BED_CENTER + v.y * BED_RADIUS,
        r: 9 + norm * 9,
        fill,
      };
    });
  }, [episodes]);

  return (
    <svg
      viewBox={`0 0 ${size} ${size}`}
      role="img"
      aria-label="Top-down coffee bed pour coverage map"
      style={{
        width: "100%",
        maxWidth: 310,
        height: "auto",
        display: "block",
        margin: "0 auto",
        touchAction: "manipulation",
      }}
    >
      <defs>
        <clipPath id="bt-bed-clip">
          <circle cx={c} cy={c} r={rad} />
        </clipPath>
        <filter id="bt-heat-blur" x="-30%" y="-30%" width="160%" height="160%">
          <feGaussianBlur stdDeviation="8" />
        </filter>
      </defs>

      {/* Outer paper ring */}
      <circle cx={c} cy={c} r={rad + 14} fill="#F6EEDC" stroke="#16140F" strokeWidth="2.5" />

      {/* Dark espresso coffee bed */}
      <circle cx={c} cy={c} r={rad} fill="#38281D" stroke="#16140F" strokeWidth="2.5" />

      {/* Soft thermal heatmap layer clipped to coffee bed */}
      <g clipPath="url(#bt-bed-clip)" filter="url(#bt-heat-blur)">
        {heatBlobs.map((b, i) => (
          <circle key={i} cx={b.cx} cy={b.cy} r={b.r} fill={b.fill} />
        ))}
      </g>

      {/* Crosshairs & Concentric Bypass Rings (75% white mid-ring, 35% gold center) */}
      <g clipPath="url(#bt-bed-clip)" opacity="0.72">
        <line x1={c - rad} y1={c} x2={c + rad} y2={c} stroke="#FFFBF1" strokeWidth="1" strokeDasharray="3 4" />
        <line x1={c} y1={c - rad} x2={c} y2={c + rad} stroke="#FFFBF1" strokeWidth="1" strokeDasharray="3 4" />
        <circle cx={c} cy={c} r={rad * 0.75} fill="none" stroke="#FFFBF1" strokeWidth="1.6" />
        <circle cx={c} cy={c} r={rad * 0.35} fill="none" stroke="#FFD23F" strokeWidth="1.8" />
      </g>

      {/* Quadrant labels */}
      {quadrantPct && (
        <g fontSize="9.5" fontFamily="monospace" fontWeight="700" fill="rgba(255,251,241,0.72)">
          <text x={c - rad * 0.68} y={c - rad * 0.56} textAnchor="middle">
            NW {Math.round(quadrantPct.NW || 0)}%
          </text>
          <text x={c + rad * 0.68} y={c - rad * 0.56} textAnchor="middle">
            NE {Math.round(quadrantPct.NE || 0)}%
          </text>
          <text x={c - rad * 0.68} y={c + rad * 0.64} textAnchor="middle">
            SW {Math.round(quadrantPct.SW || 0)}%
          </text>
          <text x={c + rad * 0.68} y={c + rad * 0.64} textAnchor="middle">
            SE {Math.round(quadrantPct.SE || 0)}%
          </text>
        </g>
      )}

      {/* Color-coded pour trajectories */}
      <g clipPath="url(#bt-bed-clip)">
        {episodes.map((ep) => {
          const pts = (ep.points || []).map(([, nx, ny]) => [c + nx * rad, c + ny * rad]);
          if (pts.length < 2) return null;
          const poly = pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
          const [sx, sy] = pts[0];
          const [ex, ey] = pts[pts.length - 1];
          return (
            <g key={ep.label}>
              <polyline
                points={poly}
                fill="none"
                stroke={ep.color_hex || "#FFD23F"}
                strokeWidth="2.4"
                strokeLinecap="round"
                strokeLinejoin="round"
                opacity="0.92"
              />
              {/* Start marker (hollow) */}
              <circle
                cx={sx}
                cy={sy}
                r="4"
                fill="#16140F"
                stroke={ep.color_hex || "#FFD23F"}
                strokeWidth="2"
              />
              {/* End marker (solid) */}
              <circle
                cx={ex}
                cy={ey}
                r="4.5"
                fill={ep.color_hex || "#FFD23F"}
                stroke="#16140F"
                strokeWidth="1.8"
              />
            </g>
          );
        })}
      </g>

      {/* Outer crisp ring */}
      <circle cx={c} cy={c} r={rad} fill="none" stroke="#16140F" strokeWidth="2.5" />
    </svg>
  );
}

export default function PourCoverageMap({ brewId, brewLabel, pourMap, mapImageUrl, onSeek }) {
  const [selectedIdx, setSelectedIdx] = useState(-1); // -1 = all pours combined
  const [viewTab, setViewTab] = useState("interactive"); // "interactive" | "png"
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [pdfError, setPdfError] = useState("");

  if (!pourMap) return null;

  async function handleDownloadPdf() {
    if (!brewId || downloadingPdf) return;
    setDownloadingPdf(true);
    setPdfError("");
    try {
      await downloadPourMapPdf(brewId, brewLabel);
    } catch (err) {
      setPdfError(err?.message || "Could not generate single-page PDF.");
    } finally {
      setDownloadingPdf(false);
    }
  }

  const episodes = pourMap.episodes || [];
  const activeEpisode = selectedIdx >= 0 && selectedIdx < episodes.length ? episodes[selectedIdx] : null;
  const shownEpisodes = activeEpisode ? [activeEpisode] : episodes;

  const centerPct = activeEpisode ? activeEpisode.center_pct : pourMap.center_pct;
  const midPct = activeEpisode ? activeEpisode.mid_ring_pct : pourMap.mid_ring_pct;
  const wallPct = activeEpisode ? activeEpisode.wall_pct : pourMap.wall_pct;
  const activePattern = activeEpisode ? activeEpisode.pattern : pourMap.overall_pattern;
  const wallHigh = wallPct >= 15;

  function handleSelectEpisode(idx) {
    setSelectedIdx(idx);
    if (idx >= 0 && episodes[idx] && typeof onSeek === "function") {
      onSeek(episodes[idx].start_s);
    }
  }

  return (
    <section className="bt-card" style={{ marginBottom: 16 }}>
      {/* Header */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
          marginBottom: 10,
        }}
      >
        <div>
          <h2 className="font-hand" style={{ margin: 0, fontSize: 30, color: "var(--cobalt)", lineHeight: 1.05 }}>
            Pour map
          </h2>
          <div style={{ fontSize: 12.5, color: "var(--ink-soft)", fontWeight: 600 }}>
            {episodes.length} {episodes.length === 1 ? "pour" : "pours"} · {Math.round(pourMap.fps)} fps ·{" "}
            {pourMap.geometry_profile === "flat_bottom" ? "Flat-bottom" : "Conical"} bed lock
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <span className={`bt-pill ${PATTERN_PILL_STYLE[activePattern] || ""}`} style={{ fontSize: 12 }}>
            {formatPattern(activePattern)}
          </span>
          {mapImageUrl && (
            <button
              type="button"
              className="bt-pill tap"
              style={{ fontSize: 12 }}
              onClick={() => setViewTab((v) => (v === "interactive" ? "png" : "interactive"))}
            >
              {viewTab === "interactive" ? "Summary PNG" : "Interactive"}
            </button>
          )}
        </div>
      </div>

      {episodes.length === 0 ? (
        <div
          style={{
            padding: "16px 14px",
            borderRadius: 12,
            border: "2px dashed var(--ink)",
            background: "var(--paper)",
            fontSize: 14,
            color: "var(--ink-soft)",
          }}
        >
          No distinct water pours were detected inside the coffee bed. Make sure the dripper stays
          centered in frame and avoid covering the paper filter rim during pours.
        </div>
      ) : (
        <>
          {/* Compact Mobile-First KPI Row */}
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
              gap: 8,
              marginBottom: 12,
            }}
          >
            <div
              style={{
                padding: "8px 10px",
                borderRadius: 12,
                border: "2px solid var(--ink)",
                background: "var(--yellow)",
              }}
            >
              <div className="kicker" style={{ fontSize: 10.5, color: "var(--ink)" }}>Coverage</div>
              <div className="font-display" style={{ fontSize: 22, lineHeight: 1.15 }}>
                {Math.round(pourMap.bed_coverage_pct)}%
              </div>
            </div>
            <div
              style={{
                padding: "8px 10px",
                borderRadius: 12,
                border: "2px solid var(--ink)",
                background: "var(--sky)",
              }}
            >
              <div className="kicker" style={{ fontSize: 10.5, color: "var(--ink)" }}>Evenness</div>
              <div className="font-display" style={{ fontSize: 22, lineHeight: 1.15 }}>
                {Math.round(pourMap.evenness_score)}
                <span style={{ fontSize: 12, fontWeight: 700 }}>/100</span>
              </div>
            </div>
            <div
              style={{
                padding: "8px 10px",
                borderRadius: 12,
                border: "2px solid var(--ink)",
                background: wallHigh ? "#ffe2df" : "var(--mint)",
              }}
            >
              <div className="kicker" style={{ fontSize: 10.5, color: "var(--ink)" }}>Wall bypass</div>
              <div className="font-display" style={{ fontSize: 22, lineHeight: 1.15 }}>
                {wallPct.toFixed(1)}%
              </div>
            </div>
          </div>

          {viewTab === "png" && mapImageUrl ? (
            <div style={{ marginBottom: 12 }}>
              <img
                src={mapImageUrl}
                alt="Post-Video Pour Map summary"
                style={{
                  width: "100%",
                  borderRadius: 12,
                  border: "2.5px solid var(--ink)",
                  display: "block",
                }}
              />
              <div style={{ marginTop: 8, display: "flex", justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
                <a
                  href={mapImageUrl}
                  download="brewtipo_pour_map.png"
                  target="_blank"
                  rel="noreferrer"
                  className="bt-btn sm"
                >
                  Download PNG
                </a>
                {brewId && (
                  <button
                    type="button"
                    className="bt-btn sm yellow"
                    disabled={downloadingPdf}
                    onClick={handleDownloadPdf}
                  >
                    {downloadingPdf ? "Building PDF…" : "Single-page PDF"}
                  </button>
                )}
              </div>
            </div>
          ) : (
            <>
              {/* Interactive Top-Down Circular Coffee Bed Map */}
              <div style={{ marginBottom: 12 }}>
                <BedSvg
                  episodes={shownEpisodes}
                  quadrantPct={activeEpisode ? null : pourMap.quadrant_pct}
                />
              </div>

              {/* Tappable Per-Pour Filter Pills */}
              <div
                style={{
                  display: "flex",
                  gap: 6,
                  flexWrap: "wrap",
                  marginBottom: 12,
                }}
              >
                <button
                  type="button"
                  className={`bt-pill tap ${selectedIdx === -1 ? "yellow" : ""}`}
                  style={{ minHeight: 36, fontSize: 12.5 }}
                  onClick={() => handleSelectEpisode(-1)}
                >
                  All pours
                </button>
                {episodes.map((ep, idx) => (
                  <button
                    key={ep.label}
                    type="button"
                    className={`bt-pill tap ${selectedIdx === idx ? "mint" : ""}`}
                    style={{
                      minHeight: 36,
                      fontSize: 12.5,
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                    }}
                    onClick={() => handleSelectEpisode(idx)}
                  >
                    <span
                      style={{
                        width: 10,
                        height: 10,
                        borderRadius: "50%",
                        background: ep.color_hex || "#FFD23F",
                        border: "1.5px solid var(--ink)",
                        display: "inline-block",
                      }}
                    />
                    <span>{ep.label}</span>
                  </button>
                ))}
              </div>

              {/* Selected Episode Timing & Kinematics Readout */}
              {activeEpisode && (
                <div
                  style={{
                    padding: "9px 12px",
                    borderRadius: 10,
                    border: "2px solid var(--ink)",
                    background: "var(--paper)",
                    marginBottom: 12,
                    fontSize: 13,
                    fontWeight: 600,
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    flexWrap: "wrap",
                  }}
                >
                  <span>
                    {activeEpisode.label}: {formatDuration(activeEpisode.start_s)} –{" "}
                    {formatDuration(activeEpisode.end_s)} ({activeEpisode.duration_s.toFixed(1)}s)
                  </span>
                  <span style={{ color: "var(--ink-soft)" }}>
                    {formatPattern(activeEpisode.pattern)} · {activeEpisode.net_rotations.toFixed(1)} turns
                  </span>
                </div>
              )}
            </>
          )}

          {/* Zone Distribution Stacked Bar (Center / Mid-Ring / Wall) */}
          <div>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: 12,
                fontWeight: 700,
                marginBottom: 5,
                gap: 6,
                flexWrap: "wrap",
              }}
            >
              <span>Center (&lt;35%): {centerPct.toFixed(1)}%</span>
              <span>Mid-ring: {midPct.toFixed(1)}%</span>
              <span style={{ color: wallHigh ? "var(--red)" : "inherit" }}>
                Wall: {wallPct.toFixed(1)}%
              </span>
            </div>
            <div
              style={{
                display: "flex",
                height: 14,
                borderRadius: 999,
                overflow: "hidden",
                border: "2px solid var(--ink)",
                background: "var(--paper)",
              }}
            >
              {centerPct > 0 && (
                <div
                  style={{ width: `${centerPct}%`, background: "#FFD23F" }}
                  title={`Center: ${centerPct.toFixed(1)}%`}
                />
              )}
              {midPct > 0 && (
                <div
                  style={{ width: `${midPct}%`, background: "#48CAE4" }}
                  title={`Mid-ring: ${midPct.toFixed(1)}%`}
                />
              )}
              {wallPct > 0 && (
                <div
                  style={{ width: `${wallPct}%`, background: "#F06548" }}
                  title={`Wall: ${wallPct.toFixed(1)}%`}
                />
              )}
            </div>
          </div>

          {/* Export Single-Page Pour Map Report (Mobile + Desktop) */}
          {brewId && (
            <div
              style={{
                marginTop: 14,
                paddingTop: 12,
                borderTop: "2px dashed var(--ink)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <div style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-soft)" }}>
                Printable 1-page Pour Map report
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <a
                  href={pourMapPdfUrl(brewId, { inline: true })}
                  target="_blank"
                  rel="noreferrer"
                  className="bt-btn sm"
                >
                  Preview PDF
                </a>
                <button
                  type="button"
                  className="bt-btn sm yellow"
                  disabled={downloadingPdf}
                  onClick={handleDownloadPdf}
                >
                  {downloadingPdf ? "Building PDF…" : "Download 1-Page PDF"}
                </button>
              </div>
              {pdfError && (
                <div style={{ width: "100%", fontSize: 12.5, color: "var(--red)", fontWeight: 600 }}>
                  {pdfError}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
