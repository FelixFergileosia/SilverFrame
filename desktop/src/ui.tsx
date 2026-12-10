import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { DaemonOffline } from "./api";

export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(true);
  const run = useCallback(async () => {
    setLoading(true);
    try {
      setData(await load());
      setError(null);
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    run();
  }, [run]);
  return { data, error, loading, reload: run, setData };
}

/** Calls `tick` now and every `ms` while mounted. */
export function usePoll(tick: () => void, ms: number) {
  const saved = useRef(tick);
  saved.current = tick;
  useEffect(() => {
    saved.current();
    const id = window.setInterval(() => saved.current(), ms);
    return () => window.clearInterval(id);
  }, [ms]);
}

export function View(props: { title: string; lead?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="view">
      <header className="view-head">
        <h1>{props.title}</h1>
        <div className="lead truncate">{props.lead}</div>
        {props.actions && <div className="actions">{props.actions}</div>}
      </header>
      <div className="view-body">{props.children}</div>
    </section>
  );
}

export function Card(props: { title: string; note?: ReactNode; tools?: ReactNode; flush?: boolean; children: ReactNode; foot?: ReactNode }) {
  return (
    <div className="card">
      <div className="card-head">
        <h2>{props.title}</h2>
        {props.note && <span className="note">{props.note}</span>}
        {props.tools}
      </div>
      <div className={`card-body ${props.flush ? "flush" : ""}`}>{props.children}</div>
      {props.foot && <div className="card-foot">{props.foot}</div>}
    </div>
  );
}

/** Loading, error, and empty views name the cause and the next step. */
export function StateView(props: {
  loading?: boolean;
  error?: Error | null;
  empty?: boolean;
  emptyTitle?: string;
  emptyText?: ReactNode;
  loadingText: string;
  onRetry?: () => void;
  children?: ReactNode;
}) {
  if (props.error) {
    const offline = props.error instanceof DaemonOffline;
    return (
      <div className="state-view" role="alert">
        <h3>{offline ? "Daemon tidak menjawab" : "Gagal memuat"}</h3>
        <p>{offline ? "Nyalakan daemon dari halaman Ringkasan, lalu coba lagi." : props.error.message}</p>
        {props.onRetry && <button className="btn tiny" onClick={props.onRetry}>Coba lagi</button>}
      </div>
    );
  }
  if (props.loading) {
    return (
      <div className="state-view" aria-busy="true">
        <p>{props.loadingText}</p>
      </div>
    );
  }
  if (props.empty) {
    return (
      <div className="state-view">
        <h3>{props.emptyTitle}</h3>
        <p>{props.emptyText}</p>
      </div>
    );
  }
  return <>{props.children}</>;
}

export function Notice(props: { tone?: "warn" | "error"; children: ReactNode }) {
  return (
    <div className={`notice ${props.tone ?? ""}`} role={props.tone === "error" ? "alert" : undefined}>
      {props.children}
    </div>
  );
}

export function CopyBlock(props: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(props.text);
      setCopied(true);
      setFailed(false);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setFailed(true);
    }
  }
  return (
    <div className="copy">
      <pre aria-label={props.label}>{props.text}</pre>
      <button className="btn tiny" onClick={copy} aria-live="polite">
        {copied ? "Tersalin" : failed ? "Salin manual" : "Salin"}
      </button>
    </div>
  );
}

export function since(iso: string | null | undefined): string {
  if (!iso) return "";
  const secs = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (secs < 60) return "baru saja";
  if (secs < 3600) return `${Math.floor(secs / 60)} menit lalu`;
  if (secs < 86400) return `${Math.floor(secs / 3600)} jam lalu`;
  return `${Math.floor(secs / 86400)} hari lalu`;
}

export function uptime(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  return h ? `${h} j ${m} m` : `${m} m`;
}

export const number = new Intl.NumberFormat("id-ID");
