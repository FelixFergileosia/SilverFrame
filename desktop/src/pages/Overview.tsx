import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { api, inTauri, MCP_URL, type Agent, type Doctor, type Job, type Settings } from "../api";
import type { Daemon, PageId } from "../App";
import { Card, CopyBlock, CopyButton, Notice, StateView, uptime, useLoad } from "../ui";
import { Icon } from "../icons";
import { ACTIVE, PROBLEM, STATE_WORD, TOOL_WORD, filmName } from "../jobs";

let doctorOnce: Doctor | null = null; // one environment check per app session; it starts Chromium

function Offline(props: { reason: string; onStarted: () => void }) {
  const [path, setPath] = useState(() => {
    try {
      return localStorage.getItem("daemonPath") ?? "";
    } catch {
      return "";
    }
  });
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone?: "error"; text: string } | null>(null);

  async function start() {
    setBusy(true);
    setMessage(null);
    try {
      localStorage.setItem("daemonPath", path);
    } catch {
      /* the path is a convenience; starting still works without storing it */
    }
    try {
      const result = await invoke<string>("start_daemon", { path: path || null });
      setMessage({ text: `${result}. Menunggu daemon menjawab...` });
      window.setTimeout(props.onStarted, 2500);
    } catch (err) {
      setMessage({ tone: "error", text: String(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <Card title="Pemulihan koneksi" note="Jalankan executable lokal untuk mengaktifkan service.">
        {inTauri ? (
          <div className="form">
            <label className="field">
              <span>Lokasi explainer-media.exe (opsional)</span>
              <input className="input mono" value={path} onChange={(e) => setPath(e.target.value)}
                     placeholder="C:\path\to\.venv\Scripts\explainer-media.exe" />
            </label>
            <p className="help">Kosongkan untuk mencari executable di PATH.</p>
            <div className="row">
              <button className="btn primary" onClick={start} disabled={busy}>
                <Icon name="start" />{busy ? "Menyalakan..." : "Nyalakan daemon"}
              </button>
              <button className="btn" onClick={props.onStarted}><Icon name="refresh" />Periksa koneksi</button>
            </div>
            {message && <Notice tone={message.tone}>{message.text}</Notice>}
          </div>
        ) : (
          <div className="form">
            <p className="help">Jalankan perintah ini di terminal:</p>
            <CopyBlock label="Perintah menyalakan daemon" text="explainer-media serve" action="Salin perintah" />
          </div>
        )}
        <p className="help" style={{ marginTop: 10 }}>Detail: <span className="mono">{props.reason}</span></p>
      </Card>
    </div>
  );
}

export default function Overview(props: { daemon: Daemon; jobs: Job[]; go: (page: PageId, problems?: boolean, jobId?: string) => void; onStarted: () => void }) {
  const online = props.daemon.state === "online";
  const summary = useLoad(async () => {
    if (!online) return null;
    const [settings, agents] = await Promise.all([
      api.get<Settings>("/api/settings"),
      api.get<{ agents: Agent[] }>("/api/agents"),
    ]);
    return { settings, agents: agents.agents };
  }, [online]);

  const [doctor, setDoctor] = useState<Doctor | null>(doctorOnce);
  const [checking, setChecking] = useState(false);
  const [doctorError, setDoctorError] = useState<string | null>(null);
  const [workersBusy, setWorkersBusy] = useState(false);

  async function runDoctor() {
    setChecking(true);
    setDoctorError(null);
    try {
      doctorOnce = await api.post<Doctor>("/api/doctor");
      setDoctor(doctorOnce);
    } catch (err) {
      setDoctorError((err as Error).message);
    } finally {
      setChecking(false);
    }
  }

  useEffect(() => {
    if (online && !doctorOnce) runDoctor();
  }, [online]);

  const [workerError, setWorkerError] = useState("");
  async function setWorkers(value: number) {
    setWorkerError("");
    setWorkersBusy(true);
    try {
      const updated = await api.put<Settings>("/api/settings", { render_workers: value });
      summary.setData(summary.data ? { ...summary.data, settings: updated } : summary.data);
    } catch (err) {
      setWorkerError((err as Error).message);
    } finally {
      setWorkersBusy(false);
    }
  }

  if (props.daemon.state === "checking") {
    return <StateView loading loadingText="Menghubungi daemon lokal…" />;
  }

  const status = props.daemon.state === "online" ? props.daemon.status : null;
  const settings = summary.data?.settings;
  const agents = summary.data?.agents ?? [];
  const connected = agents.filter((agent) => agent.registered && !agent.problem).length;
  const active = props.jobs.filter((job) => ACTIVE.has(job.state));
  const problems = props.jobs.filter((job) => PROBLEM.has(job.state));
  const eleven = settings?.values.tts_provider === "elevenlabs";
  const voice = eleven
    ? settings?.values.elevenlabs_voice_name || settings?.values.elevenlabs_voice || "Pilih suara"
    : String(settings?.values.default_voice ?? "").split("-").slice(2).join("-");
  const locked = settings?.locked.includes("render_workers");
  const ready = doctor?.checks.filter((check) => check.status === "ok").length;
  const shortcuts = [
    { page: "narasi", title: "Narasi aktif", icon: "voice", value: eleven ? "ElevenLabs" : "Microsoft", detail: voice },
    { page: "agen", title: "Agen terdaftar", icon: "link", value: connected + " / " + agents.length, detail: "Konfigurasi MCP sesuai" },
    { page: "aktivitas", title: "Job aktif", icon: "film", value: active.length, detail: problems.length + " job perlu perhatian" },
  ] as const;

  return (
    <div className="stack">
      <section className={online ? "hero" : "hero offline"}>
        <div className="row">
          <span className="server-icon"><Icon name="server" size={24} /></span>
          <div>
            <div className="eyebrow">Daemon lokal</div>
            <h2>{online ? "Daemon berjalan" : "Daemon offline"}</h2>
            <p>{online ? "Service siap menerima permintaan dari agen melalui MCP." : "Service belum siap menerima permintaan narasi atau render."}</p>
          </div>
        </div>
        <div className="facts">
          <div>
            <h3>Endpoint MCP</h3>
            <div className="row"><code>{MCP_URL}</code><CopyButton text={MCP_URL} /></div>
          </div>
          <div><h3>Versi</h3><strong>{status ? "v" + status.version : "—"}</strong></div>
          <div><h3>Waktu aktif</h3><strong>{status ? uptime(status.uptime_secs) : "—"}</strong></div>
        </div>
      </section>
      {props.daemon.state === "offline" && <Offline reason={props.daemon.reason} onStarted={props.onStarted} />}
      {status && <>
        <StateView loading={summary.loading} error={summary.error} onRetry={summary.reload} loadingText="Memuat pengaturan…">
          <div className="three shortcuts">
            {shortcuts.map((item) => (
              <button key={item.page} onClick={() => props.go(item.page)}>
                <span className="row"><Icon name={item.icon} /><span className="grow">{item.title}</span><Icon name="next" /></span>
                <strong>{item.value}</strong>
                <span className="truncate">{item.detail}</span>
              </button>
            ))}
          </div>
        </StateView>
        <div className="overview-grid">
          <Card title="Pemeriksaan lingkungan" note="Doctor · dependensi dan kesiapan render"
                tools={<button className="btn" onClick={runDoctor} disabled={checking}>
                  <Icon name="refresh" />{checking ? "Memeriksa…" : "Periksa ulang"}
                </button>}>
            {doctorError && <Notice tone="error">Pemeriksaan gagal. {doctorError}</Notice>}
            {doctor && !doctorError && <>
              <span className={doctor.checks.length === ready ? "badge ok" : "badge warn"}>
                {ready} / {doctor.checks.length} siap
              </span>
              <div className="checks">
                {doctor.checks.map((check) => (
                  <div className="check-row" key={check.name}>
                    <span className={"badge " + check.status}>
                      {check.status === "ok" ? "OK" : check.status === "warn" ? "Cek" : "Gagal"}
                    </span>
                    <strong>{check.name}</strong>
                    <div>
                      <div className="mono truncate" title={check.detail}>{check.detail}</div>
                      {check.fix && <p className="help">Perbaikan · {check.fix}</p>}
                    </div>
                  </div>
                ))}
              </div>
            </>}
          </Card>
          <div className="stack">
            <Card title="Perlu perhatian" tools={<button className="link" onClick={() => props.go("aktivitas", true)}>Lihat semua →</button>}>
              {!problems.length && <p>Tidak ada job bermasalah.</p>}
              {problems.slice(0, 3).map((job) => (
                <button className="row problem" key={job.job_id} onClick={() => props.go("aktivitas", true, job.job_id)}>
                  <Icon name="warning" />
                  <span className="grow">
                    <strong className="truncate">{filmName(job)}</strong>
                    <span className="help">{STATE_WORD[job.state]} · {TOOL_WORD[job.tool] ?? job.tool}</span>
                  </span>
                  <Icon name="next" size={13} />
                </button>
              ))}
            </Card>
            <Card title="Konfigurasi runtime">
              <div className="form">
                <h3>Worker render</h3>
                <div className="seg" role="group" aria-label="Jumlah worker render">
                  {[1, 2, 3, 4].map((n) => (
                    <button key={n} aria-pressed={Number(settings?.values.render_workers) === n}
                            disabled={workersBusy || locked || !settings} onClick={() => setWorkers(n)}>{n}</button>
                  ))}
                </div>
                <p className="help">{locked ? "Diatur variabel lingkungan" : "Langsung diterapkan. Lebih banyak worker memakai lebih banyak CPU."}</p>
                {workerError && <Notice tone="error">{workerError}</Notice>}
                <h3>Folder data</h3>
                <code>{status.data_dir}</code>
              </div>
            </Card>
          </div>
        </div>
      </>}
    </div>
  );
}
