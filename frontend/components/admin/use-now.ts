"use client";

import { useSyncExternalStore } from "react";

// One shared one-second clock for the relative times on the dashboard ("12s ago",
// "2 min ago"). It is null while the server renders and during hydration, so the
// server's clock and the browser's never produce different text for the same node.

const listeners = new Set<() => void>();
let now = 0;
let timer: ReturnType<typeof setInterval> | undefined;

function tick() {
  now = Date.now();
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (timer === undefined) {
    now = Date.now();
    timer = setInterval(tick, 1_000);
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && timer !== undefined) {
      clearInterval(timer);
      timer = undefined;
    }
  };
}

// Stable between ticks, as useSyncExternalStore requires.
function getSnapshot() {
  if (now === 0) now = Date.now();
  return now;
}
const getServerSnapshot = () => null;

/** The current time, updated every second; null on the server and while hydrating. */
export function useNow(): Date | null {
  const value = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  return value === null ? null : new Date(value);
}
