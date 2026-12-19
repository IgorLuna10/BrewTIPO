import { ArrowRightIcon, HeroPourArt } from "../components/Icons.jsx";

export default function WelcomePage({ onContinue }) {
  return (
    <div className="cobalt-screen">
      <div className="cobalt-screen-inner">
        <div>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: 28,
          }}
        >
          <span className="font-display" style={{ fontSize: 22, color: "#FFFFFF" }}>
            BrewTIPO
          </span>
          <button
            type="button"
            onClick={onContinue}
            style={{
              background: "transparent",
              border: 0,
              color: "#FFFFFF",
              fontWeight: 700,
              fontSize: 16,
              textDecoration: "underline",
              minHeight: 44,
              padding: "0 6px",
              cursor: "pointer",
            }}
          >
            Skip
          </button>
        </div>

        <h1
          style={{
            margin: 0,
            fontSize: 40,
            lineHeight: 1.06,
            fontWeight: 700,
            letterSpacing: "-0.03em",
            color: "#FFFFFF",
          }}
        >
          Welcome to your pour-over{" "}
          <span
            className="font-hand"
            style={{ display: "block", fontSize: 66, lineHeight: 0.95, marginTop: 4 }}
          >
            lab!
          </span>
        </h1>

        <p
          style={{
            marginTop: 18,
            marginBottom: 0,
            fontSize: 17,
            lineHeight: 1.45,
            color: "rgba(255,255,255,0.92)",
            maxWidth: 300,
          }}
        >
          Film a brew, get a breakdown of every pour.
        </p>
      </div>

      <div style={{ display: "flex", justifyContent: "center", padding: "18px 0" }}>
        <HeroPourArt width={210} color="#FFFFFF" />
      </div>

      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-end",
          gap: 16,
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 18, fontWeight: 700 }}>
          <span>Film it</span>
          <span style={{ opacity: 0.85, fontWeight: 500 }}>Analyze it</span>
          <span>Taste it</span>
        </div>

        <button
          type="button"
          onClick={onContinue}
          aria-label="Enter BrewTIPO"
          style={{
            width: 64,
            height: 64,
            borderRadius: "50%",
            background: "#FFFBF1",
            border: "3px solid #16140F",
            boxShadow: "4px 4px 0 #16140F",
            color: "#16140F",
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            cursor: "pointer",
          }}
        >
          <ArrowRightIcon size={26} />
        </button>
      </div>
      </div>
    </div>
  );
}
