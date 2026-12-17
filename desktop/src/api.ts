// Client for the daemon's /api routes. Inside Tauri it calls 127.0.0.1:3196 with the token from the
// data folder; in a plain browser it goes through the Vite proxy, which adds the token.

import { invoke } from "@tauri-apps/api/core";

export const DAEMON = "http://127.0.0.1:3196";
export const PROVIDER_NAME: Record<string, string> = { edge: "Microsoft", elevenlabs: "ElevenLabs" };
export const MCP_URL = DAEMON + "/mcp";
export const inTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

/** The daemon is not answering, or it has never run (no token file yet). */
export class DaemonOffline extends Error {}

let token: string | null = null;

async function headers(json: boolean): Promise<Record<string, string>> {
  const result: Record<string, string> = json ? { "Content-Type": "application/json" } : {};
  if (inTauri) {
    if (!token) {
      try {
        token = await invoke<string>("daemon_token");
      } catch (err) {
        throw new DaemonOffline(String(err));
      }
    }
    result["X-Explainer-Token"] = token;
  }
  return result;
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const base = inTauri ? DAEMON : "/daemon";
  let response: Response;
  try {
    response = await fetch(base + path, {
      method,
      headers: await headers(body !== undefined),
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    if (err instanceof DaemonOffline) throw err;
    throw new DaemonOffline("The daemon does not answer on 127.0.0.1:3196.");
  }
  const data = await response.json().catch(() => ({}));
  if (response.status === 503 && data.offline) throw new DaemonOffline("The daemon does not answer on 127.0.0.1:3196.");
  if (response.status === 401) token = null; // the daemon made a new token; read it again next time
  if (!response.ok) throw new ApiError(data.error ?? `HTTP ${response.status}`, response.status);
  return data as T;
}

export const api = {
  get: <T,>(path: string) => request<T>("GET", path),
  post: <T,>(path: string, body: unknown = {}) => request<T>("POST", path, body),
  put: <T,>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: <T,>(path: string) => request<T>("DELETE", path),
};

/** Full path to explainer-media.exe set in the launcher's Settings; empty means search PATH. */
export function daemonPath(): string {
  try {
    return localStorage.getItem("daemonPath") ?? "";
  } catch {
    return "";
  }
}

export function saveDaemonPath(path: string) {
  try {
    localStorage.setItem("daemonPath", path);
  } catch {
    /* without storage the path is used only until the launcher closes */
  }
}

/** Starts the daemon unless it already listens on its port. Resolves true when a new process was started. */
export function startDaemon(path = daemonPath()): Promise<boolean> {
  return invoke<boolean>("start_daemon", { path: path || null });
}

// ---- shapes returned by the daemon ---------------------------------------------------------

export type Status = {
  status: string;
  version: string;
  uptime_secs: number;
  active_jobs: Record<string, number>;
  provider: string;
  data_dir: string;
};

export type Job = {
  job_id: string;
  tool: string;
  state: "queued" | "running" | "stalled" | "succeeded" | "partial" | "failed" | "cancelled";
  progress: { n: number; total: number };
  last_progress_at: string | null;
  attempts: number;
  last_error: string | null;
  has_result?: boolean;
  work_dir?: string;
  updated_at?: string;
};

export type Check = { name: string; status: "ok" | "warn" | "fail"; detail: string; fix?: string };
export type Doctor = { version: string; ok: boolean; checks: Check[] };

export type Settings = {
  values: Record<string, string | number | string[]>;
  sources: Record<string, string>;
  locked: string[];
  file: string;
};

export type Provider = {
  id: "edge" | "elevenlabs";
  name: string;
  note: string;
  needs_key: boolean;
  active: boolean;
  ready: boolean;
  key_set?: boolean;
  key_hint?: string | null;
  key_source?: string | null;
};

export type Account = {
  tier: string | null;
  status: string | null;
  character_count: number | null;
  character_limit: number | null;
  next_reset: string | null;
};

export type ElevenVoice = {
  voice_id: string;
  name: string;
  category: string | null;
  labels: Record<string, string>;
  description: string | null;
  preview_url: string | null;
};

export type EdgeVoice = { voice_id: string; name: string; locale: string; gender: string };
export type Model = { model_id: string; name: string; note: string; languages?: number };

export type Agent = {
  id: string;
  name: string;
  config: string;
  how: string;
  snippet: string;
  installed: boolean;
  registered: boolean;
  url?: string;
  enabled?: boolean;
  problem?: string;
  problem_kind?: "url_mismatch" | "disabled" | "unreadable";
  kind: "command" | "toml";
};
