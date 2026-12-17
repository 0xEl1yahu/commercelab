"use client";

// Keeps the dashboard current. The server sends an `activity` event on each change
// (GET /api/admin/events, relayed from FastAPI); the page then refetches the whole
// snapshot from /api/admin/dashboard, at most once a second, and once more after a
// reconnect, since events may have been missed while the stream was down.
//
// startLiveDashboard holds the logic, free of React so it can be tested on its own;
// useLiveDashboard wires it to component state.

import { useEffect, useRef, useState } from "react";

import type { Dashboard } from "@/lib/types";

export type LiveStatus = "live" | "reconnecting";

const EVENTS_URL = "/api/admin/events";
const DASHBOARD_URL = "/api/admin/dashboard";
const SIGN_IN = "/sign-in?next=%2Fadmin";

/** The shortest gap between two refetches. */
const MIN_GAP_MS = 1_000;
/** When the browser gives up on the stream (a non-200 answer), how long before trying again. */
const RETRY_FIRST_MS = 2_000;
const RETRY_MAX_MS = 30_000;

/** EventSource's readyState once the browser will not retry by itself. */
const CLOSED = 2;

type Options = {
  /** The dashboard query being shown now, e.g. "category=monitors&range=7d". */
  query: () => string;
  onData: (data: Dashboard) => void;
  onStatus: (status: LiveStatus) => void;
};

export function startLiveDashboard({ query, onData, onStatus }: Options): { stop: () => void } {
  let stopped = false;
  let source: EventSource | null = null;
  let lastStart = Number.NEGATIVE_INFINITY;
  let trailing: ReturnType<typeof setTimeout> | null = null;
  let retry: ReturnType<typeof setTimeout> | null = null;
  let retryDelay = RETRY_FIRST_MS;
  let disconnected = false;
  let sent = 0;
  let applied = 0;

  async function refetch() {
    lastStart = Date.now();
    const asked = query();
    const mine = ++sent;
    let response: Response;
    try {
      response = await fetch(`${DASHBOARD_URL}?${asked}`, {
        cache: "no-store",
        headers: { accept: "application/json" },
      });
    } catch {
      return; // Keep the figures we have; the next event or reconnect tries again.
    }
    if (stopped) return;
    if (response.status === 401) {
      // The session has ended (or the stream's 401 is confirmed): sign in again.
      stop();
      // A full load on purpose: nothing from the ended session stays on screen.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign(SIGN_IN);
      return;
    }
    if (!response.ok) return;
    let data: Dashboard;
    try {
      data = (await response.json()) as Dashboard;
    } catch {
      return;
    }
    // Drop an answer for a filter the page has left, or one overtaken by a newer answer.
    if (stopped || asked !== query() || mine < applied) return;
    applied = mine;
    onData(data);
  }

  /** Refetch now, or once when a second has passed since the last refetch began. */
  function requestRefetch() {
    if (stopped) return;
    const wait = lastStart + MIN_GAP_MS - Date.now();
    if (wait <= 0) {
      void refetch();
    } else {
      trailing ??= setTimeout(() => {
        trailing = null;
        void refetch();
      }, wait);
    }
  }

  function connect() {
    retry = null;
    const stream = new EventSource(EVENTS_URL);
    source = stream;
    stream.addEventListener("activity", requestRefetch);
    stream.onopen = () => {
      retryDelay = RETRY_FIRST_MS;
      onStatus("live");
      if (disconnected) {
        disconnected = false;
        requestRefetch();
      }
    };
    stream.onerror = () => {
      if (stopped) return;
      disconnected = true;
      onStatus("reconnecting");
      // A refused stream looks like any other error; the refetch tells a 401 apart.
      requestRefetch();
      if (stream.readyState === CLOSED) {
        // The browser won't retry after a non-200 answer (401, 502), so we do.
        stream.close();
        retry = setTimeout(connect, retryDelay);
        retryDelay = Math.min(retryDelay * 2, RETRY_MAX_MS);
      }
    };
  }

  function stop() {
    stopped = true;
    source?.close();
    if (trailing) clearTimeout(trailing);
    if (retry) clearTimeout(retry);
  }

  connect();
  return { stop };
}

type Snapshot = { initial: Dashboard; data: Dashboard; updatedAt: Date };

/**
 * The dashboard snapshot to show, kept current by the activity stream. A new
 * `initial` (the server's render after a filter change) replaces whatever was shown.
 * `updatedAt` is when the shown snapshot arrived in this browser.
 */
export function useLiveDashboard(
  initial: Dashboard,
  query: string,
): { data: Dashboard; status: LiveStatus; updatedAt: Date } {
  const [snapshot, setSnapshot] = useState<Snapshot>(() => ({
    initial,
    data: initial,
    updatedAt: new Date(),
  }));
  const [status, setStatus] = useState<LiveStatus>("live");

  // The server rendered a new snapshot (a filter changed): show it at once.
  if (snapshot.initial !== initial) {
    setSnapshot({ initial, data: initial, updatedAt: new Date() });
  }

  const queryRef = useRef(query);
  useEffect(() => {
    queryRef.current = query;
  }, [query]);

  useEffect(() => {
    const live = startLiveDashboard({
      query: () => queryRef.current,
      onData: (data) => setSnapshot((current) => ({ ...current, data, updatedAt: new Date() })),
      onStatus: setStatus,
    });
    return live.stop;
  }, []);

  return { data: snapshot.data, status, updatedAt: snapshot.updatedAt };
}
