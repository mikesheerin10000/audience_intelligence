import { Component, type ReactNode } from "react";

type ChartBoundaryProps = {
  children: ReactNode;
  fallback?: ReactNode;
};

type ChartBoundaryState = {
  hasError: boolean;
};

export default class ChartBoundary extends Component<ChartBoundaryProps, ChartBoundaryState> {
  state: ChartBoundaryState = {
    hasError: false,
  };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch() {
    // Intentionally empty: prevents chart render errors from blanking the page.
  }

  render() {
    if (this.state.hasError) {
      return (
        this.props.fallback ?? (
          <div className="chart-fallback">
            <strong>Chart unavailable</strong>
            <p className="muted">This data contains invalid values.</p>
          </div>
        )
      );
    }
    return this.props.children;
  }
}
