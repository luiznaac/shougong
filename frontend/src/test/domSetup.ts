import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(cleanup);

// The app reads breakpoints through `useSyncExternalStore`; tests default to the
// mobile presentation, and a test can override `window.matchMedia` when it needs
// the desktop branch. jsdom 31.1+ ships its own `matchMedia` (with a 1024x768
// viewport that matches the desktop breakpoint), so always install the default.
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  }),
});
