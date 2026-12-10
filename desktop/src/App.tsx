import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, DaemonOffline, inTauri, type Job, type Status } from "./api";
import { CloseIcon, LinkIcon, MaximizeIcon, MinimizeIcon, PulseIcon, QueueIcon, RestoreIcon, WaveIcon } from "./icons";
import { usePoll } from "./ui";
import Overview from "./pages/Overview";
import Narration from "./pages/Narration";
import Agents from "./pages/Agents";
import Activity from "./pages/Activity";

export type PageId = "ringkasan" | "narasi" | "agen" | "aktivitas";
export type Daemon = { state: "checking" } | { state: "offline"; reason: string } | { state: "online"; status: Status };

const PAGES: { id: PageId; label: string; icon: ReactNode }[] = [
  { id: "ringkasan", label: "Ringkasan", icon: <PulseIcon /> },
  { id: "narasi", label: "Narasi", icon: <WaveIcon /> },
  { id: "agen", label: "Agen", icon: <LinkIcon /> },
  { id: "aktivitas", label: "Aktivitas", icon: <QueueIcon /> },
];
const ACTIVE = new Set(["queued", "running", "stalled"]);
const PROVIDER_NAME: Record<string, string> = { edge: "Microsoft", elevenlabs: "ElevenLabs" };

function savedPage(): PageId {
  try {
    const value = localStorage.getItem("page") as PageId | null;
    return PAGES.some((p) => p.id === value) ? (value as PageId) : "ringkasan";
  } catch {
    return "ringkasan";
  }
}

async function notifyFailure(job: Job) {
  if (!inTauri) return;
  const { isPermissionGranted, requestPermission, sendNotification } = await import("@tauri-apps/plugin-notification");
  let granted = await isPermissionGranted();
  if (!granted) granted = (await requestPermission()) === "granted";
  if (!granted) return;
  const film = job.work_dir?.split(/[\\/]/).pop() ?? "";
  sendNotification({
    title: `${job.tool} ${job.state === "partial" ? "belum lengkap" : "gagal"}${film ? `: ${film}` : ""}`,
    body: job.last_error ?? "Buka Aktivitas untuk detailnya.",
  });
}

/** Minimize, maximize/restore, and close-to-tray for the frameless window. Only rendered inside Tauri. */
function WindowControls() {
  const [maximized, setMaximized] = useState(false);
  useEffect(() => {
    let stop: (() => void) | undefined;
    (async () => {
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      const win = getCurrentWindow();
      setMaximized(await win.isMaximized());
      stop = await win.onResized(async () => setMaximized(await win.isMaximized()));
    })();
    return () => stop?.();
  }, []);
  async function act(what: "min" | "max" | "close") {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    const win = getCurrentWindow();
    if (what === "min") await win.minimize();
    if (what === "max") await win.toggleMaximize();
    if (what === "close") await win.hide();
  }
  return (
    <div className="winctl">
      <button onClick={() => act("min")} aria-label="Minimize" title="Minimize"><MinimizeIcon /></button>
      <button onClick={() => act("max")} aria-label={maximized ? "Restore" : "Maximize"} title={maximized ? "Restore" : "Maximize"}>
        {maximized ? <RestoreIcon /> : <MaximizeIcon />}
      </button>
      <button className="close" onClick={() => act("close")} aria-label="Tutup ke tray" title="Tutup ke tray (Keluar dari ikon tray)">
        <CloseIcon />
      </button>
    </div>
  );
}

export default function App() {
  const [page, setPage] = useState<PageId>(savedPage);
  const [daemon, setDaemon] = useState<Daemon>({ state: "checking" });
  const [jobs, setJobs] = useState<Job[]>([]);
  const seen = useRef<Map<string, string>>(new Map());

  function go(next: PageId) {
    setPage(next);
    try {
      localStorage.setItem("page", next);
    } catch {
      /* remembering the page is a convenience only */
    }
  }

  async function refresh() {
    try {
      const status = await api.get<Status>("/api/status");
      setDaemon({ state: "online", status });
      const list = (await api.get<{ jobs: Job[] }>("/api/jobs")).jobs;
      for (const job of list) {
        const before = seen.current.get(job.job_id);
        if (before && before !== job.state && (job.state === "failed" || job.state === "partial")) notifyFailure(job);
        seen.current.set(job.job_id, job.state);
      }
      setJobs(list);
    } catch (err) {
      setDaemon({ state: "offline", reason: err instanceof DaemonOffline ? err.message : (err as Error).message });
    }
  }

  usePoll(refresh, 3000);

  const active = jobs.filter((job) => ACTIVE.has(job.state));
  const done = active.reduce((sum, job) => sum + job.progress.n, 0);
  const total = active.reduce((sum, job) => sum + Math.max(job.progress.total, 1), 0);
  const progress = active.length ? Math.min(100, (done / total) * 100) : 0;
  const current = PAGES.find((p) => p.id === page)!;

  return (
    <div className="app">
      <header className="titlebar" data-tauri-drag-region>
        <span className="name" data-tauri-drag-region>Explainer Media</span>
        <span className="where" data-tauri-drag-region>{current.label}</span>
        <div className="drag" data-tauri-drag-region />
        {inTauri && <WindowControls />}
      </header>
      <div className="rule" role="progressbar" aria-label="Progres job agen" aria-valuemin={0} aria-valuemax={100}
           aria-valuenow={Math.round(progress)}>
        <span style={{ width: `${progress}%` }} />
      </div>
      <div className="body">
        <nav className="rail" aria-label="Menu utama">
          {PAGES.map((item) => (
            <button key={item.id} className="rail-item" aria-current={page === item.id ? "page" : undefined}
                    onClick={() => go(item.id)}>
              {item.icon}
              <span>{item.label}</span>
              {item.id === "aktivitas" && active.length > 0 && (
                <span className="count" aria-label={`${active.length} job berjalan`}>{active.length}</span>
              )}
            </button>
          ))}
        </nav>
        {page === "ringkasan" && <Overview daemon={daemon} jobs={jobs} go={go} onStarted={refresh} />}
        {page === "narasi" && <Narration daemon={daemon} />}
        {page === "agen" && <Agents daemon={daemon} />}
        {page === "aktivitas" && <Activity daemon={daemon} jobs={jobs} onChange={refresh} />}
      </div>
      <footer className="statusbar" aria-live="polite">
        <span className="item">
          <span className={`dot ${daemon.state === "online" ? "on" : daemon.state === "offline" ? "off" : "wait"}`} />
          {daemon.state === "online" ? "Daemon berjalan" : daemon.state === "offline" ? "Daemon mati" : "Memeriksa daemon"}
        </span>
        <span className="item mono">127.0.0.1:3196/mcp</span>
        {daemon.state === "online" && (
          <span className="item">Narasi: {PROVIDER_NAME[daemon.status.provider] ?? daemon.status.provider}</span>
        )}
        <span className="spacer" />
        <span className="item">{active.length ? `${active.length} job berjalan` : "Tidak ada job berjalan"}</span>
        {daemon.state === "online" && <span className="item mono">v{daemon.status.version}</span>}
      </footer>
    </div>
  );
}
