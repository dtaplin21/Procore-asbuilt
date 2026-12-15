import { Component, type ErrorInfo, type ReactNode } from "react";

import { ErrorState } from "@/components/error-state";

type Props = { children: ReactNode };
type State = { error: Error | null };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("render_crash", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <ErrorState
          title="This screen failed to load"
          error={this.state.error}
          fallback="Reload the page and try again."
        />
      );
    }
    return this.props.children;
  }
}
