import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import {
  FlipCameraIcon,
  GalleryIcon,
  MicOffIcon,
} from "../components/Icons.jsx";
import { formatDuration } from "../utils/brewHelpers.js";

export default function CapturePage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const galleryRef = useRef(null);

  const [facingMode, setFacingMode] = useState("environment");
  const [cameraReady, setCameraReady] = useState(false);
  const [cameraError, setCameraError] = useState("");
  const [recording, setRecording] = useState(false);
  const [elapsedS, setElapsedS] = useState(0);
  const [checks, setChecks] = useState({ dripper: true, scale: true, kettle: false });

  useEffect(() => {
    let cancelled = false;
    async function openCamera() {
      setCameraError("");
      if (!navigator.mediaDevices?.getUserMedia) {
        setCameraError("In-browser camera unavailable here — tap the gallery button to film or choose a video.");
        return;
      }
      try {
        if (streamRef.current) {
          streamRef.current.getTracks().forEach((t) => t.stop());
        }
        // Strictly video-only (audio: false) so voices are never captured.
        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: { ideal: facingMode },
            width: { ideal: 1920 },
            height: { ideal: 1080 },
            frameRate: { ideal: 30 },
          },
          audio: false,
        });
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
        }
        setCameraReady(true);
      } catch {
        if (!cancelled) {
          setCameraReady(false);
          setCameraError("Camera access blocked or unsupported. Use the gallery button to record or pick a video.");
        }
      }
    }
    openCamera();
    return () => {
      cancelled = true;
      if (streamRef.current) {
        streamRef.current.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
      }
    };
  }, [facingMode]);

  useEffect(() => {
    if (!recording) return;
    const timer = setInterval(() => {
      setElapsedS((s) => s + 1);
    }, 1000);
    return () => clearInterval(timer);
  }, [recording]);

  function finishWithFile(file) {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
    }
    navigate(`/brews/${id}/progress`, {
      state: { pendingFile: file, brewLabel: location.state?.brewLabel },
    });
  }

  function toggleRecord() {
    if (recording && recorderRef.current) {
      recorderRef.current.stop();
      setRecording(false);
      return;
    }

    if (!streamRef.current || typeof MediaRecorder === "undefined") {
      galleryRef.current?.click();
      return;
    }

    chunksRef.current = [];
    const mimeCandidates = ["video/mp4", "video/webm;codecs=vp9", "video/webm"];
    const supportedMime = mimeCandidates.find((m) => MediaRecorder.isTypeSupported?.(m)) || "";

    try {
      const rec = supportedMime
        ? new MediaRecorder(streamRef.current, { mimeType: supportedMime })
        : new MediaRecorder(streamRef.current);

      rec.ondataavailable = (evt) => {
        if (evt.data && evt.data.size > 0) {
          chunksRef.current.push(evt.data);
        }
      };
      rec.onstop = () => {
        const mime = rec.mimeType || supportedMime || "video/mp4";
        const ext = mime.includes("webm") ? "webm" : "mp4";
        const blob = new Blob(chunksRef.current, { type: mime });
        const file = new File([blob], `brew_${id}.${ext}`, { type: mime });
        finishWithFile(file);
      };

      recorderRef.current = rec;
      setElapsedS(0);
      rec.start(1000);
      setRecording(true);
    } catch {
      galleryRef.current?.click();
    }
  }

  function handleGalleryPick(event) {
    const file = event.target.files?.[0];
    if (file) finishWithFile(file);
  }

  return (
    <div className="capture-screen">
      {/* Top Status Bar */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <button
          type="button"
          className="bt-icon-btn"
          aria-label="Close capture"
          onClick={() => navigate(`/brews/${id}`)}
        >
          ✕
        </button>

        <span className="bt-pill yellow" style={{ fontSize: 12.5, padding: "6px 12px" }}>
          <MicOffIcon size={15} />
          <span>Audio removed on upload</span>
        </span>

        <span
          className="bt-pill font-mono"
          style={{
            background: "#16140F",
            color: "#FFFFFF",
            borderColor: "#FFFBF1",
            minWidth: 74,
          }}
        >
          <span
            style={{
              width: 9,
              height: 9,
              borderRadius: "50%",
              background: "var(--red)",
              display: "inline-block",
            }}
          />
          <span>{formatDuration(elapsedS)}</span>
        </span>
      </div>

      {/* Framed Viewfinder */}
      <div className="viewfinder-box">
        <video
          ref={videoRef}
          autoPlay
          playsInline
          muted
          className="viewfinder-video"
          style={{ opacity: cameraReady ? 1 : 0 }}
        />

        <div className="corner-bracket corner-tl" />
        <div className="corner-bracket corner-tr" />
        <div className="corner-bracket corner-bl" />
        <div className="corner-bracket corner-br" />

        <div
          className="font-hand"
          style={{
            position: "relative",
            zIndex: 2,
            fontSize: 24,
            color: "#FFFBF1",
            textShadow: "0 2px 6px rgba(0,0,0,0.65)",
          }}
        >
          keep the dripper in frame
        </div>

        {/* Center Dripper Guide Silhouette */}
        <div
          style={{
            position: "relative",
            zIndex: 2,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            pointerEvents: "none",
          }}
        >
          <svg width="160" height="150" viewBox="0 0 180 165" fill="none" aria-hidden="true">
            <g stroke="rgba(246, 238, 220, 0.45)" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M35 28H145L114 82H66L35 28Z" />
              <path d="M60 28L76 82M90 28V82M120 28L104 82" />
              <path d="M48 88H132V112C132 126 120 137 106 137H74C60 137 48 126 48 112V88Z" />
              <path d="M132 97H144C152 97 157 103 157 110C157 117 152 123 144 123H132" />
            </g>
          </svg>
          {cameraError && (
            <div
              style={{
                marginTop: 8,
                maxWidth: 260,
                textAlign: "center",
                fontSize: 13,
                background: "rgba(22,20,15,0.82)",
                padding: "8px 12px",
                borderRadius: 10,
                color: "#F6EEDC",
              }}
            >
              {cameraError}
            </div>
          )}
        </div>

        {/* Bottom Scale Target + Checklist Pills */}
        <div style={{ position: "relative", zIndex: 2, width: "100%" }}>
          <div
            style={{
              width: 118,
              height: 52,
              border: "2.5px dashed rgba(255,251,241,0.7)",
              borderRadius: 12,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              fontSize: 12,
              fontWeight: 700,
              letterSpacing: "0.08em",
              color: "#FFFBF1",
              marginBottom: 14,
              marginLeft: 8,
            }}
          >
            SCALE
          </div>

          <div style={{ display: "flex", justifyContent: "center", gap: 8, flexWrap: "wrap" }}>
            {[
              ["dripper", "Dripper"],
              ["scale", "Scale"],
              ["kettle", "Kettle"],
            ].map(([key, label]) => {
              const active = checks[key];
              return (
                <button
                  key={key}
                  type="button"
                  className="bt-pill"
                  onClick={() => setChecks((prev) => ({ ...prev, [key]: !prev[key] }))}
                  style={{ minHeight: 36, padding: "5px 12px", cursor: "pointer" }}
                >
                  <span
                    style={{
                      width: 11,
                      height: 11,
                      borderRadius: "50%",
                      border: "2px solid var(--ink)",
                      background: active ? "var(--mint)" : "transparent",
                    }}
                  />
                  <span>{label}</span>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Bottom Camera Controls */}
      <div>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-around",
            marginBottom: 12,
          }}
        >
          <input
            ref={galleryRef}
            type="file"
            accept="video/*"
            capture="environment"
            style={{ display: "none" }}
            onChange={handleGalleryPick}
          />
          <button
            type="button"
            aria-label="Pick or capture video"
            onClick={() => galleryRef.current?.click()}
            style={{
              width: 52,
              height: 52,
              borderRadius: 14,
              border: "3px solid #FFFBF1",
              background: "#232018",
              color: "#FFFBF1",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              cursor: "pointer",
            }}
          >
            <GalleryIcon size={24} />
          </button>

          <button
            type="button"
            className="shutter-btn"
            aria-label={recording ? "Stop recording" : "Start recording"}
            onClick={toggleRecord}
          >
            <span className={`shutter-inner ${recording ? "recording" : ""}`} />
          </button>

          <button
            type="button"
            aria-label="Switch camera"
            onClick={() =>
              setFacingMode((m) => (m === "environment" ? "user" : "environment"))
            }
            style={{
              width: 52,
              height: 52,
              borderRadius: 14,
              border: "3px solid #FFFBF1",
              background: "#232018",
              color: "#FFFBF1",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              cursor: "pointer",
            }}
          >
            <FlipCameraIcon size={24} />
          </button>
        </div>

        <div
          className="font-hand"
          style={{ textAlign: "center", fontSize: 21, color: "#FFFBF1" }}
        >
          prop the phone up · landscape works best
        </div>
      </div>
    </div>
  );
}
