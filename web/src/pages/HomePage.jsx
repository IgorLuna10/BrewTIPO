import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getBrew, listBrews } from "../api/client.js";
import {
  ArrowRightIcon,
  CompactPourIcon,
  CupRatingIcon,
  LogOutIcon,
  PlayIcon,
  SearchIcon,
  UploadIcon,
} from "../components/Icons.jsx";
import {
  computeDashboardStats,
  dripperLabel,
  formatDuration,
  getBrewDestination,
  getBrewStatusBadge,
  isDraftBrew,
} from "../utils/brewHelpers.js";

const ROW_BADGE_COLORS = ["var(--yellow)", "var(--sky)", "var(--mint)"];
const TIP_BULLET_COLORS = ["var(--yellow)", "var(--mint)"];

function timeGreeting() {
  const hr = new Date().getHours();
  if (hr < 12) return "good morning";
  if (hr < 18) return "good afternoon";
  return "good evening";
}

function dayOfMonth(iso) {
  const dt = new Date(iso);
  return Number.isNaN(dt.getTime()) ? "—" : String(dt.getDate());
}

export default function HomePage({ onSignOut }) {
  const navigate = useNavigate();
  const [brews, setBrews] = useState([]);
  const [latestDetail, setLatestDetail] = useState(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [signingOut, setSigningOut] = useState(false);

  async function handleQuickSignOut() {
    if (!onSignOut || signingOut) return;
    setSigningOut(true);
    try {
      await onSignOut();
    } finally {
      setSigningOut(false);
    }
  }

  useEffect(() => {
    let active = true;
    listBrews()
      .then((items) => {
        if (!active) return;
        setBrews(items);
        if (items.length > 0) {
          getBrew(items[0].brew_id)
            .then((detail) => {
              if (active) setLatestDetail(detail);
            })
            .catch(() => {
              // Optional enrichment for desktop "next time" card
            });
        }
      })
      .catch((err) => {
        if (active) setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const stats = useMemo(() => computeDashboardStats(brews), [brews]);
  const draftBrews = useMemo(() => brews.filter(isDraftBrew), [brews]);
  const recentBrew = brews[0] || null;
  const mobileRecentBrews = useMemo(() => brews.slice(0, 3), [brews]);
  const filledCups = stats.avgTaste5 != null ? Math.round(stats.avgTaste5) : 0;

  const desktopRecentRows = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = q
      ? brews.filter((b) =>
          `${b.label} ${b.bean_summary} ${dripperLabel(b.dripper)}`.toLowerCase().includes(q),
        )
      : brews;
    return list.slice(0, 3);
  }, [brews, searchQuery]);

  const nextTimeSuggestions = useMemo(() => {
    const sugs = latestDetail?.brew_note?.suggestions || [];
    if (sugs.length > 0) return sugs.slice(0, 2);
    return [
      { text: "Keep your bloom around 35–45 s so fresh coffee degasses evenly." },
      { text: "Aim for steady spiral pours and log a quick 1–5 tasting right after." },
    ];
  }, [latestDetail]);

  function handleSearchSubmit(event) {
    event.preventDefault();
    const trimmed = searchQuery.trim();
    navigate(trimmed ? `/history?q=${encodeURIComponent(trimmed)}` : "/history");
  }

  function handleBrewAgain() {
    const firstSug = latestDetail?.brew_note?.suggestions?.[0] || null;
    if (latestDetail) {
      navigate("/new", {
        state: {
          brewAgainFrom: latestDetail,
          chipLabel: firstSug?.chip_label || "Latest brew setup",
          actionPatch: firstSug?.action_patch || null,
        },
      });
      return;
    }
    navigate("/new");
  }

  const latestStatus = getBrewStatusBadge(recentBrew);
  const latestIsDraft = isDraftBrew(recentBrew);

  return (
    <div className="page-scroll">
      {/* ============================================================
          MOBILE LAYOUT (< 900px) — Wireframe Page 2
         ============================================================ */}
      <div className="mobile-only">
        <header className="screen-header">
          <div>
            <div className="font-hand" style={{ fontSize: 24, color: "var(--cobalt)", lineHeight: 1 }}>
              {timeGreeting()}
            </div>
            <h1 className="font-display" style={{ margin: "2px 0 0", fontSize: 30 }}>
              BrewTIPO
            </h1>
          </div>
          {onSignOut && (
            <button
              type="button"
              className="bt-btn sm"
              disabled={signingOut}
              onClick={handleQuickSignOut}
              aria-label="Sign out"
              style={{ padding: "6px 12px", minHeight: 42 }}
            >
              <LogOutIcon size={17} />
              <span>{signingOut ? "Signing out…" : "Sign out"}</span>
            </button>
          )}
        </header>

        {error && <div className="bt-error">{error}</div>}

        {/* Cobalt Hero CTA Card */}
        <section
          className="bt-card cobalt"
          style={{
            padding: 20,
            marginBottom: 16,
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 12,
          }}
        >
          <div style={{ flex: 1, minWidth: 0 }}>
            <span className="bt-pill yellow" style={{ marginBottom: 12 }}>
              New brew
            </span>
            <h2 className="font-display" style={{ margin: "0 0 16px", fontSize: 22, color: "#FFFFFF" }}>
              Film a pour.
              <br />
              Get the story.
            </h2>
            <Link to="/new" className="bt-btn yellow" style={{ padding: "8px 18px", minHeight: 46 }}>
              <span>Start brew</span>
              <ArrowRightIcon size={18} />
            </Link>
          </div>
          <div style={{ flexShrink: 0, alignSelf: "center" }}>
            <CompactPourIcon size={76} color="#FFFFFF" />
          </div>
        </section>

        {/* Drafts Waiting for Video (Mobile-First Priority) */}
        {!loading && draftBrews.length > 0 && (
          <section className="bt-card yellow" style={{ marginBottom: 16, padding: "14px 14px" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 8,
                marginBottom: 10,
              }}
            >
              <div>
                <div className="kicker" style={{ color: "var(--ink)" }}>
                  Drafts · Waiting for video ({draftBrews.length})
                </div>
              </div>
              <Link
                to="/history?filter=drafts"
                style={{ fontSize: 13.5, fontWeight: 700, textDecoration: "underline" }}
              >
                See all
              </Link>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {draftBrews.slice(0, 3).map((draft) => (
                <Link
                  key={draft.brew_id}
                  to={`/brews/${draft.brew_id}`}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 10,
                    padding: "10px 12px",
                    background: "var(--card)",
                    border: "var(--border-thin)",
                    borderRadius: 12,
                  }}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div
                      style={{
                        fontWeight: 700,
                        fontSize: 14.5,
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                      }}
                    >
                      {draft.bean_summary !== "No bean details"
                        ? `${draft.bean_summary} · ${dripperLabel(draft.dripper, true)}`
                        : draft.label}
                    </div>
                    <div className="font-mono" style={{ fontSize: 12, color: "var(--ink-soft)", marginTop: 2 }}>
                      {draft.dose_g != null && draft.water_g != null
                        ? `${draft.dose_g} g → ${draft.water_g} g`
                        : dripperLabel(draft.dripper)}
                    </div>
                  </div>
                  <span className="bt-pill cobalt" style={{ fontSize: 12 }}>
                    <UploadIcon size={13} color="#FFFFFF" />
                    <span>Add video</span>
                  </span>
                </Link>
              ))}
            </div>
          </section>
        )}

        {/* 3 KPI Stat Tiles */}
        <section className="stat-grid-3" style={{ marginBottom: 16 }}>
          <div className="bt-card yellow" style={{ padding: "14px 12px" }}>
            <div className="font-display" style={{ fontSize: 32 }}>
              {stats.totalBrews}
            </div>
            <div style={{ fontSize: 13.5, fontWeight: 700, marginTop: 4 }}>brews</div>
          </div>

          <div
            className="bt-card"
            style={{
              padding: "14px 10px",
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
            }}
          >
            <div style={{ fontSize: 13.5, fontWeight: 700 }}>
              Taste {stats.avgTaste5 != null ? `${Math.round(stats.avgTaste5)}/5` : "—"}
            </div>
            <div style={{ display: "flex", gap: 3, marginTop: 10 }}>
              {[1, 2, 3, 4, 5].map((idx) => (
                <CupRatingIcon key={idx} filled={idx <= filledCups} size={16} />
              ))}
            </div>
          </div>

          <div
            className="bt-card"
            style={{
              padding: "14px 12px",
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
            }}
          >
            <div style={{ fontSize: 13, fontWeight: 600, color: "var(--ink-soft)" }}>Best time</div>
            <div className="font-display" style={{ fontSize: 22, marginTop: 6 }}>
              {stats.bestHourLabel}
            </div>
          </div>
        </section>

        {/* Brews by Weekday Chart */}
        <section className="bt-card" style={{ marginBottom: 20 }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: 8,
            }}
          >
            <h2 className="font-display" style={{ margin: 0, fontSize: 16.5 }}>
              Brews by weekday
            </h2>
            <span className="bt-pill" style={{ fontSize: 12 }}>
              28 days
            </span>
          </div>

          <div className="weekday-bars">
            {stats.weekdayBars.map((bar, idx) => (
              <div key={`${bar.label}-${idx}`} className="weekday-col">
                <span style={{ fontSize: 12, fontWeight: 700, minHeight: 16 }}>
                  {bar.count > 0 ? bar.count : ""}
                </span>
                <div
                  className={`weekday-bar ${
                    bar.count === 0 ? "empty" : bar.isPeak ? "peak" : ""
                  }`}
                  style={{ height: `${bar.heightPct}%` }}
                  title={`${bar.shortDay}: ${bar.count} brew(s)`}
                />
                <span style={{ fontSize: 12, fontWeight: 700, color: "var(--ink-soft)" }}>
                  {bar.label}
                </span>
              </div>
            ))}
          </div>
        </section>

        {/* Recent Brews */}
        <section>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "baseline",
              marginBottom: 10,
            }}
          >
            <h2 className="font-display" style={{ margin: 0, fontSize: 17.5 }}>
              Recent brews
            </h2>
            <Link
              to="/history"
              style={{ fontSize: 14, fontWeight: 700, textDecoration: "underline" }}
            >
              See all
            </Link>
          </div>

          {loading ? (
            <div className="bt-card">Loading brews…</div>
          ) : mobileRecentBrews.length === 0 ? (
            <div className="bt-card" style={{ textAlign: "center", padding: 22 }}>
              <div className="font-display" style={{ fontSize: 16, marginBottom: 6 }}>
                No brews yet
              </div>
              <p style={{ margin: "0 0 14px", fontSize: 14, color: "var(--ink-soft)" }}>
                Set the bench and record your first pour-over to unlock your dashboard.
              </p>
              <Link to="/new" className="bt-btn yellow sm">
                Start first brew
              </Link>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {mobileRecentBrews.map((item) => {
                const badge = getBrewStatusBadge(item);
                const draft = isDraftBrew(item);
                return (
                  <Link
                    key={item.brew_id}
                    to={getBrewDestination(item)}
                    className="bt-card"
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 12,
                      padding: "12px 14px",
                    }}
                  >
                    <div
                      style={{
                        width: 52,
                        height: 48,
                        borderRadius: 12,
                        background: draft ? "var(--yellow)" : "var(--ink)",
                        color: draft ? "var(--ink)" : "#FFFFFF",
                        border: draft ? "var(--border-thin)" : "none",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        flexShrink: 0,
                      }}
                    >
                      {draft ? (
                        <UploadIcon size={19} color="#16140F" />
                      ) : (
                        <PlayIcon size={18} color="#FFFFFF" />
                      )}
                    </div>

                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div
                        style={{
                          fontWeight: 700,
                          fontSize: 15,
                          whiteSpace: "nowrap",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                        }}
                      >
                        {item.bean_summary !== "No bean details"
                          ? `${item.bean_summary} · ${dripperLabel(item.dripper, true)}`
                          : item.label}
                      </div>
                      <div className="font-mono" style={{ fontSize: 12.5, color: "var(--ink-soft)", marginTop: 2 }}>
                        {item.dose_g != null && item.water_g != null
                          ? `${item.dose_g} g → ${item.water_g} g`
                          : dripperLabel(item.dripper)}
                        {item.total_brew_time_s != null
                          ? ` · ${formatDuration(item.total_brew_time_s)}`
                          : draft
                            ? " · Waiting for video"
                            : ""}
                      </div>
                    </div>

                    <span className={`bt-pill ${badge.tone}`}>{badge.shortLabel}</span>
                  </Link>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* ============================================================
          DESKTOP LAYOUT (>= 900px) — Wireframe Page 12
         ============================================================ */}
      <div className="desktop-only">
        <header className="screen-header" style={{ marginBottom: 24 }}>
          <div>
            <div className="font-hand" style={{ fontSize: 25, color: "var(--cobalt)", lineHeight: 1 }}>
              {timeGreeting()}
            </div>
            <h1 className="font-display" style={{ margin: "2px 0 0", fontSize: 36 }}>
              Dashboard
            </h1>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <form onSubmit={handleSearchSubmit} style={{ position: "relative", width: 250 }}>
              <span
                style={{
                  position: "absolute",
                  left: 14,
                  top: "50%",
                  transform: "translateY(-50%)",
                  color: "var(--ink-soft)",
                  display: "inline-flex",
                  pointerEvents: "none",
                }}
              >
                <SearchIcon size={18} />
              </span>
              <input
                className="bt-input"
                style={{ paddingLeft: 42, borderRadius: 999, minHeight: 46 }}
                placeholder="Search brews"
                aria-label="Search brews"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </form>

            <Link to="/new" className="bt-btn red white-text" style={{ minHeight: 46, padding: "8px 20px" }}>
              + New brew
            </Link>
          </div>
        </header>

        {error && <div className="bt-error">{error}</div>}

        {/* Drafts Waiting for Video (Desktop) */}
        {!loading && draftBrews.length > 0 && (
          <section className="bt-card yellow" style={{ marginBottom: 20, padding: "16px 18px" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: 12,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <h2 className="font-display" style={{ margin: 0, fontSize: 18 }}>
                  Drafts waiting for video
                </h2>
                <span className="bt-pill" style={{ fontSize: 12 }}>
                  {draftBrews.length}
                </span>
              </div>
              <Link
                to="/history?filter=drafts"
                style={{ fontSize: 14, fontWeight: 700, textDecoration: "underline" }}
              >
                View all drafts
              </Link>
            </div>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
                gap: 10,
              }}
            >
              {draftBrews.slice(0, 3).map((draft) => (
                <Link
                  key={draft.brew_id}
                  to={`/brews/${draft.brew_id}`}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                    padding: "11px 14px",
                    background: "var(--card)",
                    border: "var(--border-thin)",
                    borderRadius: 12,
                  }}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div
                      style={{
                        fontWeight: 700,
                        fontSize: 14.5,
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                      }}
                    >
                      {draft.bean_summary !== "No bean details" ? draft.bean_summary : draft.label}
                    </div>
                    <div className="font-mono" style={{ fontSize: 12.5, color: "var(--ink-soft)", marginTop: 2 }}>
                      {dripperLabel(draft.dripper, true)}
                      {draft.dose_g != null && draft.water_g != null
                        ? ` · ${draft.dose_g} g → ${draft.water_g} g`
                        : ""}
                    </div>
                  </div>
                  <span className="bt-pill cobalt" style={{ fontSize: 12 }}>
                    <UploadIcon size={13} color="#FFFFFF" />
                    <span>Add video</span>
                  </span>
                </Link>
              ))}
            </div>
          </section>
        )}

        {/* 4 Colored KPI Cards */}
        <section className="dash-kpi-4">
          <div className="bt-card yellow" style={{ padding: "18px 20px" }}>
            <div className="kicker" style={{ color: "var(--ink)" }}>Brews</div>
            <div className="font-display" style={{ fontSize: 38, marginTop: 8 }}>
              {stats.brewsThisMonth > 0 ? stats.brewsThisMonth : stats.totalBrews}
            </div>
            <div style={{ fontSize: 13.5, fontWeight: 600, marginTop: 4 }}>
              {stats.brewsThisMonth > 0 ? "this month" : "total logged"}
            </div>
          </div>

          <div className="bt-card sky" style={{ padding: "18px 20px" }}>
            <div className="kicker" style={{ color: "var(--ink)" }}>Average taste</div>
            <div className="font-display" style={{ fontSize: 38, marginTop: 8 }}>
              {stats.avgTaste5 != null ? `${Math.round(stats.avgTaste5)} / 5` : "—"}
            </div>
            <div style={{ fontSize: 13.5, fontWeight: 600, marginTop: 4 }}>
              out of 5 cups
            </div>
          </div>

          <div className="bt-card mint" style={{ padding: "18px 20px" }}>
            <div className="kicker" style={{ color: "var(--ink)" }}>Average time</div>
            <div className="font-display" style={{ fontSize: 38, marginTop: 8 }}>
              {formatDuration(stats.avgBrewTimeS)}
            </div>
            <div style={{ fontSize: 13.5, fontWeight: 600, marginTop: 4 }}>
              per brew
            </div>
          </div>

          <div className="bt-card red" style={{ padding: "18px 20px" }}>
            <div className="kicker" style={{ color: "rgba(255,255,255,0.9)" }}>Best day</div>
            <div className="font-display" style={{ fontSize: 38, marginTop: 8, color: "#FFFFFF" }}>
              {stats.bestWeekdayLabel}
            </div>
            <div style={{ fontSize: 13.5, fontWeight: 600, marginTop: 4, color: "rgba(255,255,255,0.92)" }}>
              {stats.bestWeekdayCount > 0
                ? `${stats.bestWeekdayCount} ${stats.bestWeekdayCount === 1 ? "brew" : "brews"}`
                : "last 28 days"}
            </div>
          </div>
        </section>

        {/* Middle Row: Brews by Weekday + Latest Brew */}
        <section className="dash-split">
          <div className="bt-card" style={{ padding: 22, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: 12,
              }}
            >
              <h2 className="font-display" style={{ margin: 0, fontSize: 20 }}>
                Brews by weekday
              </h2>
              <span className="bt-pill" style={{ fontSize: 12.5 }}>
                Last 28 days
              </span>
            </div>

            <div className="weekday-bars desktop-tall">
              {stats.weekdayBars.map((bar, idx) => (
                <div key={`desk-${bar.shortDay}-${idx}`} className="weekday-col">
                  <span style={{ fontSize: 13, fontWeight: 700, minHeight: 18 }}>
                    {bar.count > 0 ? bar.count : ""}
                  </span>
                  <div
                    className={`weekday-bar ${
                      bar.count === 0 ? "empty" : bar.isPeak ? "peak" : ""
                    }`}
                    style={{ height: `${bar.heightPct}%` }}
                    title={`${bar.shortDay}: ${bar.count} brew(s)`}
                  />
                  <span style={{ fontSize: 13, fontWeight: 700, color: "var(--ink-soft)" }}>
                    {bar.shortDay}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="bt-card" style={{ padding: 20, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: 12,
              }}
            >
              <span className="kicker">Latest brew</span>
              {recentBrew && (
                <span className={`bt-pill ${latestStatus.tone}`} style={{ fontSize: 12 }}>
                  {latestStatus.label}
                </span>
              )}
            </div>

            {loading ? (
              <div style={{ padding: "36px 0", textAlign: "center", color: "var(--ink-soft)" }}>
                Loading latest brew…
              </div>
            ) : !recentBrew ? (
              <div style={{ padding: "24px 0", textAlign: "center" }}>
                <div className="font-display" style={{ fontSize: 18, marginBottom: 8 }}>
                  No brews yet
                </div>
                <p style={{ margin: "0 0 16px", fontSize: 14, color: "var(--ink-soft)" }}>
                  Drop a pour-over video or film on your phone to see your first review here.
                </p>
                <Link to="/new" className="bt-btn yellow full">
                  Start first brew
                </Link>
              </div>
            ) : (
              <>
                <Link to={getBrewDestination(recentBrew)} className="latest-preview-box">
                  <div className="latest-preview-frame" />
                  <span className="latest-play-badge">
                    {latestIsDraft ? (
                      <UploadIcon size={18} color="#16140F" />
                    ) : (
                      <PlayIcon size={18} color="#16140F" />
                    )}
                  </span>
                </Link>

                <div style={{ marginBottom: 14 }}>
                  <div
                    style={{
                      fontWeight: 700,
                      fontSize: 17,
                      whiteSpace: "nowrap",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                    }}
                  >
                    {recentBrew.bean_summary !== "No bean details"
                      ? `${recentBrew.bean_summary} · ${dripperLabel(recentBrew.dripper, true)}`
                      : recentBrew.label}
                  </div>
                  <div className="font-mono" style={{ fontSize: 13.5, color: "var(--ink-soft)", marginTop: 3 }}>
                    {recentBrew.dose_g != null && recentBrew.water_g != null
                      ? `${recentBrew.dose_g} g → ${recentBrew.water_g} g`
                      : dripperLabel(recentBrew.dripper)}
                    {recentBrew.total_brew_time_s != null
                      ? ` · ${formatDuration(recentBrew.total_brew_time_s)}`
                      : latestIsDraft
                        ? " · Waiting for video"
                        : ""}
                  </div>
                </div>

                <Link to={getBrewDestination(recentBrew)} className="bt-btn yellow full" style={{ minHeight: 46 }}>
                  {latestIsDraft ? "Add video to draft" : "Open review"}
                </Link>
              </>
            )}
          </div>
        </section>

        {/* Bottom Row: Recent Brews List + Cobalt "next time" Card */}
        <section className="dash-split" style={{ marginBottom: 0 }}>
          <div className="bt-card" style={{ padding: 20 }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "baseline",
                marginBottom: 12,
              }}
            >
              <h2 className="font-display" style={{ margin: 0, fontSize: 20 }}>
                Recent brews
              </h2>
              <Link
                to="/history"
                style={{ fontSize: 14, fontWeight: 700, textDecoration: "underline" }}
              >
                See all
              </Link>
            </div>

            {loading ? (
              <div style={{ color: "var(--ink-soft)", padding: "12px 0" }}>Loading brews…</div>
            ) : desktopRecentRows.length === 0 ? (
              <div style={{ color: "var(--ink-soft)", padding: "16px 0", fontSize: 14.5 }}>
                {searchQuery.trim()
                  ? `No brews matching "${searchQuery.trim()}".`
                  : "Your recent pours will appear here as soon as you log one."}
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {desktopRecentRows.map((b, idx) => {
                  const badge = getBrewStatusBadge(b);
                  const dest = getBrewDestination(b);
                  const draft = isDraftBrew(b);

                  return (
                    <Link key={b.brew_id} to={dest} className="desktop-recent-row">
                      <span
                        className="day-badge-sq"
                        style={{ background: ROW_BADGE_COLORS[idx % ROW_BADGE_COLORS.length] }}
                      >
                        {dayOfMonth(b.created_at)}
                      </span>
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <div
                          style={{
                            fontWeight: 700,
                            fontSize: 15.5,
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                        >
                          {b.bean_summary !== "No bean details" ? b.bean_summary : b.label}
                        </div>
                        <div className="font-mono" style={{ fontSize: 13, color: "var(--ink-soft)", marginTop: 2 }}>
                          {dripperLabel(b.dripper, true)}
                          {b.total_brew_time_s != null
                            ? ` · ${formatDuration(b.total_brew_time_s)}`
                            : draft
                              ? " · Waiting for video"
                              : ""}
                        </div>
                      </div>
                      <span className={`bt-pill ${badge.tone}`}>{badge.shortLabel}</span>
                    </Link>
                  );
                })}
              </div>
            )}
          </div>

          <div
            className="bt-card cobalt"
            style={{
              padding: 22,
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
              gap: 16,
            }}
          >
            <div>
              <h2 className="font-hand" style={{ margin: "0 0 12px", fontSize: 34, color: "#FFFFFF" }}>
                next time
              </h2>
              <div style={{ display: "flex", flexDirection: "column", gap: 11 }}>
                {nextTimeSuggestions.map((sug, idx) => (
                  <div key={idx} style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
                    <span
                      style={{
                        width: 11,
                        height: 11,
                        marginTop: 5,
                        flexShrink: 0,
                        border: "2px solid var(--ink)",
                        background: TIP_BULLET_COLORS[idx % TIP_BULLET_COLORS.length],
                      }}
                    />
                    <span style={{ fontSize: 14.5, lineHeight: 1.4, color: "rgba(255,255,255,0.95)" }}>
                      {sug.text}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <button
              type="button"
              className="bt-btn yellow full"
              style={{ minHeight: 46 }}
              onClick={handleBrewAgain}
            >
              Brew again
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}
