import { Component, ReactNode } from "react";

/** If any part of the dashboard throws while drawing, show a short notice and
 *  re-render a moment later instead of leaving a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: string | null; key: number }> {
  state = { error: null as string | null, key: 0 };
  private timer: number | undefined;

  static getDerivedStateFromError(e: unknown) {
    return { error: String((e as Error)?.message ?? e) };
  }

  componentDidCatch(e: unknown) {
    console.error("BatsEye display error (recovering):", e);
    clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this.setState((s) => ({ error: null, key: s.key + 1 })), 600);
  }

  componentWillUnmount() {
    clearTimeout(this.timer);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex h-full items-center justify-center text-[13px] text-muted">Display hiccup, recovering...</div>
      );
    }
    return <div key={this.state.key} className="h-full">{this.props.children}</div>;
  }
}
