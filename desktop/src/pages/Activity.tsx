import { Fragment, useState } from "react";
import { api, type Job } from "../api";
import type { Daemon } from "../App";
import { Card, Notice, since, StateView, View } from "../ui";

const ACTIVE = new Set(["queued", "running", "stalled"]);
const PROBLEM = new Set(["failed", "partial", "stalled"]);
const STATE_WORD: Record<Job["state"], string> = {
  queued: "Antre",
  running: "Berjalan",
  stalled: "Macet",
  succeeded: "Selesai",
  partial: "Belum lengkap",
  failed: "Gagal",
  cancelled: "Dibatalkan",
};
const TOOL_WORD: Record<string, string> = {
  narrate: "Narasi",
  stills: "Still",
  check_layout: "Cek layout",
  render: "Render",
};
type Filter = "semua" | "berjalan" | "masalah";

export default function Activity(props: { daemon: Daemon; jobs: Job[]; onChange: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("semua");
  const jobs = props.jobs.filter((job) => job.tool !== "draft_timing");
  const counts = {
    semua: jobs.length,
    berjalan: jobs.filter((j) => ACTIVE.has(j.state)).length,
    masalah: jobs.filter((j) => PROBLEM.has(j.state)).length,
  };
  const shown = jobs
    .filter((j) => filter === "semua" || (filter === "berjalan" ? ACTIVE.has(j.state) : PROBLEM.has(j.state)))
    .sort((a, b) => Number(ACTIVE.has(b.state)) - Number(ACTIVE.has(a.state)));

  async function cancel(job: Job) {
    setBusy(job.job_id);
    setError(null);
    try {
      await api.post(`/api/jobs/${job.job_id}/cancel`);
      props.onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const lead = "Job yang dijalankan agen lewat MCP. Batalkan job yang macet; selebihnya agen yang mengatur.";
  if (props.daemon.state !== "online") {
    return (
      <View title="Aktivitas" lead={lead}>
        <StateView loading={props.daemon.state === "checking"} loadingText="Menghubungi daemon..."
                   error={props.daemon.state === "offline" ? new Error(props.daemon.reason) : null} />
      </View>
    );
  }

  const empty = {
    semua: ["Belum ada job", "Job muncul di sini saat agen memanggil narrate, stills, check_layout, atau render."],
    berjalan: ["Tidak ada job berjalan", "Narasi dan gambar punya antrean terpisah; job baru langsung muncul di sini."],
    masalah: ["Tidak ada job bermasalah", "Job gagal, belum lengkap, atau macet akan muncul di sini beserta pesan errornya."],
  }[filter];

  return (
    <View title="Aktivitas" lead={lead}>
      {error && <div style={{ marginBottom: 10 }}><Notice tone="error"><strong>Gagal membatalkan.</strong> {error}</Notice></div>}
      <div className="toolbar">
        <div className="seg" role="group" aria-label="Saring job">
          {(["semua", "berjalan", "masalah"] as Filter[]).map((f) => (
            <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {f === "semua" ? "Semua" : f === "berjalan" ? "Berjalan" : "Bermasalah"} ({counts[f]})
            </button>
          ))}
        </div>
        <span className="help">50 job terbaru dari daemon, diperbarui tiap 3 detik.</span>
      </div>
      <Card title="Job" flush>
        {shown.length === 0 ? (
          <div className="state-view"><h3>{empty[0]}</h3><p>{empty[1]}</p></div>
        ) : (
          <table className="table">
            <thead>
              <tr><th className="shrink">Job</th><th>Folder film</th><th className="shrink">Status</th><th className="shrink">Progres</th><th className="shrink">Diperbarui</th><th className="shrink" /></tr>
            </thead>
            <tbody>
              {shown.map((job) => {
                const film = job.work_dir?.split(/[\\/]/).pop() ?? "";
                const share = job.progress.total ? (job.progress.n / job.progress.total) * 100 : 0;
                const active = ACTIVE.has(job.state);
                const showError = job.last_error && job.state !== "succeeded";
                return (
                  <Fragment key={job.job_id}>
                    <tr>
                      <td className="shrink" style={{ fontWeight: 500 }}>{TOOL_WORD[job.tool] ?? job.tool}</td>
                      <td style={{ maxWidth: 0 }}><div className="truncate" title={job.work_dir ?? ""}>{film}</div></td>
                      <td className="shrink"><span className={`state-word ${job.state}`}>{STATE_WORD[job.state]}</span></td>
                      <td className="shrink">
                        {active && job.progress.total > 0 ? (
                          <div style={{ display: "grid", gap: 3 }}>
                            <div className="progress" aria-hidden="true"><span style={{ width: `${share}%` }} /></div>
                            <span className="mono help">{job.progress.n} / {job.progress.total}</span>
                          </div>
                        ) : <span className="help">{job.progress.total ? `${job.progress.n} / ${job.progress.total}` : ""}</span>}
                      </td>
                      <td className="shrink help">{since(job.updated_at ?? job.last_progress_at)}</td>
                      <td className="shrink">
                        {active && <button className="btn tiny" onClick={() => cancel(job)} disabled={busy === job.job_id}>Batalkan</button>}
                      </td>
                    </tr>
                    {showError && (
                      <tr className="detail">
                        <td />
                        <td colSpan={5}><div className="mono help selectable" style={{ wordBreak: "break-word" }}>{job.last_error}</div></td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </View>
  );
}
