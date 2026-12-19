import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { listBrews } from "../api/client.js";
import { SearchIcon } from "../components/Icons.jsx";
import {
  dripperLabel,
  formatDuration,
  getBrewDestination,
  getBrewStatusBadge,
  isDraftBrew,
} from "../utils/brewHelpers.js";

const FILTERS = [
  { id: "all", label: "All" },
  { id: "drafts", label: "Drafts" },
  { id: "v60", label: "V60" },
  { id: "origami", label: "Origami" },
  { id: "hario_switch", label: "Switch" },
  { id: "needs_taste", label: "Needs taste" },
];

const DATE_TILE_COLORS = ["var(--yellow)", "var(--sky)", "var(--mint)", "var(--red)"];

function monthGroupHeading(iso) {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "EARLIER";
  const now = new Date();
  if (dt.getFullYear() === now.getFullYear() && dt.getMonth() === now.getMonth()) {
    return "THIS MONTH";
  }
  return dt.toLocaleDateString(undefined, { month: "long", year: "numeric" }).toUpperCase();
}

function dateParts(iso) {
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return { day: "—", mon: "" };
  return {
    day: String(dt.getDate()),
    mon: dt.toLocaleDateString(undefined, { month: "short" }).toUpperCase(),
  };
}

const VALID_FILTERS = new Set(FILTERS.map((f) => f.id));

export default function HistoryPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [brews, setBrews] = useState([]);
  const [query, setQuery] = useState(() => searchParams.get("q") || "");
  const [filter, setFilter] = useState(() => {
    const initial = searchParams.get("filter") || "all";
    return VALID_FILTERS.has(initial) ? initial : "all";
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    listBrews()
      .then((items) => {
        if (active) setBrews(items);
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

  const draftCount = useMemo(() => brews.filter(isDraftBrew).length, [brews]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return brews.filter((b) => {
      if (filter === "drafts" && !isDraftBrew(b)) return false;
      if (filter === "needs_taste" && (isDraftBrew(b) || b.has_sensory)) return false;
      if (
        filter !== "all" &&
        filter !== "drafts" &&
        filter !== "needs_taste" &&
        b.dripper !== filter
      ) {
        return false;
      }
      if (!q) return true;
      const hay = `${b.label} ${b.bean_summary} ${dripperLabel(b.dripper)}`.toLowerCase();
      return hay.includes(q);
    });
  }, [brews, query, filter]);

  function handleSelectFilter(nextId) {
    setFilter(nextId);
    const nextParams = new URLSearchParams(searchParams);
    if (nextId === "all") {
      nextParams.delete("filter");
    } else {
      nextParams.set("filter", nextId);
    }
    setSearchParams(nextParams, { replace: true });
  }

  const grouped = useMemo(() => {
    const map = new Map();
    for (const item of filtered) {
      const key = monthGroupHeading(item.created_at);
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(item);
    }
    return [...map.entries()];
  }, [filtered]);

  return (
    <div className="page-scroll">
      <header className="screen-header">
        <h1 className="font-display" style={{ margin: 0, fontSize: 32 }}>
          History
        </h1>
        <span className="font-hand" style={{ fontSize: 26, color: "var(--cobalt)" }}>
          {brews.length} {brews.length === 1 ? "brew" : "brews"}
        </span>
      </header>

      {error && <div className="bt-error">{error}</div>}

      {/* Search Bar & Filter Chips */}
      <div className="history-toolbar">
        <div className="history-search-wrap" style={{ position: "relative", marginBottom: 14 }}>
          <span
            style={{
              position: "absolute",
              left: 14,
              top: "50%",
              transform: "translateY(-50%)",
              color: "var(--ink)",
              display: "inline-flex",
              pointerEvents: "none",
            }}
          >
            <SearchIcon size={19} />
          </span>
          <input
            className="bt-input"
            style={{ paddingLeft: 42 }}
            placeholder="Search bean, dripper…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        {/* Horizontal Filter Chips */}
        <div className="h-scroll" style={{ marginBottom: 18 }}>
          {FILTERS.map((f) => {
            const active = filter === f.id;
            const chipLabel =
              f.id === "drafts" && draftCount > 0 ? `${f.label} (${draftCount})` : f.label;
            return (
              <button
                key={f.id}
                type="button"
                className={`bt-pill tap ${active ? "yellow" : ""}`}
                onClick={() => handleSelectFilter(f.id)}
              >
                {chipLabel}
              </button>
            );
          })}
        </div>
      </div>

      {loading ? (
        <div className="bt-card">Loading history…</div>
      ) : grouped.length === 0 ? (
        <div className="bt-card" style={{ textAlign: "center", padding: 24 }}>
          <div className="font-display" style={{ fontSize: 17, marginBottom: 6 }}>
            No matching brews
          </div>
          <p style={{ margin: "0 0 14px", fontSize: 14, color: "var(--ink-soft)" }}>
            Try clearing your filter or record a new pour-over.
          </p>
          <Link to="/new" className="bt-btn yellow sm">
            Start a brew
          </Link>
        </div>
      ) : (
        grouped.map(([heading, items]) => (
          <section key={heading} style={{ marginBottom: 20 }}>
            <div className="kicker" style={{ marginBottom: 10 }}>
              {heading}
            </div>
            <div className="history-list-grid">
              {items.map((b, idx) => {
                const { day, mon } = dateParts(b.created_at);
                const bg = DATE_TILE_COLORS[idx % DATE_TILE_COLORS.length];
                const isRed = bg === "var(--red)";
                const badge = getBrewStatusBadge(b);
                const dest = getBrewDestination(b);

                return (
                  <Link
                    key={b.brew_id}
                    to={dest}
                    className="bt-card"
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 12,
                      padding: "12px 14px",
                    }}
                  >
                    <div
                      className="date-tile"
                      style={{ background: bg, color: isRed ? "#FFFFFF" : "var(--ink)" }}
                    >
                      <span className="font-display" style={{ fontSize: 20 }}>{day}</span>
                      <span style={{ fontSize: 10.5, fontWeight: 700, marginTop: 2 }}>{mon}</span>
                    </div>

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
                      <div style={{ fontSize: 13, color: "var(--ink-soft)", marginTop: 2 }}>
                        {dripperLabel(b.dripper, true)}
                        {b.dose_g != null && b.water_g != null
                          ? ` · ${b.dose_g} g / ${b.water_g} g`
                          : ""}
                        {b.total_brew_time_s != null
                          ? ` · ${formatDuration(b.total_brew_time_s)}`
                          : isDraftBrew(b)
                            ? " · Waiting for video"
                            : ""}
                      </div>
                    </div>

                    <span className={`bt-pill ${badge.tone}`}>{badge.shortLabel}</span>
                  </Link>
                );
              })}
            </div>
          </section>
        ))
      )}
    </div>
  );
}
