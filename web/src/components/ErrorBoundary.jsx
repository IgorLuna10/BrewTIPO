import { Component } from "react";

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      message: error?.message || "Unexpected application error.",
    };
  }

  componentDidCatch(error) {
    if (typeof console !== "undefined") {
      console.error("BrewTIPO UI boundary caught error:", error);
    }
  }

  handleReload = () => {
    this.setState({ hasError: false, message: "" });
    window.location.assign("/");
  };

  render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            minHeight: "100dvh",
            background: "var(--paper)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 24,
          }}
        >
          <div className="bt-card" style={{ maxWidth: 440, width: "100%", textAlign: "center", padding: 26 }}>
            <div className="font-hand" style={{ fontSize: 28, color: "var(--cobalt)", marginBottom: 4 }}>
              oops — spill on the bench
            </div>
            <h1 className="font-display" style={{ margin: "0 0 10px", fontSize: 24 }}>
              Something went wrong
            </h1>
            <p style={{ margin: "0 0 18px", fontSize: 14.5, color: "var(--ink-soft)" }}>
              {this.state.message}
            </p>
            <button type="button" className="bt-btn yellow full" onClick={this.handleReload}>
              Reload BrewTIPO
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
