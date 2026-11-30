import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage, params as clean } from "@/api/client";
import type { Page } from "@/types";

/** GET a resource, re-fetching when `deps` change. Optional auto-refresh interval. */
export function useFetch<T>(url: string | null, query: Record<string, unknown> = {}, refreshMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!!url);
  const key = JSON.stringify([url, query]);
  const seqRef = useRef(0);

  const load = useCallback(async (silent = false) => {
    if (!url) return;
    const seq = ++seqRef.current;
    if (!silent) setLoading(true);
    try {
      const r = await api.get<T>(url, { params: clean(query) });
      if (seq === seqRef.current) { setData(r.data); setError(null); }
    } catch (e) {
      if (seq === seqRef.current) setError(errorMessage(e));
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!refreshMs) return;
    const t = setInterval(() => { if (document.visibilityState === "visible") void load(true); }, refreshMs);
    return () => clearInterval(t);
  }, [load, refreshMs]);

  return { data, error, loading, reload: load, setData };
}

export interface TableState {
  page: number; page_size: number; sort?: string; order: "asc" | "desc"; q: string;
}

/** Server-side paginated list with filters. */
export function usePaged<T>(url: string, filters: Record<string, unknown> = {}, initial: Partial<TableState> = {}, refreshMs?: number) {
  const [state, setState] = useState<TableState>({ page: 1, page_size: 25, order: "desc", q: "", ...initial });
  const filterKey = JSON.stringify(filters);
  const prevFilters = useRef(filterKey);
  useEffect(() => {
    if (prevFilters.current !== filterKey) {
      prevFilters.current = filterKey;
      setState((s) => ({ ...s, page: 1 }));
    }
  }, [filterKey]);
  const res = useFetch<Page<T>>(url, { ...filters, ...state }, refreshMs);
  return {
    ...res, state,
    setPage: (page: number) => setState((s) => ({ ...s, page })),
    setPageSize: (page_size: number) => setState((s) => ({ ...s, page_size, page: 1 })),
    setSearch: (q: string) => setState((s) => ({ ...s, q, page: 1 })),
    setSort: (sort: string) => setState((s) => ({ ...s, sort, order: s.sort === sort && s.order === "desc" ? "asc" : "desc" })),
  };
}

export function useDebounced<T>(value: T, ms = 350): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}
