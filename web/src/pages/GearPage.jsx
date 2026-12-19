import { useCallback, useEffect, useRef, useState } from "react";
import { getMyGear, saveMyGear } from "../api/client.js";
import { GearCategoryIcon } from "../components/Icons.jsx";
import {
  buildGearProfileFromItems,
  hydrateGearItems,
} from "../utils/brewHelpers.js";

const COLOR_OPTIONS = ["yellow", "card", "sky", "mint", "cobalt"];
const HOLD_DELAY_MS = 220;
const MOVE_CANCEL_PX = 10;

function moveItem(list, fromId, toId) {
  const fromIdx = list.findIndex((i) => i.id === fromId);
  const toIdx = list.findIndex((i) => i.id === toId);
  if (fromIdx === -1 || toIdx === -1 || fromIdx === toIdx) return list;
  const copy = [...list];
  const [moved] = copy.splice(fromIdx, 1);
  copy.splice(toIdx, 0, moved);
  return copy;
}

export default function GearPage() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [draggingId, setDraggingId] = useState(null);
  const [error, setError] = useState("");
  const [statusMsg, setStatusMsg] = useState("");

  const itemsRef = useRef(items);
  itemsRef.current = items;

  const holdTimerRef = useRef(null);
  const dragSessionRef = useRef({
    active: false,
    itemId: null,
    startX: 0,
    startY: 0,
    initialOrder: "",
  });
  const suppressClickRef = useRef(false);

  const [draft, setDraft] = useState({
    category: "dripper",
    name: "",
    subtitle: "",
    usual_clicks: "",
    tds_ppm: "",
    color: "yellow",
  });

  useEffect(() => {
    getMyGear()
      .then((profile) => setItems(hydrateGearItems(profile)))
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  const persist = useCallback(async (nextItems, message) => {
    setSaving(true);
    setError("");
    setStatusMsg("");
    try {
      const saved = await saveMyGear(buildGearProfileFromItems(nextItems));
      setItems(hydrateGearItems(saved));
      if (message) setStatusMsg(message);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }, []);

  // Prevent page scrolling on mobile while actively dragging a held gear card
  useEffect(() => {
    if (!draggingId) return undefined;

    function preventTouchScroll(evt) {
      evt.preventDefault();
    }

    window.addEventListener("touchmove", preventTouchScroll, { passive: false });
    return () => {
      window.removeEventListener("touchmove", preventTouchScroll);
    };
  }, [draggingId]);

  // Global pointer listeners to track hold, drag-over-card swapping, and drop
  useEffect(() => {
    function cancelPendingHold() {
      if (holdTimerRef.current) {
        clearTimeout(holdTimerRef.current);
        holdTimerRef.current = null;
      }
    }

    function handlePointerMove(evt) {
      const sess = dragSessionRef.current;
      if (!sess.itemId) return;

      if (!sess.active) {
        const dx = evt.clientX - sess.startX;
        const dy = evt.clientY - sess.startY;
        if (Math.hypot(dx, dy) > MOVE_CANCEL_PX) {
          cancelPendingHold();
          sess.itemId = null;
        }
        return;
      }

      const elements = document.elementsFromPoint(evt.clientX, evt.clientY);
      const cardEl = elements.find((el) => el.dataset?.gearId);
      const overId = cardEl?.dataset?.gearId;
      if (overId && overId !== sess.itemId) {
        setItems((prev) => {
          const next = moveItem(prev, sess.itemId, overId);
          itemsRef.current = next;
          return next;
        });
      }
    }

    function handlePointerEnd() {
      const sess = dragSessionRef.current;
      cancelPendingHold();

      if (sess.active) {
        const finalOrder = itemsRef.current.map((i) => i.id).join(",");
        const changed = finalOrder !== sess.initialOrder;
        sess.active = false;
        sess.itemId = null;
        setDraggingId(null);

        suppressClickRef.current = true;
        setTimeout(() => {
          suppressClickRef.current = false;
        }, 80);

        if (changed) {
          persist(itemsRef.current, "Gear order saved.");
        }
      } else {
        sess.itemId = null;
      }
    }

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerEnd);
    window.addEventListener("pointercancel", handlePointerEnd);
    return () => {
      cancelPendingHold();
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerEnd);
      window.removeEventListener("pointercancel", handlePointerEnd);
    };
  }, [persist]);

  function handleCardPointerDown(item, evt) {
    if (evt.button != null && evt.button !== 0) return;
    if (evt.target.closest("button[data-delete='true']")) return;
    if (saving) return;

    if (holdTimerRef.current) {
      clearTimeout(holdTimerRef.current);
    }

    dragSessionRef.current = {
      active: false,
      itemId: item.id,
      startX: evt.clientX,
      startY: evt.clientY,
      initialOrder: itemsRef.current.map((i) => i.id).join(","),
    };

    holdTimerRef.current = setTimeout(() => {
      holdTimerRef.current = null;
      if (dragSessionRef.current.itemId !== item.id) return;
      dragSessionRef.current.active = true;
      suppressClickRef.current = true;
      setDraggingId(item.id);
      if (typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
        navigator.vibrate(15);
      }
    }, HOLD_DELAY_MS);
  }

  function handleToggleDefault(target) {
    if (suppressClickRef.current || draggingId) return;
    const next = items.map((item) => {
      if (item.category !== target.category) return item;
      return { ...item, is_default: item.id === target.id };
    });
    persist(next, `${target.name} set as default ${target.category}.`);
  }

  function handleKeyboardMove(item, evt) {
    if (evt.altKey && (evt.key === "ArrowLeft" || evt.key === "ArrowRight")) {
      evt.preventDefault();
      const idx = items.findIndex((i) => i.id === item.id);
      const targetIdx = evt.key === "ArrowLeft" ? idx - 1 : idx + 1;
      if (targetIdx < 0 || targetIdx >= items.length) return;
      const next = moveItem(items, item.id, items[targetIdx].id);
      setItems(next);
      persist(next, "Gear order saved.");
      return;
    }
    if (evt.key === "Enter" || evt.key === " ") {
      evt.preventDefault();
      handleToggleDefault(item);
    }
  }

  function handleRemove(targetId, evt) {
    evt.stopPropagation();
    const next = items.filter((i) => i.id !== targetId);
    persist(next, "Gear item removed.");
  }

  function handleAddSubmit(event) {
    event.preventDefault();
    const cleanedName = draft.name.trim();
    if (!cleanedName) return;

    const clicksNum = draft.usual_clicks !== "" ? Number(draft.usual_clicks) : null;
    const tdsNum = draft.tds_ppm !== "" ? Number(draft.tds_ppm) : null;
    const autoSub =
      draft.subtitle.trim() ||
      (clicksNum != null
        ? `${clicksNum} clicks usual`
        : tdsNum != null
          ? `${tdsNum} ppm`
          : draft.category);

    const newItem = {
      id: `gear-${Date.now()}`,
      category: draft.category,
      name: cleanedName,
      subtitle: autoSub,
      is_default: !items.some((i) => i.category === draft.category && i.is_default),
      usual_clicks: clicksNum,
      tds_ppm: tdsNum,
      color: draft.color,
    };

    const next = [...items, newItem];
    setShowAdd(false);
    setDraft({
      category: "dripper",
      name: "",
      subtitle: "",
      usual_clicks: "",
      tds_ppm: "",
      color: "yellow",
    });
    persist(next, `Added ${cleanedName}.`);
  }

  return (
    <div className="page-scroll">
      <header className="screen-header">
        <div>
          <h1 className="font-display" style={{ margin: 0, fontSize: 32 }}>
            My gear
          </h1>
          <div className="font-hand" style={{ fontSize: 24, color: "var(--cobalt)" }}>
            tools of the trade
          </div>
        </div>
        {items.length > 1 && (
          <span className={`bt-pill ${draggingId ? "yellow" : ""}`} style={{ fontSize: 12.5 }}>
            {draggingId ? "Drop to place" : "Hold to reorder"}
          </span>
        )}
      </header>

      {error && <div className="bt-error">{error}</div>}
      {statusMsg && <div className="bt-success">{statusMsg}</div>}

      {loading ? (
        <div className="bt-card">Loading gear…</div>
      ) : (
        <>
          <div
            className={`gear-grid ${draggingId ? "is-reordering" : ""}`}
            style={{ marginBottom: 16 }}
          >
            {items.map((item) => {
              const isDarkCard = item.color === "cobalt" || item.color === "red";
              const isDragging = draggingId === item.id;
              return (
                <div
                  key={item.id}
                  data-gear-id={item.id}
                  role="button"
                  tabIndex={0}
                  aria-grabbed={isDragging}
                  className={`bt-card gear-card ${item.color} ${isDragging ? "is-dragging" : ""}`}
                  onPointerDown={(e) => handleCardPointerDown(item, e)}
                  onContextMenu={(e) => {
                    if (draggingId || holdTimerRef.current) e.preventDefault();
                  }}
                  onClick={() => handleToggleDefault(item)}
                  onKeyDown={(e) => handleKeyboardMove(item, e)}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "flex-start",
                      gap: 6,
                    }}
                  >
                    <GearCategoryIcon
                      category={item.category}
                      name={item.name}
                      size={32}
                      color={isDarkCard ? "#FFFFFF" : "#16140F"}
                    />
                    <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                      {item.is_default && (
                        <span
                          className="bt-pill"
                          style={{ fontSize: 11.5, padding: "2px 8px", minHeight: 24 }}
                        >
                          default
                        </span>
                      )}
                      <button
                        type="button"
                        data-delete="true"
                        aria-label={`Delete ${item.name}`}
                        onClick={(e) => handleRemove(item.id, e)}
                        style={{
                          width: 26,
                          height: 26,
                          borderRadius: "50%",
                          border: "2px solid var(--ink)",
                          background: "var(--card)",
                          color: "var(--ink)",
                          fontSize: 12,
                          fontWeight: 700,
                          cursor: "pointer",
                          display: "inline-flex",
                          alignItems: "center",
                          justifyContent: "center",
                        }}
                      >
                        ✕
                      </button>
                    </div>
                  </div>

                  <div style={{ marginTop: 18 }}>
                    <div style={{ fontWeight: 700, fontSize: 16, lineHeight: 1.2 }}>
                      {item.name}
                    </div>
                    <div
                      style={{
                        fontSize: 13,
                        marginTop: 4,
                        color: isDarkCard ? "rgba(255,255,255,0.88)" : "var(--ink-soft)",
                      }}
                    >
                      {item.subtitle || item.category}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          <button
            type="button"
            className="bt-card dashed"
            disabled={saving}
            onClick={() => setShowAdd((v) => !v)}
            style={{
              width: "100%",
              minHeight: 56,
              fontWeight: 700,
              fontSize: 16,
              cursor: "pointer",
            }}
          >
            {showAdd ? "Close form" : "+ Add gear"}
          </button>

          {showAdd && (
            <form className="bt-card" onSubmit={handleAddSubmit} style={{ marginTop: 14 }}>
              <div className="kicker" style={{ marginBottom: 12 }}>New equipment</div>

              <div style={{ marginBottom: 12 }}>
                <label className="bt-label" htmlFor="gear-cat">Category</label>
                <select
                  id="gear-cat"
                  className="bt-select"
                  value={draft.category}
                  onChange={(e) => setDraft((d) => ({ ...d, category: e.target.value }))}
                >
                  <option value="dripper">Dripper</option>
                  <option value="grinder">Grinder</option>
                  <option value="kettle">Kettle</option>
                  <option value="water">Water profile</option>
                  <option value="scale">Scale</option>
                  <option value="filter">Paper filter</option>
                </select>
              </div>

              <div style={{ marginBottom: 12 }}>
                <label className="bt-label" htmlFor="gear-name">Name</label>
                <input
                  id="gear-name"
                  className="bt-input"
                  placeholder="e.g. Kono Meimon 01"
                  value={draft.name}
                  onChange={(e) => setDraft((d) => ({ ...d, name: e.target.value }))}
                  required
                />
              </div>

              <div style={{ marginBottom: 12 }}>
                <label className="bt-label" htmlFor="gear-sub">Subtitle</label>
                <input
                  id="gear-sub"
                  className="bt-input"
                  placeholder="e.g. Resin dripper"
                  value={draft.subtitle}
                  onChange={(e) => setDraft((d) => ({ ...d, subtitle: e.target.value }))}
                />
              </div>

              {draft.category === "grinder" && (
                <div style={{ marginBottom: 12 }}>
                  <label className="bt-label" htmlFor="gear-clicks">Usual clicks</label>
                  <input
                    id="gear-clicks"
                    type="number"
                    className="bt-input font-mono"
                    placeholder="22"
                    value={draft.usual_clicks}
                    onChange={(e) => setDraft((d) => ({ ...d, usual_clicks: e.target.value }))}
                  />
                </div>
              )}

              {draft.category === "water" && (
                <div style={{ marginBottom: 12 }}>
                  <label className="bt-label" htmlFor="gear-tds">TDS (ppm)</label>
                  <input
                    id="gear-tds"
                    type="number"
                    className="bt-input font-mono"
                    placeholder="130"
                    value={draft.tds_ppm}
                    onChange={(e) => setDraft((d) => ({ ...d, tds_ppm: e.target.value }))}
                  />
                </div>
              )}

              <div style={{ marginBottom: 14 }}>
                <label className="bt-label">Card colour</label>
                <div style={{ display: "flex", gap: 8 }}>
                  {COLOR_OPTIONS.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setDraft((d) => ({ ...d, color: c }))}
                      style={{
                        width: 40,
                        height: 40,
                        borderRadius: 10,
                        border: draft.color === c ? "4px solid var(--ink)" : "2px solid var(--ink)",
                        background: `var(--${c})`,
                        cursor: "pointer",
                      }}
                      aria-label={`Colour ${c}`}
                    />
                  ))}
                </div>
              </div>

              <button type="submit" className="bt-btn yellow full" disabled={saving}>
                {saving ? "Saving…" : "Save to My gear"}
              </button>
            </form>
          )}
        </>
      )}
    </div>
  );
}
