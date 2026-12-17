import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { Dashboard } from "@/lib/types";

import { startLiveDashboard, type LiveStatus } from "./use-live-dashboard";

// A stand-in for the browser's EventSource: the test drives open, error and events.
class FakeSource {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static made: FakeSource[] = [];

  readyState = FakeSource.CONNECTING;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  private listeners = new Map<string, ((event: MessageEvent) => void)[]>();

  constructor(public url: string) {
    FakeSource.made.push(this);
  }

  addEventListener(type: string, listener: (event: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  close() {
    this.closed = true;
    this.readyState = FakeSource.CLOSED;
  }

  open() {
    this.readyState = FakeSource.OPEN;
    this.onopen?.();
  }

  /** The browser will retry by itself (the stream ended or dropped). */
  drop() {
    this.readyState = FakeSource.CONNECTING;
    this.onerror?.();
  }

  /** The browser gave up (a non-200 answer, such as 401 or 502). */
  fail() {
    this.readyState = FakeSource.CLOSED;
    this.onerror?.();
  }

  activity(version: number) {
    for (const listener of this.listeners.get("activity") ?? []) {
      listener(new MessageEvent("activity", { data: String(version) }));
    }
  }
}

const snapshot = (version: number) => ({ data_version: version }) as unknown as Dashboard;

const fetchMock = vi.fn<typeof fetch>();
const assign = vi.fn();
let statuses: LiveStatus[];
let received: Dashboard[];
let query: string;

function start() {
  return startLiveDashboard({
    query: () => query,
    onData: (data) => received.push(data),
    onStatus: (status) => statuses.push(status),
  });
}

const latest = () => FakeSource.made.at(-1)!;
const flush = () => vi.advanceTimersByTimeAsync(0);

beforeEach(() => {
  vi.useFakeTimers();
  FakeSource.made = [];
  statuses = [];
  received = [];
  query = "range=30d";
  fetchMock.mockReset();
  fetchMock.mockImplementation(async () => Response.json(snapshot(7)));
  assign.mockReset();
  vi.stubGlobal("EventSource", FakeSource);
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("window", { location: { assign } });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("startLiveDashboard", () => {
  test("listens on the events relay", () => {
    start();
    expect(latest().url).toBe("/api/admin/events");
  });

  test("an activity event refetches the dashboard for the current query", async () => {
    start();
    latest().open();
    latest().activity(7);
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/admin/dashboard?range=30d");
    expect(received).toEqual([snapshot(7)]);
  });

  test("two events within a second cause one fetch, then one trailing fetch", async () => {
    start();
    latest().open();
    latest().activity(7);
    await vi.advanceTimersByTimeAsync(400);
    latest().activity(8);
    await vi.advanceTimersByTimeAsync(400);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    // The second change happened after the first fetch began, so it is fetched once more.
    await vi.advanceTimersByTimeAsync(300);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("many events in a burst never fetch more than once a second", async () => {
    start();
    latest().open();
    for (let i = 0; i < 30; i += 1) {
      latest().activity(i);
      await vi.advanceTimersByTimeAsync(100);
    }
    await vi.advanceTimersByTimeAsync(2_000);
    expect(fetchMock.mock.calls.length).toBeLessThanOrEqual(4);
    expect(fetchMock.mock.calls.length).toBeGreaterThanOrEqual(3);
  });

  test("a stream error shows reconnecting; reopening goes live and refetches", async () => {
    start();
    latest().open();
    expect(statuses.at(-1)).toBe("live");
    latest().drop();
    expect(statuses.at(-1)).toBe("reconnecting");
    await vi.advanceTimersByTimeAsync(3_000);
    fetchMock.mockClear();
    latest().open();
    expect(statuses.at(-1)).toBe("live");
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  test("the first open is not a reconnect and fetches nothing", async () => {
    start();
    latest().open();
    await flush();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("a 401 from the refetch goes to the sign-in page", async () => {
    fetchMock.mockImplementation(async () => Response.json({ detail: "Sign in required" }, { status: 401 }));
    start();
    latest().open();
    latest().activity(8);
    await flush();
    expect(assign).toHaveBeenCalledWith("/sign-in?next=%2Fadmin");
    expect(received).toEqual([]);
  });

  test("a stream refused with 401 is confirmed by a refetch, then goes to sign-in", async () => {
    fetchMock.mockImplementation(async () => Response.json({ detail: "Sign in required" }, { status: 401 }));
    start();
    latest().fail();
    await flush();
    expect(assign).toHaveBeenCalledWith("/sign-in?next=%2Fadmin");
  });

  test("a stream the browser gave up on is reopened after a pause", async () => {
    fetchMock.mockImplementation(async () => Response.json({ detail: "upstream unavailable" }, { status: 502 }));
    start();
    const first = latest();
    first.fail();
    expect(first.closed).toBe(true);
    expect(FakeSource.made).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(FakeSource.made.length).toBeGreaterThan(1);
    expect(assign).not.toHaveBeenCalled();
    expect(statuses.at(-1)).toBe("reconnecting");
  });

  test("a failed refetch keeps the figures it has", async () => {
    fetchMock.mockImplementation(async () => {
      throw new TypeError("network");
    });
    start();
    latest().open();
    latest().activity(8);
    await flush();
    expect(received).toEqual([]);
    expect(assign).not.toHaveBeenCalled();
  });

  test("an answer for a query the page has left is dropped", async () => {
    let answer!: (response: Response) => void;
    fetchMock.mockImplementation(() => new Promise<Response>((resolve) => (answer = resolve)));
    start();
    latest().open();
    latest().activity(8);
    await flush();
    query = "category=monitors&range=7d";
    answer(Response.json(snapshot(8)));
    await flush();
    expect(received).toEqual([]);
  });

  test("an older answer arriving after a newer one is dropped", async () => {
    const answers: ((response: Response) => void)[] = [];
    fetchMock.mockImplementation(() => new Promise<Response>((resolve) => answers.push(resolve)));
    start();
    latest().open();
    latest().activity(8);
    await vi.advanceTimersByTimeAsync(1_000);
    latest().activity(9);
    await flush();
    expect(answers).toHaveLength(2);
    answers[1](Response.json(snapshot(9)));
    await flush();
    answers[0](Response.json(snapshot(8)));
    await flush();
    expect(received).toEqual([snapshot(9)]);
  });

  test("stop closes the stream and cancels pending work", async () => {
    const live = start();
    latest().open();
    latest().activity(7);
    await vi.advanceTimersByTimeAsync(200);
    latest().activity(8);
    live.stop();
    expect(latest().closed).toBe(true);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
