import { Fragment, useState } from "react";
import { api, type Agent } from "../api";
import type { Daemon } from "../App";
import { Card, CopyBlock, StateView, useLoad, View } from "../ui";

function problemText(agent: Agent): string {
  if (agent.problem_kind === "url_mismatch") {
    return `Terdaftar ke ${agent.url}, padahal daemon mendengarkan di http://127.0.0.1:3196/mcp.`;
  }
  if (agent.problem_kind === "disabled") return "Terdaftar, tapi dinonaktifkan (enabled = false).";
  return `File konfigurasi tidak bisa dibaca: ${agent.problem ?? ""}`;
}

function howText(agent: Agent): string {
  if (agent.kind === "command") {
    return agent.registered
      ? "Daftarkan ulang dengan perintah ini di terminal:"
      : "Jalankan perintah ini di terminal (berlaku untuk semua project):";
  }
  return agent.registered ? "Ganti blok explainer-media yang ada dengan blok ini:" : "Tambahkan blok ini ke file konfigurasinya:";
}

function verdict(agent: Agent): { word: string; tone: "ok" | "warn" | "fail" } {
  if (!agent.installed) return { word: "Tidak terpasang", tone: "warn" };
  if (!agent.registered) return { word: "Belum terhubung", tone: "fail" };
  if (agent.problem) return { word: "Perlu diperbaiki", tone: "warn" };
  return { word: "Terhubung", tone: "ok" };
}

export default function Agents(props: { daemon: Daemon }) {
  const online = props.daemon.state === "online";
  const agents = useLoad(() => api.get<{ agents: Agent[] }>("/api/agents"), [online]);
  const [open, setOpen] = useState<string | null>(null);
  const list = agents.data?.agents ?? [];
  const connected = list.filter((a) => a.registered && !a.problem).length;

  return (
    <View title="Agen"
          lead="Agen memakai service ini lewat MCP. Halaman ini hanya membaca konfigurasi mereka; tidak ada yang diubah otomatis."
          actions={<button className="btn" onClick={agents.reload}>Periksa ulang</button>}>
      <Card title="Koneksi MCP" flush note={agents.data ? `${connected} dari ${list.length} terhubung` : undefined}
            foot={<>Alamat MCP: <span className="mono selectable">http://127.0.0.1:3196/mcp</span>. Setelah mengubah konfigurasi agen, buka sesi baru di agen itu.</>}>
        <StateView loading={agents.loading} error={agents.error} onRetry={agents.reload}
                   loadingText="Membaca konfigurasi agen..." empty={!list.length}
                   emptyTitle="Tidak ada agen yang dikenali" emptyText="Daemon tidak menemukan konfigurasi Claude, Codex, atau Grok di folder home.">
          <table className="table">
            <thead><tr><th className="shrink">Agen</th><th className="shrink">Status</th><th>File konfigurasi</th><th className="shrink" /></tr></thead>
            <tbody>
              {list.map((agent) => {
                const state = verdict(agent);
                const expanded = open === agent.id;
                return (
                  <Fragment key={agent.id}>
                    <tr>
                      <td className="shrink" style={{ fontWeight: 500 }}>{agent.name}</td>
                      <td className="shrink"><span className={`mark ${state.tone}`}>{state.word}</span></td>
                      <td style={{ maxWidth: 0 }}>
                        <div className="mono truncate selectable" title={agent.config}>{agent.config}</div>
                        {agent.problem && <div className="help" style={{ color: "var(--amber)" }}>{problemText(agent)}</div>}
                      </td>
                      <td className="shrink">
                        <button className="btn tiny" aria-expanded={expanded} onClick={() => setOpen(expanded ? null : agent.id)}>
                          {expanded ? "Tutup" : state.tone === "ok" ? "Lihat konfigurasi" : "Cara menghubungkan"}
                        </button>
                      </td>
                    </tr>
                    {expanded && (
                      <tr className="detail">
                        <td colSpan={4}>
                          <div className="form" style={{ padding: "4px 0" }}>
                            {!agent.installed && <p className="help">{agent.name} belum terpasang di komputer ini. Snippet ini bisa dipakai setelah terpasang.</p>}
                            <p className="help">{state.tone === "ok" ? "Blok konfigurasi yang direkomendasikan (URL-nya sudah cocok dengan yang terpasang):" : howText(agent)}</p>
                            <CopyBlock label={`Konfigurasi ${agent.name}`} text={agent.snippet} />
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </StateView>
      </Card>
    </View>
  );
}
