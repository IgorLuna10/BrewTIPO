import { useState } from "react";
import { NavLink } from "react-router-dom";
import {
  ClockIcon,
  CoffeeNavIcon,
  LogOutIcon,
  PlusCircleIcon,
  SlidersIcon,
  UserIcon,
} from "./Icons.jsx";

const SIDEBAR_ITEMS = [
  { to: "/", label: "Dashboard", icon: CoffeeNavIcon, end: true },
  { to: "/new", label: "New brew", icon: PlusCircleIcon, end: false },
  { to: "/history", label: "History", icon: ClockIcon, end: false },
  { to: "/gear", label: "My gear", icon: SlidersIcon, end: false },
  { to: "/me", label: "Account", icon: UserIcon, end: false },
];

export default function SidebarNav({ session, onSignOut }) {
  const [signingOut, setSigningOut] = useState(false);

  async function handleSignOutClick() {
    if (!onSignOut || signingOut) return;
    setSigningOut(true);
    try {
      await onSignOut();
    } finally {
      setSigningOut(false);
    }
  }

  return (
    <aside className="desktop-sidebar" aria-label="Primary desktop navigation">
      <div>
        <div className="sidebar-brand">
          <div className="font-display" style={{ fontSize: 25, lineHeight: 1.05 }}>
            BrewTIPO
          </div>
          <div className="font-hand" style={{ fontSize: 22, color: "var(--cobalt)", marginTop: 2 }}>
            pour-over lab
          </div>
        </div>

        <nav className="sidebar-nav-list">
          {SIDEBAR_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `sidebar-nav-item ${isActive ? "active" : ""}`
              }
            >
              <Icon size={20} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 24 }}>
        <div className="bt-card cobalt sidebar-promo" style={{ marginTop: 0 }}>
          <p className="font-hand" style={{ margin: 0, fontSize: 21, lineHeight: 1.18, color: "#FFFFFF" }}>
            film on your phone, then review the pour here on the big screen.
          </p>
        </div>

        {onSignOut && (
          <div
            className="bt-card"
            style={{
              padding: "12px 12px",
              display: "flex",
              flexDirection: "column",
              gap: 10,
            }}
          >
            <div style={{ minWidth: 0 }}>
              <div
                style={{
                  fontWeight: 700,
                  fontSize: 14,
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                }}
              >
                @{session?.username || "barista"}
              </div>
              {session?.email && (
                <div
                  className="font-mono"
                  style={{
                    fontSize: 11.5,
                    color: "var(--ink-soft)",
                    whiteSpace: "nowrap",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                  }}
                >
                  {session.email}
                </div>
              )}
            </div>
            <button
              type="button"
              className="bt-btn sm"
              disabled={signingOut}
              onClick={handleSignOutClick}
              style={{ width: "100%", background: "#ffe2df" }}
            >
              <LogOutIcon size={16} />
              <span>{signingOut ? "Signing out…" : "Sign out"}</span>
            </button>
          </div>
        )}
      </div>
    </aside>
  );
}
