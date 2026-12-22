import { Component, type ReactNode } from "react";

import { Notice } from "./Notice";

/** Keeps the header and its links when a page fails to draw. Give it the address as `key`: moving on clears it.
 *  It offers a reload, because a part of the app that could not be fetched is not fetched again without one. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  override state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  override render() {
    const { error } = this.state;
    if (error === null) return this.props.children;
    return (
      <Notice>
        This page could not be shown: {error.message}{" "}
        <button type="button" className="font-medium underline" onClick={() => window.location.reload()}>
          Reload
        </button>
      </Notice>
    );
  }
}
