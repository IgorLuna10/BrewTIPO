import { NavLink } from "react-router-dom";
import {
  ClockIcon,
  CoffeeNavIcon,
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

export default function SidebarNav() {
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

      <div className="bt-card cobalt sidebar-promo">
        <p className="font-hand" style={{ margin: 0, fontSize: 21, lineHeight: 1.18, color: "#FFFFFF" }}>
          film on your phone, then review the pour here on the big screen.
        </p>
      </div>
    </aside>
  );
}
