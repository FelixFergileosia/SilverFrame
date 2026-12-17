import { useRef, useState } from "react";
import { api, DAEMON, inTauri, PROVIDER_NAME, type Job, type Status } from "./api";
import { Icon } from "./icons";
import WindowControls from "./WindowControls";
import { ACTIVE } from "./jobs";
import { StateView, usePoll } from "./ui";
import Overview from "./pages/Overview";
import Narration from "./pages/Narration";
import Agents from "./pages/Agents";
import Activity from "./pages/Activity";

export type PageId = "overview" | "narration" | "agents" | "activity";
export type Daemon =
  | { state: "checking"; starting: boolean }
  | { state: "offline"; reason: string }
  | { state: "online"; status: Status };

/** How long a daemon started by the launcher may take to answer before the panel calls it offline. */
const BOOT_GRACE_MS = 30_000;

const PAGES = [
  { id: "overview", label: "Overview", icon: "grid", lead: "Service readiness, dependencies, and jobs that need attention." },
  { id: "narration", label: "Narration", icon: "voice", lead: "Manage voice providers, credentials, and narration policy." },
  { id: "agents", label: "Agents", icon: "link", lead: "Connect AI agents to the local service over MCP." },
  { id: "activity", label: "Activity", icon: "queue", lead: "Follow the jobs agents run and act on failures." },
] as const;

function savedPage(): PageId {
  try {
    const value = localStorage.getItem("page") as PageId | null;
    return PAGES.some((p) => p.id === value) ? (value as PageId) : "overview";
  } catch {
    return "overview";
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
    title: `${job.tool} ${job.state === "partial" ? "incomplete" : "failed"}${film ? `: ${film}` : ""}`,
    body: job.last_error ?? "Open Activity for details.",
  });
}

export default function App({ spawned, onLauncher }: { spawned: boolean; onLauncher: () => void }) {
  const [page, setPage] = useState<PageId>(savedPage);
  const [daemon, setDaemon] = useState<Daemon>({ state: "checking", starting: spawned });
  const bootUntil = useRef(spawned ? Date.now() + BOOT_GRACE_MS : 0);
  const [jobs, setJobs] = useState<Job[]>([]);
  const seen = useRef<Map<string, string>>(new Map());

  const [activity, setActivity] = useState<{ problems: boolean; jobId?: string }>({ problems: false });
  const pending = useRef(false);

  function go(next: PageId, problems = false, jobId?: string) {
    if (next === "activity") setActivity({ problems, jobId });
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
      bootUntil.current = 0;
      setDaemon({ state: "online", status });
      for (const job of list) {
        const before = seen.current.get(job.job_id);
        if (before && before !== job.state && (job.state === "failed" || job.state === "partial")) notifyFailure(job);
        seen.current.set(job.job_id, job.state);
      }
      setJobs(list.filter((job) => job.tool !== "draft_timing"));
    } catch (err) {
      if (Date.now() < bootUntil.current) return; // the daemon the launcher started is still booting
      setJobs([]);
      setDaemon({ state: "offline", reason: (err as Error).message });
    } finally {
      pending.current = false;
    }
  }

  usePoll(refresh, daemon.state === "checking" ? 1000 : 3000);

  const active = jobs.filter((job) => ACTIVE.has(job.state));
  const done = active.reduce((sum, job) => sum + job.progress.n, 0);
  const total = active.reduce((sum, job) => sum + Math.max(job.progress.total, 1), 0);
  const progress = active.length ? Math.min(100, (done / total) * 100) : 0;
  const current = PAGES.find((p) => p.id === page)!;
  const word = daemon.state === "online" ? "Daemon online"
    : daemon.state === "offline" ? "Daemon offline"
    : daemon.starting ? "Starting daemon" : "Checking daemon";

  return (
    <div className="app">
      <header className="titlebar" data-tauri-drag-region>
        <span className="brand"><Icon name="film" /></span>
        <span className="name" data-tauri-drag-region><strong>SilverFrame</strong></span>
        <div className="grow" data-tauri-drag-region />
        {inTauri && <WindowControls />}
      </header>
      <div className="body">
        <nav className="rail" aria-label="Main menu">
          <div className="eyebrow">Workspace</div>
          {PAGES.map((item) => (
            <button key={item.id} className="rail-item" aria-current={page === item.id ? "page" : undefined}
                    onClick={() => go(item.id)}>
              <Icon name={item.icon} />
              {item.label}
              {item.id === "activity" && active.length > 0 && <span className="count">{active.length}</span>}
            </button>
          ))}
          <div className="runtime row">
            <Icon name="server" />
            <div><strong>Local runtime</strong><div className="mono">{new URL(DAEMON).host}</div></div>
          </div>
        </nav>
        <main key={page} className={"page-" + page}>
          <header className="page-title">
            <div className="grow">
              <div className="eyebrow">Workspace / {current.label}</div>
              <h1>{current.label}</h1>
              <p>{current.lead}</p>
            </div>
            <span className={"badge " + daemon.state}>{word}</span>
          </header>
          {daemon.state === "checking"
            ? <StateView loading loadingText={daemon.starting ? "Starting the daemon…" : "Contacting the local daemon…"} />
            : <>
              {page === "overview" && <Overview daemon={daemon} jobs={jobs} go={go} onRetry={refresh} onLauncher={onLauncher} />}
              {page === "narration" && <Narration daemon={daemon} onSaved={refresh} />}
              {page === "agents" && <Agents daemon={daemon} />}
              {page === "activity" && <Activity daemon={daemon} jobs={jobs} onChange={refresh} initial={activity} />}
            </>}
        </main>
      </div>
      <footer className="statusbar" aria-live="polite">
        <span className={"dot " + daemon.state} />
        {daemon.state === "online" ? "Daemon running" : word}
        <span className="mono">{new URL(DAEMON).host}/mcp</span>
        {daemon.state === "online" && <>
          <Icon name="voice" size={13} />
          {PROVIDER_NAME[daemon.status.provider] ?? daemon.status.provider}
          <span className="grow" />
          {active.length ? active.length + (active.length === 1 ? " active job" : " active jobs") : "No active jobs"}
          {active.length > 0 && <progress aria-label="Agent job progress" max={100} value={progress} />}
          <span className="mono">v{daemon.status.version}</span>
        </>}
      </footer>
    </div>
  );
}
