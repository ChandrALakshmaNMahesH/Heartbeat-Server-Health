import { useCallback, useEffect, useRef, useState } from "react";
import { notifyUnauthorized, tokenStore } from "@/api/client";
import type { Connection, LiveApp, LiveBroker, LiveSnapshot } from "./types";

const STALE_MS = 45_000; // server sends at least a keep-alive every 15 s
const MAX_BACKOFF_MS = 30_000;

/** Keep object identity for unchanged items so memoised cards do not re-render. */
function reuse<T extends { id: number }>(prev: T[] | undefined, next: T[]): T[] {
  if (!prev) return next;
  const old = new Map(prev.map((x) => [x.id, x]));
  return next.map((n) => {
    const o = old.get(n.id);
    return o && JSON.stringify(o) === JSON.stringify(n) ? o : n;
  });
}

function parseBlock(block: string): { event: string; data: string } | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith(":")) continue; // comment / keep-alive
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  return data.length ? { event, data: data.join("\n") } : null;
}

/**
 * Server-Sent Events over fetch (so the token travels in the Authorization header, never
 * in a URL). One connection per open tab; reconnects with exponential back-off and jitter;
 * a watchdog reconnects if the server goes silent.
 */
export function useLiveStream(enabled: boolean) {
  const [snapshot, setSnapshot] = useState<LiveSnapshot | null>(null);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [error, setError] = useState<string | null>(null);
  const [lastMessageAt, setLastMessageAt] = useState<Date | null>(null);
  const [lastCycleAt, setLastCycleAt] = useState<string | null>(null);
  const [retryAt, setRetryAt] = useState<number | null>(null);
  const [generation, setGeneration] = useState(0);
  const snapRef = useRef<LiveSnapshot | null>(null);

  const reconnect = useCallback(() => setGeneration((g) => g + 1), []);

  useEffect(() => {
    if (!enabled) return;
    let stopped = false;
    let attempt = 0;
    let ctrl: AbortController | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let watchdog: ReturnType<typeof setInterval> | null = null;
    let lastByte = Date.now();

    const schedule = (msg: string) => {
      if (stopped) return;
      attempt += 1;
      const delay = Math.min(MAX_BACKOFF_MS, 1000 * 2 ** Math.min(attempt - 1, 5)) * (0.8 + Math.random() * 0.4);
      setConnection("reconnecting");
      setError(msg);
      setRetryAt(Date.now() + delay);
      retryTimer = setTimeout(() => void run(), delay);
    };

    const handle = (event: string, data: string) => {
      lastByte = Date.now();
      setLastMessageAt(new Date());
      if (event === "snapshot") {
        const s = JSON.parse(data) as LiveSnapshot;
        const prev = snapRef.current;
        const next: LiveSnapshot = {
          ...s,
          applications: reuse<LiveApp>(prev?.applications, s.applications),
          brokers: reuse<LiveBroker>(prev?.brokers, s.brokers),
        };
        snapRef.current = next;
        setSnapshot(next);
        setLastCycleAt(s.last_cycle_at);
        setConnection("live");
        setError(null);
        setRetryAt(null);
        attempt = 0;
      } else if (event === "ping") {
        const p = JSON.parse(data) as { last_cycle_at: string | null };
        setLastCycleAt(p.last_cycle_at);
      } else if (event === "auth") {
        stopped = true;
        notifyUnauthorized();
      } else if (event === "error") {
        setError((JSON.parse(data) as { message: string }).message);
      }
    };

    async function run() {
      if (stopped) return;
      const token = tokenStore.get();
      if (!token) { notifyUnauthorized(); return; }
      ctrl = new AbortController();
      setConnection((c) => (c === "live" ? "reconnecting" : c));
      try {
        const res = await fetch("/api/v1/stream", {
          headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
          signal: ctrl.signal,
          cache: "no-store",
        });
        if (res.status === 401) { stopped = true; notifyUnauthorized(); return; }
        if (!res.ok || !res.body) { schedule(res.status === 503 ? "Server busy" : `Live updates unavailable (HTTP ${res.status})`); return; }
        lastByte = Date.now();
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          lastByte = Date.now();
          buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
          let i: number;
          while ((i = buf.indexOf("\n\n")) >= 0) {
            const block = buf.slice(0, i);
            buf = buf.slice(i + 2);
            const ev = parseBlock(block);
            if (ev) handle(ev.event, ev.data);
            if (stopped) return;
          }
        }
        schedule("Connection closed by server");
      } catch (e) {
        if (stopped) return;
        schedule((e as Error)?.name === "AbortError" ? "Connection timed out" : "Cannot reach the platform");
      }
    }

    watchdog = setInterval(() => {
      if (!stopped && ctrl && Date.now() - lastByte > STALE_MS) ctrl.abort();
    }, 5000);
    void run();
    return () => {
      stopped = true;
      ctrl?.abort();
      if (retryTimer) clearTimeout(retryTimer);
      if (watchdog) clearInterval(watchdog);
    };
  }, [enabled, generation]);

  return { snapshot, connection, error, lastMessageAt, lastCycleAt, retryAt, reconnect };
}
