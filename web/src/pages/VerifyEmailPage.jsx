import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { resendVerification, verifyEmail } from "../api/client.js";
import { ArrowRightIcon, CompactPourIcon } from "../components/Icons.jsx";
import { setTasterName } from "../utils/brewHelpers.js";

export default function VerifyEmailPage({ onAuthenticated }) {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const token = (searchParams.get("token") || "").trim();

  const [status, setStatus] = useState(token ? "verifying" : "error");
  const [message, setMessage] = useState(
    token ? "Verifying your email address…" : "Missing verification token. Open the link from your email.",
  );
  const [verifiedSession, setVerifiedSession] = useState(null);

  const [resendEmail, setResendEmail] = useState("");
  const [resendBusy, setResendBusy] = useState(false);
  const [resendMsg, setResendMsg] = useState("");
  const [resendErr, setResendErr] = useState("");

  const attemptedRef = useRef(false);

  useEffect(() => {
    if (!token || attemptedRef.current) return;
    attemptedRef.current = true;

    verifyEmail(token)
      .then((session) => {
        if (session?.username) {
          setTasterName(session.username);
        }
        setVerifiedSession(session);
        setStatus("verified");
        setMessage(session?.detail || "Your email has been verified. Welcome to BrewTIPO!");
      })
      .catch((err) => {
        setStatus("error");
        setMessage(err.message || "Could not verify your email address.");
      });
  }, [token]);

  function handleContinue() {
    if (verifiedSession) {
      onAuthenticated(verifiedSession);
    }
    navigate("/", { replace: true });
  }

  async function handleResend(event) {
    event.preventDefault();
    setResendBusy(true);
    setResendMsg("");
    setResendErr("");
    try {
      const res = await resendVerification(resendEmail.trim().toLowerCase());
      setResendMsg(res.detail);
    } catch (err) {
      setResendErr(err.message);
    } finally {
      setResendBusy(false);
    }
  }

  return (
    <div className="page-scroll no-nav">
      <div className="auth-center-wrap">
        <header className="screen-header" style={{ marginBottom: 18 }}>
          <div>
            <div className="font-hand" style={{ fontSize: 24, color: "var(--cobalt)", lineHeight: 1 }}>
              email verification
            </div>
            <h1 className="font-display" style={{ margin: "2px 0 0", fontSize: 30 }}>
              BrewTIPO
            </h1>
          </div>
          <CompactPourIcon size={46} color="var(--cobalt)" />
        </header>

        <section className="bt-card" style={{ marginBottom: 16 }}>
          {status === "verifying" && (
            <>
              <div className="kicker" style={{ marginBottom: 8 }}>
                Checking your link
              </div>
              <p style={{ margin: 0, fontSize: 15 }}>{message}</p>
            </>
          )}

          {status === "verified" && (
            <>
              <div className="bt-success" style={{ marginBottom: 16 }}>
                {message}
              </div>
              <button type="button" className="bt-btn yellow full" onClick={handleContinue}>
                <span>Continue to BrewTIPO</span>
                <ArrowRightIcon size={19} />
              </button>
            </>
          )}

          {status === "error" && (
            <>
              <div className="bt-error" style={{ marginBottom: 16 }}>
                {message}
              </div>
              <form onSubmit={handleResend}>
                <div className="kicker" style={{ marginBottom: 10 }}>
                  Need a fresh link?
                </div>
                {resendMsg && <div className="bt-success">{resendMsg}</div>}
                {resendErr && <div className="bt-error">{resendErr}</div>}
                <div style={{ marginBottom: 12 }}>
                  <label className="bt-label" htmlFor="resend-email">
                    Your email address
                  </label>
                  <input
                    id="resend-email"
                    type="email"
                    className="bt-input"
                    autoComplete="email"
                    placeholder="you@example.com"
                    value={resendEmail}
                    onChange={(e) => setResendEmail(e.target.value)}
                    required
                  />
                </div>
                <div style={{ display: "grid", gap: 10 }}>
                  <button type="submit" className="bt-btn yellow full" disabled={resendBusy}>
                    {resendBusy ? "Sending…" : "Resend verification email"}
                  </button>
                  <button
                    type="button"
                    className="bt-btn full"
                    onClick={() => navigate("/", { replace: true })}
                  >
                    Back to sign in
                  </button>
                </div>
              </form>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
