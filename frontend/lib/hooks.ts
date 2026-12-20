"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { tokenStore } from "@/services/api";

/** The current access token (null when signed out). Re-renders on sign-in/out in any tab. */
export function useToken(): string | null | undefined {
  return useSyncExternalStore(
    tokenStore.subscribe,
    () => tokenStore.get(),
    () => undefined, // server render: unknown yet
  );
}

export type Async<T> =
  | { status: "loading"; data?: T; error?: undefined }
  | { status: "error"; data?: T; error: string }
  | { status: "ready"; data: T; error?: undefined };

/**
 * Load data on mount and whenever `deps` change. `refreshMs` re-fetches on an interval while
 * the returned predicate says so (used to follow a running review live).
 */
export function useApi<T>(
  load: () => Promise<T>,
  deps: unknown[] = [],
  poll?: { ms: number; while: (data: T) => boolean },
) {
  const [state, setState] = useState<Async<T>>({ status: "loading" });
  const loadRef = useRef(load);
  const pollRef = useRef(poll);
  useEffect(() => {
    loadRef.current = load;
    pollRef.current = poll;
  });

  const reload = useCallback(async () => {
    try {
      const data = await loadRef.current();
      setState({ status: "ready", data });
      return data;
    } catch (err) {
      setState((s) => ({ status: "error", data: s.data, error: (err as Error).message }));
      return undefined;
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      const data = await reload();
      const p = pollRef.current;
      if (!cancelled && p && data !== undefined && p.while(data)) {
        timer = setTimeout(tick, p.ms);
      }
    };
    tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { ...state, reload, setData: (data: T) => setState({ status: "ready", data }) };
}
