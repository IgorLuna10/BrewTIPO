import { useState } from "react";
import {
  getApiBaseUrl,
  login,
  register,
  resendVerification,
  setApiBaseUrl,
} from "../api/client.js";
import { ArrowRightIcon, CompactPourIcon } from "../components/Icons.jsx";
import PasswordChecklist from "../components/PasswordChecklist.jsx";
import { setTasterName } from "../utils/brewHelpers.js";
import { evaluatePassword } from "../utils/passwordStrength.js";

export default function LoginPage({ onAuthenticated, onReplayWelcome }) {
  const [mode, setMode] = useState("signin");
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [pendingVerificationEmail, setPendingVerificationEmail] = useState("");
  const [canResendFromError, setCanResendFromError] = useState(false);
  const [resendBusy, setResendBusy] = useState(false);
  const [infoMessage, setInfoMessage] = useState("");

  const [showAdvanced, setShowAdvanced] = useState(false);
  const [serverUrl, setServerUrl] = useState(getApiBaseUrl());
  const [tokenInput, setTokenInput] = useState("");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const pwStatus = evaluatePassword(password);
  const passwordsMatch = password === confirmPassword;

  async function handleAccountSubmit(event) {
    event.preventDefault();
    setError("");
    setInfoMessage("");
    setCanResendFromError(false);

    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail) {
      setError("Please enter your email address.");
      return;
    }

    if (mode === "signup") {
      if (!pwStatus.isValid) {
        setError("Please choose a stronger password that meets every requirement below.");
        return;
      }
      if (!passwordsMatch) {
        setError("Passwords do not match.");
        return;
      }
    }

    setBusy(true);
    if (showAdvanced) {
      setApiBaseUrl(serverUrl);
    }

    try {
      if (mode === "signup") {
        const res = await register({
          email: normalizedEmail,
          password,
          username: username.trim() || undefined,
        });
        if (res?.verification_required || !res?.authenticated) {
          setPendingVerificationEmail(res?.email || normalizedEmail);
          setInfoMessage(
            res?.detail ||
              "We sent a verification link to your email. Click it to activate your account.",
          );
          setPassword("");
          setConfirmPassword("");
          return;
        }
        if (res?.username) {
          setTasterName(res.username);
        }
        onAuthenticated(res);
      } else {
        const session = await login({
          email: normalizedEmail,
          password,
        });
        if (session?.username) {
          setTasterName(session.username);
        }
        onAuthenticated(session);
      }
    } catch (err) {
      setError(err.message);
      if (err.status === 403 && mode === "signin") {
        setCanResendFromError(true);
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleResend(targetEmail) {
    const cleaned = (targetEmail || email).trim().toLowerCase();
    if (!cleaned) {
      setError("Enter your email address first so we can resend the link.");
      return;
    }
    setResendBusy(true);
    setError("");
    setInfoMessage("");
    try {
      const res = await resendVerification(cleaned);
      setInfoMessage(res.detail);
      setCanResendFromError(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setResendBusy(false);
    }
  }

  async function handleQuickLocalLogin() {
    setBusy(true);
    setError("");
    setInfoMessage("");
    try {
      const session = await login({ token: "brewtipo-local-dev-token" });
      onAuthenticated(session);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function handleSaveServerUrl() {
    setApiBaseUrl(serverUrl);
    setError("");
    setInfoMessage(
      serverUrl.trim()
        ? `Backend server saved: ${serverUrl.trim().replace(/\/+$/, "")}`
        : "Using default server address.",
    );
  }

  async function handleTokenConnect(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setInfoMessage("");
    setApiBaseUrl(serverUrl);
    try {
      const session = await login({ token: tokenInput.trim() });
      onAuthenticated(session);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-scroll no-nav">
      <div className="auth-center-wrap">
        {/* Friendly Top Bar */}
        <header className="screen-header" style={{ marginBottom: 18 }}>
          <div>
            <div className="font-hand" style={{ fontSize: 24, color: "var(--cobalt)", lineHeight: 1 }}>
              {pendingVerificationEmail
                ? "check your inbox"
                : mode === "signup"
                  ? "join the bench"
                  : "welcome back"}
            </div>
            <h1 className="font-display" style={{ margin: "2px 0 0", fontSize: 30 }}>
              BrewTIPO
            </h1>
          </div>
          <button type="button" className="bt-btn sm" onClick={onReplayWelcome}>
            Intro
          </button>
        </header>

        {/* Warm Cobalt Hero Card */}
        <section
          className="bt-card cobalt"
          style={{
            padding: "18px 18px",
            marginBottom: 18,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
          }}
        >
          <div style={{ flex: 1 }}>
            <h2 className="font-display" style={{ margin: "0 0 6px", fontSize: 23, color: "#FFFFFF" }}>
              {pendingVerificationEmail
                ? "Verify your email."
                : mode === "signup"
                  ? "Start your brew journal."
                  : "Ready to pour?"}
            </h2>
            <p style={{ margin: 0, fontSize: 14.5, color: "rgba(255,255,255,0.9)" }}>
              {pendingVerificationEmail
                ? "One quick click in your inbox activates your account."
                : mode === "signup"
                  ? "One account per email with verified sign-in and strong password protection."
                  : "Sign in with your verified email to film a brew and check your tasting history."}
            </p>
          </div>
          <div style={{ flexShrink: 0 }}>
            <CompactPourIcon size={64} color="#FFFFFF" />
          </div>
        </section>

        {/* Mode Switcher Pills */}
        {!pendingVerificationEmail && (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: 10,
              marginBottom: 16,
            }}
          >
            <button
              type="button"
              className={`bt-pill tap ${mode === "signin" ? "yellow" : ""}`}
              style={{ width: "100%", borderRadius: 14 }}
              onClick={() => {
                setMode("signin");
                setError("");
                setInfoMessage("");
                setCanResendFromError(false);
              }}
            >
              Sign in
            </button>
            <button
              type="button"
              className={`bt-pill tap ${mode === "signup" ? "yellow" : ""}`}
              style={{ width: "100%", borderRadius: 14 }}
              onClick={() => {
                setMode("signup");
                setError("");
                setInfoMessage("");
                setCanResendFromError(false);
              }}
            >
              Create account
            </button>
          </div>
        )}

        {infoMessage && <div className="bt-success">{infoMessage}</div>}

        {error && (
          <div className="bt-error">
            <div>{error}</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
              {canResendFromError && (
                <button
                  type="button"
                  className="bt-btn sm yellow"
                  disabled={resendBusy}
                  onClick={() => handleResend(email)}
                >
                  {resendBusy ? "Sending…" : "Resend verification email"}
                </button>
              )}
              {getApiBaseUrl() && (
                <button
                  type="button"
                  className="bt-btn sm"
                  onClick={() => {
                    setApiBaseUrl("");
                    setServerUrl("");
                    setError("");
                  }}
                >
                  Reset custom server URL
                </button>
              )}
            </div>
          </div>
        )}

        {/* Verification Pending Card */}
        {pendingVerificationEmail ? (
          <div className="bt-card" style={{ marginBottom: 14 }}>
            <div className="kicker" style={{ marginBottom: 8 }}>
              Email verification required
            </div>
            <p style={{ margin: "0 0 12px", fontSize: 15 }}>
              We sent a single-use verification link to{" "}
              <strong className="font-mono">{pendingVerificationEmail}</strong>.
            </p>
            <p style={{ margin: "0 0 18px", fontSize: 14, color: "var(--ink-soft)" }}>
              Open the email and click the verification link before signing in. The link expires
              after 24 hours.
            </p>
            <div style={{ display: "grid", gap: 10 }}>
              <button
                type="button"
                className="bt-btn yellow full"
                disabled={resendBusy}
                onClick={() => handleResend(pendingVerificationEmail)}
              >
                {resendBusy ? "Sending link…" : "Resend verification email"}
              </button>
              <button
                type="button"
                className="bt-btn full"
                onClick={() => {
                  setEmail(pendingVerificationEmail);
                  setPendingVerificationEmail("");
                  setMode("signin");
                  setError("");
                  setInfoMessage("");
                }}
              >
                Back to sign in
              </button>
            </div>
          </div>
        ) : (
          /* Main Email Login / Sign-up Card */
          <form className="bt-card" onSubmit={handleAccountSubmit} style={{ marginBottom: 14 }}>
            <div style={{ marginBottom: 14 }}>
              <label className="bt-label" htmlFor="auth-email">
                Email
              </label>
              <input
                id="auth-email"
                type="email"
                className="bt-input"
                autoComplete="email"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                inputMode="email"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>

            {mode === "signup" && (
              <div style={{ marginBottom: 14 }}>
                <label className="bt-label" htmlFor="auth-username">
                  Barista name (optional)
                </label>
                <input
                  id="auth-username"
                  className="bt-input"
                  autoComplete="nickname"
                  placeholder="e.g. IgorLuna10"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                />
              </div>
            )}

            <div style={{ marginBottom: mode === "signup" ? 14 : 18 }}>
              <label className="bt-label" htmlFor="auth-password">
                Password
              </label>
              <div style={{ position: "relative" }}>
                <input
                  id="auth-password"
                  type={showPassword ? "text" : "password"}
                  className="bt-input"
                  style={{ paddingRight: 68 }}
                  autoComplete={mode === "signup" ? "new-password" : "current-password"}
                  placeholder={
                    mode === "signup" ? "Create a strong password" : "Enter your password"
                  }
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  style={{
                    position: "absolute",
                    right: 6,
                    top: "50%",
                    transform: "translateY(-50%)",
                    background: "transparent",
                    border: 0,
                    fontWeight: 700,
                    fontSize: 13.5,
                    color: "var(--cobalt)",
                    minHeight: 38,
                    padding: "0 10px",
                    cursor: "pointer",
                  }}
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
              {mode === "signup" && <PasswordChecklist password={password} />}
            </div>

            {mode === "signup" && (
              <div style={{ marginBottom: 18 }}>
                <label className="bt-label" htmlFor="auth-confirm-password">
                  Confirm password
                </label>
                <input
                  id="auth-confirm-password"
                  type={showPassword ? "text" : "password"}
                  className="bt-input"
                  autoComplete="new-password"
                  placeholder="Re-enter your password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  required
                />
                {confirmPassword && !passwordsMatch && (
                  <div style={{ marginTop: 6, fontSize: 13, fontWeight: 700, color: "var(--red)" }}>
                    Passwords do not match.
                  </div>
                )}
              </div>
            )}

            <button
              type="submit"
              className="bt-btn yellow full"
              disabled={busy || (mode === "signup" && (!pwStatus.isValid || !passwordsMatch))}
            >
              <span>
                {busy
                  ? mode === "signup"
                    ? "Sending verification email…"
                    : "Signing in…"
                  : mode === "signup"
                    ? "Create account"
                    : "Sign in"}
              </span>
              <ArrowRightIcon size={19} />
            </button>
          </form>
        )}

        {/* One-tap local shortcut in dev mode */}
        {import.meta.env?.DEV && !pendingVerificationEmail && (
          <button
            type="button"
            className="bt-btn mint full"
            disabled={busy}
            onClick={handleQuickLocalLogin}
            style={{ marginBottom: 14, fontSize: 15 }}
          >
            Continue on this Mac (quick start)
          </button>
        )}

        {/* Tucked-away Advanced / Custom Server Connection */}
        <div style={{ textAlign: "center", marginTop: 8 }}>
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            style={{
              background: "transparent",
              border: 0,
              color: "var(--ink-soft)",
              fontWeight: 600,
              fontSize: 13.5,
              textDecoration: "underline",
              minHeight: 44,
              cursor: "pointer",
            }}
          >
            {showAdvanced ? "Hide server settings" : "Connect to a custom server"}
          </button>
        </div>

        {showAdvanced && (
          <form className="bt-card" onSubmit={handleTokenConnect} style={{ marginTop: 8 }}>
            <div className="kicker" style={{ marginBottom: 10 }}>
              Custom server / token
            </div>
            <div style={{ marginBottom: 12 }}>
              <label className="bt-label" htmlFor="adv-server">
                Backend API URL
              </label>
              <input
                id="adv-server"
                className="bt-input font-mono"
                placeholder="https://api.your-brewtipo-host.com"
                value={serverUrl}
                onChange={(e) => setServerUrl(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="bt-btn sm yellow"
              style={{ width: "100%", marginBottom: 14 }}
              onClick={handleSaveServerUrl}
            >
              Save server URL
            </button>
            <div style={{ marginBottom: 14 }}>
              <label className="bt-label" htmlFor="adv-token">
                Access token (optional local dev)
              </label>
              <input
                id="adv-token"
                type="password"
                className="bt-input"
                placeholder="Paste server token"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                required
              />
            </div>
            <button type="submit" className="bt-btn sm" disabled={busy} style={{ width: "100%" }}>
              Connect with token
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
