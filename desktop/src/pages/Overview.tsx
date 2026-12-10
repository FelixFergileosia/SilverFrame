import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { api, inTauri, type Agent, type Doctor, type Job, type Provider, type Settings } from "../api";
import type { Daemon, PageId } from "../App";
import { Card, CopyBlock, Notice, StateView, uptime, useLoad, View } from "../ui";

const ACTIVE = new Set(["queued", "running", "stalled"]);
const LEAD = "Keadaan service yang dipakai agen untuk membuat video. Isi dan gaya video tetap diputuskan agen dan skill-nya.";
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
    <div style={{ maxWidth: 640 }}>
      <Card title="Daemon belum berjalan" note="Agen tidak bisa memakai narasi, still, atau render sampai daemon hidup.">
        {inTauri ? (
          <div className="form">
            <label className="field">
              <span>Lokasi explainer-media.exe (kosongkan untuk mencari di PATH)</span>
              <input className="input mono" value={path} onChange={(e) => setPath(e.target.value)}
                     placeholder="C:\path\to\.venv\Scripts\explainer-media.exe" />
            </label>
            <div>
              <button className="btn primary" onClick={start} disabled={busy}>{busy ? "Menyalakan..." : "Nyalakan daemon"}</button>
            </div>
            {message && <Notice tone={message.tone}>{message.text}</Notice>}
          </div>
        ) : (
          <div className="form">
            <p className="help">Jalankan perintah ini di terminal:</p>
            <CopyBlock label="Perintah menyalakan daemon" text="explainer-media serve" />
          </div>
        )}
        <p className="help" style={{ marginTop: 10 }}>Detail: <span className="mono">{props.reason}</span></p>
      </Card>
    </div>
  );
}

export default function Overview(props: { daemon: Daemon; jobs: Job[]; go: (page: PageId) => void; onStarted: () => void }) {
  const online = props.daemon.state === "online";
  const summary = useLoad(async () => {
    if (!online) return null;
    const [providers, settings, agents] = await Promise.all([
      api.get<{ active: string; providers: Provider[] }>("/api/providers"),
      api.get<Settings>("/api/settings"),
      api.get<{ agents: Agent[] }>("/api/agents"),
    ]);
    return { providers, settings, agents: agents.agents };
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

  async function setWorkers(value: number) {
    setWorkersBusy(true);
    try {
      const updated = await api.put<Settings>("/api/settings", { render_workers: value });
      summary.setData(summary.data ? { ...summary.data, settings: updated } : summary.data);
    } finally {
      setWorkersBusy(false);
    }
  }

  if (props.daemon.state === "checking") {
    return <View title="Ringkasan" lead={LEAD}><StateView loading loadingText="Menghubungi daemon di 127.0.0.1:3196..." /></View>;
  }
  if (props.daemon.state === "offline") {
    return <View title="Ringkasan" lead={LEAD}><Offline reason={props.daemon.reason} onStarted={props.onStarted} /></View>;
  }

  const status = props.daemon.status;
  const active = props.jobs.filter((job) => ACTIVE.has(job.state)).length;
  const data = summary.data;
  const values = data?.settings.values;
  const narration = values
    ? values.tts_provider === "elevenlabs"
      ? `ElevenLabs, ${values.elevenlabs_voice_name || values.elevenlabs_voice || "suara belum dipilih"}`
      : `Microsoft, ${values.default_voice}`
    : "";
  const connected = data ? data.agents.filter((a) => a.registered && !a.problem).length : 0;
  const workers = Number(values?.render_workers ?? 2);
  const workersLocked = data?.settings.locked.includes("render_workers");
  const failing = doctor?.checks.filter((c) => c.status !== "ok").length ?? 0;

  return (
    <View title="Ringkasan" lead={LEAD}>
      <div className="cols even">
        <div className="stack">
          <Card title="Daemon" note={<><span className="dot on" /> berjalan</>}>
            <div className="kv" style={{ margin: "-10px -12px" }}>
              <div className="k">Versi</div><div className="v mono">v{status.version}</div>
              <div className="k">MCP</div><div className="v mono selectable">http://127.0.0.1:3196/mcp</div>
              <div className="k">Aktif</div><div className="v">{uptime(status.uptime_secs)}</div>
              <div className="k">Folder data</div><div className="v mono truncate selectable" title={status.data_dir}>{status.data_dir}</div>
              <div className="k">Worker render</div>
              <div className="v">
                <div className="seg" role="group" aria-label="Jumlah worker render">
                  {[1, 2, 3, 4].map((n) => (
                    <button key={n} aria-pressed={workers === n} disabled={workersBusy || workersLocked || !data}
                            onClick={() => setWorkers(n)}>{n}</button>
                  ))}
                </div>
                <span className="help">{workersLocked ? "Diatur variabel lingkungan" : "Lebih banyak = render cepat, laptop panas"}</span>
              </div>
            </div>
          </Card>

          <Card title="Yang dipakai agen saat ini" flush>
            <StateView loading={summary.loading} error={summary.error} onRetry={summary.reload} loadingText="Memuat pengaturan...">
              {data && (
                <table className="table">
                  <tbody>
                    <tr className="link" onClick={() => props.go("narasi")}>
                      <td className="shrink help">Narasi</td>
                      <td className="truncate" style={{ maxWidth: 0 }}>{narration}</td>
                      <td className="shrink go"><button className="btn tiny quiet" onClick={() => props.go("narasi")}>Ubah penyedia</button></td>
                    </tr>
                    <tr className="link" onClick={() => props.go("agen")}>
                      <td className="shrink help">Agen</td>
                      <td>{connected} dari {data.agents.length} agen terhubung</td>
                      <td className="shrink go"><button className="btn tiny quiet" onClick={() => props.go("agen")}>Lihat koneksi</button></td>
                    </tr>
                    <tr className="link" onClick={() => props.go("aktivitas")}>
                      <td className="shrink help">Aktivitas</td>
                      <td>{active ? `${active} job sedang berjalan` : "Tidak ada job berjalan"}</td>
                      <td className="shrink go"><button className="btn tiny quiet" onClick={() => props.go("aktivitas")}>Buka aktivitas</button></td>
                    </tr>
                  </tbody>
                </table>
              )}
            </StateView>
          </Card>
        </div>

        <Card title="Pemeriksaan lingkungan" flush
              note={doctor ? (failing ? `${failing} perlu perhatian` : "semua OK") : undefined}
              tools={<button className="btn tiny" onClick={runDoctor} disabled={checking}>{checking ? "Memeriksa..." : "Periksa ulang"}</button>}>
          {doctorError && <div style={{ padding: 10 }}><Notice tone="error"><strong>Pemeriksaan gagal.</strong> {doctorError}</Notice></div>}
          {!doctor && !doctorError && <StateView loading loadingText="Memeriksa edge-tts, ffmpeg, Chromium, font, dan folder data..." />}
          {doctor && (
            <table className="table">
              <thead><tr><th className="shrink">Status</th><th className="shrink">Komponen</th><th>Detail</th></tr></thead>
              <tbody>
                {doctor.checks.map((check) => (
                  <tr key={check.name}>
                    <td className="shrink"><span className={`mark ${check.status}`}>{check.status === "ok" ? "OK" : check.status === "warn" ? "CEK" : "GAGAL"}</span></td>
                    <td className="shrink">{check.name}</td>
                    <td style={{ maxWidth: 0 }}>
                      <div className="mono truncate selectable" title={check.detail}>{check.detail}</div>
                      {check.fix && <div className="help">Perbaikan: <code className="selectable">{check.fix}</code></div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>
    </View>
  );
}
