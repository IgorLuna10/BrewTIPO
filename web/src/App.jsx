import { useEffect, useState } from "react";
import { Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { fetchSession, logout } from "./api/client.js";
import BottomNav from "./components/BottomNav.jsx";
import SidebarNav from "./components/SidebarNav.jsx";
import { CompactPourIcon } from "./components/Icons.jsx";
import BrewPage from "./pages/BrewPage.jsx";
import CapturePage from "./pages/CapturePage.jsx";
import GearPage from "./pages/GearPage.jsx";
import HistoryPage from "./pages/HistoryPage.jsx";
import HomePage from "./pages/HomePage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import MePage from "./pages/MePage.jsx";
import NewBrewPage from "./pages/NewBrewPage.jsx";
import ProgressPage from "./pages/ProgressPage.jsx";
import PromptPage from "./pages/PromptPage.jsx";
import TastePage from "./pages/TastePage.jsx";
import VerifyEmailPage from "./pages/VerifyEmailPage.jsx";
import WelcomePage from "./pages/WelcomePage.jsx";

const PRIMARY_TAB_ROUTES = new Set(["/", "/history", "/gear", "/me"]);

function hasSeenWelcome() {
  try {
    return window.localStorage.getItem("brewtipo.welcomeDone") === "true";
  } catch {
    return false;
  }
}

export default function App() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [welcomeDone, setWelcomeDone] = useState(hasSeenWelcome);
  const [session, setSession] = useState({ authenticated: false, username: null });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    fetchSession()
      .then((res) => {
        if (active) setSession(res);
      })
      .catch(() => {
        if (active) setSession({ authenticated: false, username: null });
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    function handleUnauthorized() {
      setSession({ authenticated: false, username: null });
    }
    window.addEventListener("brewtipo:unauthorized", handleUnauthorized);
    return () => {
      window.removeEventListener("brewtipo:unauthorized", handleUnauthorized);
    };
  }, []);

  function completeWelcome() {
    try {
      window.localStorage.setItem("brewtipo.welcomeDone", "true");
    } catch {
      // Ignore storage error
    }
    setWelcomeDone(true);
  }

  function replayWelcome() {
    try {
      window.localStorage.removeItem("brewtipo.welcomeDone");
    } catch {
      // Ignore storage error
    }
    setWelcomeDone(false);
  }

  async function handleSignOut() {
    try {
      const next = await logout();
      setSession(next);
    } catch {
      setSession({ authenticated: false, username: null });
    }
    navigate("/", { replace: true });
  }

  if (pathname === "/verify-email") {
    return (
      <div className="app-shell">
        <VerifyEmailPage
          onAuthenticated={(nextSession) => {
            completeWelcome();
            setSession(nextSession);
          }}
        />
      </div>
    );
  }

  if (!welcomeDone) {
    return (
      <div className="app-shell">
        <WelcomePage onContinue={completeWelcome} />
      </div>
    );
  }

  if (loading) {
    return (
      <div className="app-shell">
        <div
          className="cobalt-screen"
          style={{ justifyContent: "center", alignItems: "center", gap: 14 }}
        >
          <CompactPourIcon size={72} color="#FFFFFF" />
          <div className="font-display" style={{ fontSize: 22 }}>
            BrewTIPO
          </div>
          <div className="font-hand" style={{ fontSize: 24 }}>
            warming up the kettle…
          </div>
        </div>
      </div>
    );
  }

  if (!session.authenticated) {
    return (
      <div className="app-shell">
        <LoginPage
          onAuthenticated={setSession}
          onReplayWelcome={replayWelcome}
        />
      </div>
    );
  }

  const showBottomNav = PRIMARY_TAB_ROUTES.has(pathname);
  const isFullBleedRoute =
    pathname.endsWith("/capture") || pathname.endsWith("/progress");

  return (
    <div className={`app-shell ${isFullBleedRoute ? "" : "has-sidebar"}`}>
      {!isFullBleedRoute && <SidebarNav session={session} onSignOut={handleSignOut} />}
      <div className="app-main">
        <Routes>
          <Route path="/" element={<HomePage onSignOut={handleSignOut} />} />
          <Route path="/new" element={<NewBrewPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/gear" element={<GearPage />} />
          <Route
            path="/me"
            element={
              <MePage
                session={session}
                onSessionChange={setSession}
                onSignOut={handleSignOut}
                onReplayWelcome={replayWelcome}
              />
            }
          />
          <Route path="/brews/:id" element={<BrewPage />} />
          <Route path="/brews/:id/capture" element={<CapturePage />} />
          <Route path="/brews/:id/progress" element={<ProgressPage />} />
          <Route path="/brews/:id/taste" element={<TastePage />} />
          <Route path="/brews/:id/prompt" element={<PromptPage />} />
        </Routes>
      </div>
      {showBottomNav && <BottomNav />}
    </div>
  );
}
