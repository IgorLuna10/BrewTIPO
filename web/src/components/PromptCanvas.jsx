import { useRef } from "react";

const COLORS = ["#2B45D6", "#6FD19A", "#FFD23F", "#F0483A", "#8FB0FF", "#16140F"];

export default function PromptCanvas({
  frameUrl,
  prompts,
  activeFrame,
  activeLabel,
  positive,
  onAddPoint,
}) {
  const imgRef = useRef(null);

  function handleClick(event) {
    if (!imgRef.current || !activeLabel) return;
    const rect = imgRef.current.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const x = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    onAddPoint(activeLabel, {
      x: Number(x.toFixed(4)),
      y: Number(y.toFixed(4)),
      positive,
    });
  }

  const visiblePrompts =
    activeFrame == null
      ? prompts
      : prompts.filter((item) => item.frame === activeFrame);

  return (
    <div
      style={{
        position: "relative",
        border: "3px solid var(--ink)",
        borderRadius: 14,
        overflow: "hidden",
        background: "#16140F",
      }}
    >
      <img
        ref={imgRef}
        src={frameUrl}
        alt="Selected brew frame"
        onClick={handleClick}
        style={{ display: "block", width: "100%", height: "auto", cursor: "crosshair" }}
      />
      {visiblePrompts.map((item, groupIdx) =>
        item.points.map((pt, ptIdx) => (
          <div
            key={`${item.label}-${item.frame}-${ptIdx}`}
            title={`${item.label} @ frame ${item.frame}`}
            style={{
              position: "absolute",
              left: `${pt.x * 100}%`,
              top: `${pt.y * 100}%`,
              transform: "translate(-50%, -50%)",
              width: 18,
              height: 18,
              borderRadius: "50%",
              background: pt.positive ? COLORS[groupIdx % COLORS.length] : "#FFFBF1",
              border: `3px solid ${pt.positive ? "#FFFBF1" : "#F0483A"}`,
              boxShadow: "0 2px 4px rgba(0,0,0,0.45)",
              pointerEvents: "none",
            }}
          />
        )),
      )}
    </div>
  );
}
