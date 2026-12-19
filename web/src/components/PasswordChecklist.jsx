import { evaluatePassword } from "../utils/passwordStrength.js";

export default function PasswordChecklist({ password }) {
  const { rules, maxLength } = evaluatePassword(password);

  return (
    <div
      style={{
        marginTop: 8,
        padding: "10px 12px",
        background: "var(--paper)",
        border: "var(--border-thin)",
        borderRadius: 12,
        fontSize: 12.5,
      }}
    >
      <div className="kicker" style={{ marginBottom: 6 }}>
        Strong password requirements
      </div>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 4 }}>
        {rules.map((rule) => (
          <li
            key={rule.id}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              color: rule.met ? "#11663a" : "var(--ink-soft)",
              fontWeight: rule.met ? 700 : 500,
            }}
          >
            <span
              aria-hidden="true"
              style={{
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                width: 16,
                height: 16,
                borderRadius: 999,
                border: "1.5px solid currentColor",
                background: rule.met ? "var(--mint)" : "transparent",
                color: rule.met ? "var(--ink)" : "var(--ink-soft)",
                fontSize: 11,
                fontWeight: 800,
                flexShrink: 0,
              }}
            >
              {rule.met ? "✓" : "·"}
            </span>
            <span>{rule.label}</span>
          </li>
        ))}
        {!maxLength && (
          <li style={{ color: "var(--red)", fontWeight: 700 }}>
            Password must be 128 characters or fewer.
          </li>
        )}
      </ul>
    </div>
  );
}
