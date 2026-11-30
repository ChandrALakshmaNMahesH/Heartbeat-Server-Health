import axios, { AxiosError } from "axios";

const TOKEN_KEY = "ma_hb_token";

export const tokenStore = {
  get: (): string | null => {
    try { return sessionStorage.getItem(TOKEN_KEY); } catch { return null; }
  },
  set: (t: string) => { try { sessionStorage.setItem(TOKEN_KEY, t); } catch { /* storage unavailable */ } },
  clear: () => { try { sessionStorage.removeItem(TOKEN_KEY); } catch { /* storage unavailable */ } },
};

export const api = axios.create({ baseURL: "/api/v1", timeout: 60000 });

api.interceptors.request.use((cfg) => {
  const t = tokenStore.get();
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) { onUnauthorized = fn; }
/** Used by the live-update stream when the server ends a session (401 / account disabled). */
export function notifyUnauthorized() { tokenStore.clear(); onUnauthorized?.(); }

api.interceptors.response.use(
  (r) => r,
  (err: AxiosError) => {
    if (err.response?.status === 401 && !String(err.config?.url || "").includes("/auth/login")) {
      tokenStore.clear();
      onUnauthorized?.();
    }
    return Promise.reject(err);
  },
);

export function errorMessage(err: unknown): string {
  const e = err as AxiosError<{ error?: { message?: string; details?: unknown } }>;
  const body = e?.response?.data?.error;
  if (body?.message) {
    if (Array.isArray(body.details) && body.details.length) {
      const first = body.details[0] as { loc?: unknown[]; msg?: string };
      if (first?.msg) return `${body.message}: ${(first.loc || []).slice(1).join(".")} ${first.msg}`.trim();
    }
    return body.message;
  }
  if (e?.code === "ECONNABORTED") return "The request timed out";
  if (e?.message === "Network Error") return "Cannot reach the platform API";
  return e?.message || "Unexpected error";
}

export function errorCode(err: unknown): string | undefined {
  return (err as AxiosError<{ error?: { code?: string } }>)?.response?.data?.error?.code;
}

/** Strip empty values so query strings stay clean. */
export function params(obj: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  Object.entries(obj).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") out[k] = v; });
  return out;
}
