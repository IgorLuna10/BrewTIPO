import { useState } from "react";
import {
  changePassword,
  getApiBaseUrl,
  logout,
  setApiBaseUrl,
} from "../api/client.js";
import {
  getDefaultDatasetConsent,
  getTasterName,
  setDefaultDatasetConsent,
  setTasterName,
} from "../utils/brewHelpers.js";
import { LogOutIcon } from "../components/Icons.jsx";
import PasswordChecklist from "../components/PasswordChecklist.jsx";
import { evaluatePassword } from "../utils/passwordStrength.js";

export default function MePage({ session, onSessionChange, onSignOut, onReplayWelcome }) {
  const [tasterName, setTasterInput] = useState(getTasterName());
  const [apiUrl, setApiUrlInput] = useState(getApiBaseUrl());
  const [defaultConsent, setDefaultConsentState] = useState(getDefaultDatasetConsent());
  const [savedMsg, setSavedMsg] = useState("");

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [pwBusy, setPwBusy] = useState(false);
  const [pwError, setPwError] = useState("");
  const [pwMsg, setPwMsg] = useState("");

  const newPwStatus = evaluatePassword(newPassword);

  function handleSavePrefs(event) {
    event.preventDefault();
    setTasterName(tasterName);
    setApiBaseUrl(apiUrl);
    setDefaultDatasetConsent(defaultConsent);
    setSavedMsg("Preferences saved.");
  }

  async function handleChangePassword(event) {
    event.preventDefault();
    if (!newPwStatus.isValid) {
      setPwError("New password must meet all strong password requirements.");
      return;
    }
    setPwBusy(true);
    setPwError("");
    setPwMsg("");
    try {
      await changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setPwMsg("Password updated.");
    } catch (err) {
      setPwError(err.message);
    } finally {
      setPwBusy(false);
    }
  }

  async function handleSignOut() {
    if (onSignOut) {
      await onSignOut();
      return;
    }
    try {
      const next = await logout();
      onSessionChange(next);
    } catch {
      onSessionChange({ authenticated: false, username: null });
    }
  }

  return (
    <div className="page-scroll">
      <header className="screen-header">
        <div>
          <h1 className="font-display" style={{ margin: 0, fontSize: 32 }}>
            Me
          </h1>
          <div className="font-hand" style={{ fontSize: 24, color: "var(--cobalt)" }}>
            barista profile & security
          </div>
        </div>
        <button
          type="button"
          className="bt-btn sm"
          style={{ background: "#ffe2df" }}
          onClick={handleSignOut}
        >
          <LogOutIcon size={16} />
          <span>Sign out</span>
        </button>
      </header>

      <div
        className="bt-card"
        style={{
          marginBottom: 16,
          padding: "12px 16px",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          flexWrap: "wrap",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <span className="bt-pill mint">@{session?.username || "barista"}</span>
          {session?.email && (
            <span className="font-mono" style={{ fontSize: 13, color: "var(--ink-soft)" }}>
              {session.email}
            </span>
          )}
        </div>
        <button type="button" className="bt-btn sm" onClick={onReplayWelcome}>
          Replay welcome
        </button>
      </div>

      {savedMsg && <div className="bt-success">{savedMsg}</div>}

      <div className="me-desktop-grid">
        <form className="bt-card" onSubmit={handleSavePrefs} style={{ marginBottom: 16 }}>
          <div className="kicker" style={{ marginBottom: 12 }}>Taster & defaults</div>

          <div style={{ marginBottom: 14 }}>
            <label className="bt-label" htmlFor="taster-name">Taster name</label>
            <input
              id="taster-name"
              className="bt-input"
              value={tasterName}
              onChange={(e) => setTasterInput(e.target.value)}
              placeholder="Your name"
            />
          </div>

          <div style={{ marginBottom: 14 }}>
            <label className="bt-label" htmlFor="api-base-url">Backend server URL (Netlify / Tunnel)</label>
            <input
              id="api-base-url"
              className="bt-input font-mono"
              value={apiUrl}
              onChange={(e) => setApiUrlInput(e.target.value)}
              placeholder="Leave empty for same-origin proxy"
            />
          </div>

          <label
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              cursor: "pointer",
              minHeight: 44,
              marginBottom: 16,
              fontSize: 14.5,
              fontWeight: 600,
            }}
          >
            <input
              type="checkbox"
              checked={defaultConsent}
              onChange={(e) => setDefaultConsentState(e.target.checked)}
              style={{ width: 22, height: 22, accentColor: "var(--cobalt)" }}
            />
            <span>Default consent for commercial-safe BrewDataset export</span>
          </label>

          <button type="submit" className="bt-btn yellow full">
            Save preferences
          </button>
        </form>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <form className="bt-card" onSubmit={handleChangePassword}>
            <div className="kicker" style={{ marginBottom: 12 }}>Password & security</div>
            {pwError && <div className="bt-error">{pwError}</div>}
            {pwMsg && <div className="bt-success">{pwMsg}</div>}

            <div style={{ marginBottom: 12 }}>
              <label className="bt-label" htmlFor="curr-pw">Current password</label>
              <input
                id="curr-pw"
                type="password"
                autoComplete="current-password"
                className="bt-input"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                required
              />
            </div>

            <div style={{ marginBottom: 14 }}>
              <label className="bt-label" htmlFor="new-pw">New password</label>
              <input
                id="new-pw"
                type="password"
                autoComplete="new-password"
                className="bt-input"
                placeholder="At least 12 characters with mixed case, number & symbol"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                required
              />
              {newPassword && <PasswordChecklist password={newPassword} />}
            </div>

            <button
              type="submit"
              className="bt-btn sm yellow"
              style={{ width: "100%" }}
              disabled={pwBusy || !newPwStatus.isValid}
            >
              {pwBusy ? "Updating…" : "Update password"}
            </button>
          </form>

          <div className="bt-card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="kicker">App & session</div>
            <button type="button" className="bt-btn sm" onClick={onReplayWelcome}>
              Replay welcome screen
            </button>
            <button
              type="button"
              className="bt-btn sm"
              style={{ background: "#ffe2df" }}
              onClick={handleSignOut}
            >
              Sign out
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
