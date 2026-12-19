export const DRIPPER_LABELS = {
  v60: "Hario V60",
  origami: "Origami",
  hario_switch: "Switch",
};

export const DRIPPER_SHORT = {
  v60: "V60",
  origami: "Origami",
  hario_switch: "Switch",
};

export function dripperLabel(code, short = false) {
  if (!code) return "Pour-over";
  return (short ? DRIPPER_SHORT[code] : DRIPPER_LABELS[code]) || code;
}

export function formatDuration(seconds) {
  if (seconds == null || Number.isNaN(Number(seconds))) return "—";
  const total = Math.max(0, Math.round(Number(seconds)));
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function formatRatio(doseG, waterG) {
  if (!doseG || !waterG || doseG <= 0) return "—";
  return `1:${(waterG / doseG).toFixed(1)}`;
}

export function ratingOutOfFive(overall, scale = "1-9") {
  if (overall == null) return null;
  if (scale === "1-5" || scale === "1-5 quick") {
    return Math.max(1, Math.min(5, Math.round(overall)));
  }
  return Math.max(1, Math.min(5, Math.round((overall / 9) * 5)));
}

export function computeDashboardStats(brews = []) {
  const totalBrews = brews.length;

  const rated = brews
    .map((b) => ratingOutOfFive(b.overall_rating, b.overall_scale))
    .filter((v) => v != null);
  const avgTaste5 = rated.length
    ? Math.round((rated.reduce((sum, v) => sum + v, 0) / rated.length) * 10) / 10
    : null;

  const hourBuckets = new Map();
  for (const b of brews) {
    const dt = new Date(b.created_at);
    if (Number.isNaN(dt.getTime())) continue;
    const hr = dt.getHours();
    hourBuckets.set(hr, (hourBuckets.get(hr) || 0) + 1);
  }
  let bestHourLabel = "8 am";
  if (hourBuckets.size > 0) {
    let topHr = 8;
    let topCount = -1;
    for (const [hr, cnt] of hourBuckets.entries()) {
      if (cnt > topCount) {
        topCount = cnt;
        topHr = hr;
      }
    }
    const suffix = topHr >= 12 ? "pm" : "am";
    const h12 = topHr % 12 === 0 ? 12 : topHr % 12;
    bestHourLabel = `${h12} ${suffix}`;
  }

  // Monday = 0 .. Sunday = 6 over trailing 28 days
  const now = new Date();
  const cutoff = Date.now() - 28 * 24 * 60 * 60 * 1000;
  const counts = [0, 0, 0, 0, 0, 0, 0];
  let brewsThisMonth = 0;
  const durations = [];

  for (const b of brews) {
    if (b.total_brew_time_s != null && Number(b.total_brew_time_s) > 0) {
      durations.push(Number(b.total_brew_time_s));
    }
    const dt = new Date(b.created_at);
    if (Number.isNaN(dt.getTime())) continue;
    if (dt.getFullYear() === now.getFullYear() && dt.getMonth() === now.getMonth()) {
      brewsThisMonth += 1;
    }
    if (dt.getTime() < cutoff) continue;
    const mondayIdx = (dt.getDay() + 6) % 7;
    counts[mondayIdx] += 1;
  }

  const avgBrewTimeS = durations.length
    ? Math.round(durations.reduce((sum, v) => sum + v, 0) / durations.length)
    : null;

  const labels = ["M", "T", "W", "T", "F", "S", "S"];
  const shortDays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const maxCount = Math.max(...counts, 1);
  const peakIdx = counts.reduce((best, val, idx) => (val > counts[best] ? idx : best), 0);
  const bestWeekdayCount = counts[peakIdx] || 0;
  const bestWeekdayLabel = bestWeekdayCount > 0 ? shortDays[peakIdx] : "—";

  return {
    totalBrews,
    brewsThisMonth,
    avgTaste5,
    avgBrewTimeS,
    bestHourLabel,
    bestWeekdayLabel,
    bestWeekdayCount,
    weekdayBars: labels.map((label, idx) => ({
      label,
      shortDay: shortDays[idx],
      count: counts[idx],
      heightPct: counts[idx] > 0 ? Math.max(16, Math.round((counts[idx] / maxCount) * 100)) : 10,
      isPeak: counts[idx] > 0 && idx === peakIdx,
    })),
  };
}

export const DEFAULT_GEAR_ITEMS = [
  {
    id: "gear-v60",
    category: "dripper",
    name: "Hario V60 02",
    subtitle: "Ceramic dripper",
    is_default: true,
    usual_clicks: null,
    tds_ppm: null,
    color: "yellow",
  },
  {
    id: "gear-origami",
    category: "dripper",
    name: "Origami M",
    subtitle: "Resin dripper",
    is_default: false,
    usual_clicks: null,
    tds_ppm: null,
    color: "card",
  },
  {
    id: "gear-switch",
    category: "dripper",
    name: "Hario Switch 02",
    subtitle: "Valve immersion",
    is_default: false,
    usual_clicks: null,
    tds_ppm: null,
    color: "sky",
  },
  {
    id: "gear-c40",
    category: "grinder",
    name: "Comandante C40",
    subtitle: "22 clicks usual",
    is_default: true,
    usual_clicks: 22,
    tds_ppm: null,
    color: "mint",
  },
  {
    id: "gear-stagg",
    category: "kettle",
    name: "Fellow Stagg EKG",
    subtitle: "Gooseneck kettle",
    is_default: true,
    usual_clicks: null,
    tds_ppm: null,
    color: "card",
  },
  {
    id: "gear-water",
    category: "water",
    name: "Tap water",
    subtitle: "130 ppm",
    is_default: true,
    usual_clicks: null,
    tds_ppm: 130,
    color: "cobalt",
  },
];

export function hydrateGearItems(profile) {
  if (profile?.items && profile.items.length > 0) {
    return profile.items;
  }
  const hasAnyList =
    (profile?.drippers?.length || 0) +
      (profile?.grinders?.length || 0) +
      (profile?.kettles?.length || 0) +
      (profile?.scales?.length || 0) +
      (profile?.filters?.length || 0) >
    0;

  if (!hasAnyList) {
    return DEFAULT_GEAR_ITEMS;
  }

  const out = [];
  const palette = ["yellow", "card", "sky", "mint", "cobalt"];
  const addList = (list, category, subtitle) => {
    (list || []).forEach((name, idx) => {
      out.push({
        id: `gear-${category}-${idx}`,
        category,
        name,
        subtitle,
        is_default: idx === 0,
        usual_clicks: null,
        tds_ppm: null,
        color: palette[out.length % palette.length],
      });
    });
  };
  addList(profile.drippers, "dripper", "Pour-over dripper");
  addList(profile.grinders, "grinder", "Hand / electric grinder");
  addList(profile.kettles, "kettle", "Gooseneck kettle");
  addList(profile.scales, "scale", "Coffee scale");
  addList(profile.filters, "filter", "Paper filter");
  return out;
}

export function buildGearProfileFromItems(items) {
  const unique = (cat) => [
    ...new Set(items.filter((i) => i.category === cat).map((i) => i.name.trim()).filter(Boolean)),
  ];
  return {
    drippers: unique("dripper"),
    filters: unique("filter"),
    grinders: unique("grinder"),
    kettles: unique("kettle"),
    scales: unique("scale"),
    items,
  };
}

export function getTasterName() {
  try {
    return window.localStorage.getItem("brewtipo.tasterName") || "barista";
  } catch {
    return "barista";
  }
}

export function setTasterName(name) {
  try {
    window.localStorage.setItem("brewtipo.tasterName", (name || "").trim() || "barista");
  } catch {
    // Ignore storage errors
  }
}

export function getDefaultDatasetConsent() {
  try {
    return window.localStorage.getItem("brewtipo.defaultConsent") === "true";
  } catch {
    return false;
  }
}

export function setDefaultDatasetConsent(val) {
  try {
    window.localStorage.setItem("brewtipo.defaultConsent", val ? "true" : "false");
  } catch {
    // Ignore storage errors
  }
}

export const MAX_VIDEO_BYTES = 500 * 1024 * 1024;

export function isDraftBrew(brew) {
  if (!brew) return false;
  if (brew.job_status === "queued" || brew.job_status === "running" || brew.job_status === "succeeded") {
    return false;
  }
  return !brew.has_video;
}

export function getBrewDestination(brew) {
  if (!brew) return "/new";
  if (brew.job_status === "queued" || brew.job_status === "running") {
    return `/brews/${brew.brew_id}/progress`;
  }
  return `/brews/${brew.brew_id}`;
}

export function getBrewStatusBadge(brew) {
  if (!brew) return { label: "Draft", shortLabel: "Draft", tone: "yellow" };
  if (brew.job_status === "running") {
    const pct = `${Math.round((brew.analysis_progress || 0) * 100)}%`;
    return { label: pct, shortLabel: pct, tone: "cobalt" };
  }
  if (brew.job_status === "queued") {
    return { label: "Queued", shortLabel: "Queued", tone: "cobalt" };
  }
  if (brew.job_status === "failed") {
    return { label: "Retry", shortLabel: "Retry", tone: "red" };
  }
  if (isDraftBrew(brew)) {
    return { label: "Draft · No video", shortLabel: "Add video", tone: "yellow" };
  }
  const rating5 = ratingOutOfFive(brew.overall_rating, brew.overall_scale);
  if (rating5 != null) {
    const text = `${rating5} / 5`;
    return { label: text, shortLabel: text, tone: "" };
  }
  if (!brew.has_sensory) {
    return { label: "Taste it", shortLabel: "Taste it", tone: "sky" };
  }
  if (brew.job_status === "succeeded") {
    return { label: "Analyzed", shortLabel: "Analyzed", tone: "mint" };
  }
  return { label: "Ready", shortLabel: "Ready", tone: "mint" };
}

export function parseClicksFromSetting(grindSetting) {
  if (!grindSetting) return 22;
  const m = String(grindSetting).match(/\d+/);
  return m ? Number(m[0]) : 22;
}
