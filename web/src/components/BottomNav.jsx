import { Link, useLocation } from "react-router-dom";
import { ClockIcon, CoffeeNavIcon, SlidersIcon, UserIcon } from "./Icons.jsx";

const TABS = [
  { to: "/", label: "Brew", match: (p) => p === "/" || p.startsWith("/new") || p.startsWith("/brews"), Icon: CoffeeNavIcon },
  { to: "/history", label: "History", match: (p) => p.startsWith("/history"), Icon: ClockIcon },
  { to: "/gear", label: "Gear", match: (p) => p.startsWith("/gear"), Icon: SlidersIcon },
  { to: "/me", label: "Me", match: (p) => p.startsWith("/me"), Icon: UserIcon },
];

export default function BottomNav() {
  const { pathname } = useLocation();

  return (
    <nav className="bottom-nav" aria-label="Main navigation">
      {TABS.map(({ to, label, match, Icon }) => {
        const active = match(pathname);
        return (
          <Link
            key={to}
            to={to}
            className={`bottom-nav-item ${active ? "active" : ""}`}
            aria-current={active ? "page" : undefined}
          >
            <Icon size={21} />
            <span>{label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
