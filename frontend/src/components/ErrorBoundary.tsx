import { Component, type ReactNode } from "react";

type Props = { children: ReactNode };
type State = { error: Error | null };

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch() {}

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    return (
      <div className="page" style={{ textAlign: "center", paddingTop: "4rem" }}>
        <div
          className="card"
          style={{ maxWidth: 480, margin: "0 auto", padding: "2rem" }}
        >
          <h2 style={{ marginBottom: "0.5rem" }}>Something went wrong</h2>
          <p className="muted" style={{ marginBottom: "1.5rem" }}>
            An unexpected error occurred while rendering this page.
          </p>
          <button
            type="button"
            className="button"
            onClick={() => window.location.reload()}
          >
            Reload page
          </button>
          <details
            style={{
              marginTop: "1.5rem",
              textAlign: "left",
              fontSize: "0.8rem",
              color: "var(--ink-muted)",
            }}
          >
            <summary style={{ cursor: "pointer" }}>Error details</summary>
            <pre
              style={{
                marginTop: "0.5rem",
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
              }}
            >
              {error.message}
            </pre>
          </details>
        </div>
      </div>
    );
  }
}
