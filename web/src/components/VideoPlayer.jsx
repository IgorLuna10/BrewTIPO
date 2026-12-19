import { useEffect, useRef, useState } from "react";

export default function VideoPlayer({
  rawUrl,
  overlayUrl,
  videoRef,
  onTimeChange,
  onDurationChange,
}) {
  const [mode, setMode] = useState(overlayUrl ? "overlay" : "raw");
  const pendingSeekRef = useRef(null);
  const activeUrl = mode === "overlay" && overlayUrl ? overlayUrl : rawUrl;

  useEffect(() => {
    if (!overlayUrl && mode === "overlay") {
      setMode("raw");
    }
  }, [overlayUrl, mode]);

  function handleModeChange(nextMode) {
    const currentT = videoRef.current ? videoRef.current.currentTime : 0;
    pendingSeekRef.current = currentT > 0 ? currentT : null;
    setMode(nextMode);
  }

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, gap: 10 }}>
        <div>
          <span className="section-kicker">Video Playback</span>
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          <button
            type="button"
            className={`btn small ${mode === "raw" ? "primary" : ""}`}
            onClick={() => handleModeChange("raw")}
            disabled={!rawUrl}
          >
            Raw Capture
          </button>
          <button
            type="button"
            className={`btn small ${mode === "overlay" ? "primary" : ""}`}
            onClick={() => handleModeChange("overlay")}
            disabled={!overlayUrl}
          >
            TIPO Mask Overlay
          </button>
        </div>
      </div>
      {activeUrl ? (
        <video
          ref={videoRef}
          src={activeUrl}
          controls
          playsInline
          onTimeUpdate={(e) => onTimeChange?.(e.currentTarget.currentTime)}
          onLoadedMetadata={(e) => {
            if (pendingSeekRef.current !== null) {
              e.currentTarget.currentTime = pendingSeekRef.current;
              pendingSeekRef.current = null;
            }
            onDurationChange?.(e.currentTarget.duration || 0);
          }}
          style={{ width: "100%", borderRadius: 6, background: "#000", display: "block" }}
        />
      ) : (
        <div style={{ padding: 24, textAlign: "center", color: "var(--muted)" }}>
          No video uploaded yet.
        </div>
      )}
    </div>
  );
}
