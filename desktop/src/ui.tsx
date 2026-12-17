import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { DaemonOffline } from "./api";
import { CloseIcon, Icon } from "./icons";

export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(true);
  const latest = useRef(0);
  const run = useCallback(async () => {
    const id = ++latest.current;
    setLoading(true);
    try {
      const result = await load();
      if (id !== latest.current) return;
      setData(result);
      setError(null);
    } catch (err) {
      if (id === latest.current) setError(err as Error);
    } finally {
      if (id === latest.current) setLoading(false);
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

export function Drawer(props: { label: string; title: string; children: ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  return (
    <dialog ref={dialog} aria-labelledby="drawer-title" onCancel={props.onClose}
            onClick={(event) => {
              if (event.target === dialog.current && event.clientX < dialog.current.getBoundingClientRect().left) {
                props.onClose();
              }
            }}>
      <header className="row">
        <div className="grow">
          <div className="eyebrow">{props.label}</div>
          <h2 id="drawer-title">{props.title}</h2>
        </div>
        <button className="btn" aria-label="Close details" onClick={props.onClose}><CloseIcon /></button>
      </header>
      {props.children}
    </dialog>
  );
}

export function Card(props: { title: string; note?: ReactNode; tools?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      <header className="card-head">
        <div className="grow">
          <h2>{props.title}</h2>
          {props.note && <div className="help">{props.note}</div>}
        </div>
        {props.tools}
      </header>
      {props.children}
    </section>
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
        <h3>{offline ? "The daemon is not answering" : "Could not load"}</h3>
        <p>{offline ? "Go back to the launcher and press Run SilverFrame to start it, then try again." : props.error.message}</p>
        {props.onRetry && <button className="btn tiny" onClick={props.onRetry}>Try again</button>}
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

export function CopyButton(props: { text: string; label?: string }) {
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
    <button className={props.label ? "btn primary" : "btn"} onClick={copy} aria-live="polite">
      <Icon name={copied ? "check" : "copy"} />
      {copied ? "Copied" : failed ? "Copy manually" : props.label ?? "Copy"}
    </button>
  );
}

export function CopyBlock(props: { text: string; label: string; action?: string }) {
  return (
    <div className="stack">
      <pre aria-label={props.label}>{props.text}</pre>
      <div><CopyButton text={props.text} label={props.action ?? "Copy configuration"} /></div>
    </div>
  );
}

export function since(iso: string | null | undefined): string {
  if (!iso) return "";
  const secs = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (secs < 60) return "just now";
  if (secs < 3600) return `${Math.floor(secs / 60)} min ago`;
  if (secs < 86400) return `${Math.floor(secs / 3600)} h ago`;
  const days = Math.floor(secs / 86400);
  return days === 1 ? "1 day ago" : `${days} days ago`;
}

export function uptime(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  return h ? `${h} h ${m} m` : `${m} m`;
}

export const number = new Intl.NumberFormat("en-US");
