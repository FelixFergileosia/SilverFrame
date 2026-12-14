import { useRef, useState } from "react";
import { api, DAEMON, inTauri, PROVIDER_NAME, type Job, type Status } from "./api";
import { Icon } from "./icons";
import WindowControls from "./WindowControls";
import { ACTIVE } from "./jobs";
import { usePoll } from "./ui";
import Overview from "./pages/Overview";
import Narration from "./pages/Narration";
import Agents from "./pages/Agents";
import Activity from "./pages/Activity";

export type PageId = "ringkasan" | "narasi" | "agen" | "aktivitas";
export type Daemon = { state: "checking" } | { state: "offline"; reason: string } | { state: "online"; status: Status };

const PAGES = [
  { id: "ringkasan", label: "Ringkasan", icon: "grid", lead: "Kesiapan service, dependensi, dan pekerjaan yang memerlukan perhatian." },
  { id: "narasi", label: "Narasi", icon: "voice", lead: "Kelola penyedia suara, kredensial, dan kebijakan narasi." },
  { id: "agen", label: "Agen", icon: "link", lead: "Hubungkan agen AI ke service lokal melalui MCP." },
  { id: "aktivitas", label: "Aktivitas", icon: "queue", lead: "Pantau pekerjaan yang dijalankan agen dan tindak lanjuti kegagalan." },
] as const;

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

export default function App() {
  const [page, setPage] = useState<PageId>(savedPage);
  const [daemon, setDaemon] = useState<Daemon>({ state: "checking" });
  const [jobs, setJobs] = useState<Job[]>([]);
  const seen = useRef<Map<string, string>>(new Map());

  const [activity, setActivity] = useState<{ problems: boolean; jobId?: string }>({ problems: false });
  const pending = useRef(false);

  function go(next: PageId, problems = false, jobId?: string) {
    if (next === "aktivitas") setActivity({ problems, jobId });
    setPage(next);
    try {
      localStorage.setItem("page", next);
    } catch {
      /* remembering the page is a convenience only */
    }
  }

  async function refresh() {
    if (pending.current) return;
    pending.current = true;
    try {
      const status = await api.get<Status>("/api/status");
      const list = (await api.get<{ jobs: Job[] }>("/api/jobs")).jobs;
      setDaemon({ state: "online", status });
      for (const job of list) {
        const before = seen.current.get(job.job_id);
        if (before && before !== job.state && (job.state === "failed" || job.state === "partial")) notifyFailure(job);
        seen.current.set(job.job_id, job.state);
      }
      setJobs(list.filter((job) => job.tool !== "draft_timing"));
    } catch (err) {
      setJobs([]);
      setDaemon({ state: "offline", reason: (err as Error).message });
    } finally {
      pending.current = false;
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
        <span className="brand"><Icon name="film" /></span>
        <span className="name" data-tauri-drag-region><strong>SilverFrame</strong></span>
        <div className="grow" data-tauri-drag-region />
        {inTauri && <WindowControls />}
      </header>
      <div className="body">
        <nav className="rail" aria-label="Menu utama">
          <div className="eyebrow">Workspace</div>
          {PAGES.map((item) => (
            <button key={item.id} className="rail-item" aria-current={page === item.id ? "page" : undefined}
                    onClick={() => go(item.id)}>
              <Icon name={item.icon} />
              {item.label}
              {item.id === "aktivitas" && active.length > 0 && <span className="count">{active.length}</span>}
            </button>
          ))}
          <div className="runtime row">
            <Icon name="server" />
            <div><strong>Runtime lokal</strong><div className="mono">{new URL(DAEMON).host}</div></div>
          </div>
        </nav>
        <main key={page} className={page}>
          <header className="page-title">
            <div className="grow">
              <div className="eyebrow">Workspace / {current.label}</div>
              <h1>{current.label}</h1>
              <p>{current.lead}</p>
            </div>
            <span className={"badge " + daemon.state}>
              {daemon.state === "online" ? "Daemon online" : daemon.state === "offline" ? "Daemon offline" : "Memeriksa daemon"}
            </span>
          </header>
          {page === "ringkasan" && <Overview daemon={daemon} jobs={jobs} go={go} onStarted={refresh} />}
          {page === "narasi" && <Narration daemon={daemon} onSaved={refresh} />}
          {page === "agen" && <Agents daemon={daemon} />}
          {page === "aktivitas" && <Activity daemon={daemon} jobs={jobs} onChange={refresh} initial={activity} />}
        </main>
      </div>
      <footer className="statusbar" aria-live="polite">
        <span className={"dot " + daemon.state} />
        {daemon.state === "online" ? "Daemon berjalan" : daemon.state === "offline" ? "Daemon offline" : "Memeriksa daemon"}
        <span className="mono">{new URL(DAEMON).host}/mcp</span>
        {daemon.state === "online" && <>
          <Icon name="voice" size={13} />
          {PROVIDER_NAME[daemon.status.provider] ?? daemon.status.provider}
          <span className="grow" />
          {active.length ? active.length + " job aktif" : "Tidak ada job aktif"}
          {active.length > 0 && <progress aria-label="Progres job agen" max={100} value={progress} />}
          <span className="mono">v{daemon.status.version}</span>
        </>}
      </footer>
    </div>
  );
}
