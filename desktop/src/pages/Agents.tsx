import { useState } from "react";
import { api, MCP_URL, type Agent } from "../api";
import type { Daemon } from "../App";
import { Card, CopyBlock, CopyButton, Drawer, StateView, useLoad } from "../ui";
import { Icon } from "../icons";

function problemText(agent: Agent): string {
  if (agent.problem_kind === "url_mismatch") {
    return `Terdaftar ke ${agent.url}, padahal daemon mendengarkan di ${MCP_URL}.`;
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
  if (agent.problem) return { word: "Perlu diperbaiki", tone: "warn" };
  if (!agent.registered) return { word: "Belum terhubung", tone: "fail" };
  return { word: "Terhubung", tone: "ok" };
}

export default function Agents(props: { daemon: Daemon }) {
  const online = props.daemon.state === "online";
  const agents = useLoad(() => api.get<{ agents: Agent[] }>("/api/agents"), [online]);
  const [open, setOpen] = useState<string | null>(null);
  const list = agents.data?.agents ?? [];
  const connected = list.filter((a) => a.registered && !a.problem).length;

  const selected = list.find((agent) => agent.id === open);

  return (
    <div className="stack">
      <div className="row">
        <div className="grow">
          {agents.data && !agents.error && (
            <span className={"badge " + (connected === list.length && connected ? "ok" : "warn")}>
              {connected} dari {list.length} terhubung
            </span>
          )}
          <p className="help">Panel hanya membaca konfigurasi lokal agen.</p>
        </div>
        <button className="btn" onClick={agents.reload} disabled={agents.loading}>
          <Icon name="refresh" />Periksa ulang
        </button>
      </div>
      <Card title="Endpoint MCP" note="Gunakan endpoint ini pada konfigurasi agen." tools={<CopyButton text={MCP_URL} />}>
        <pre>{MCP_URL}</pre>
      </Card>
      <Card title="Agen yang dikenali" note="Status menunjukkan kecocokan konfigurasi dengan endpoint lokal.">
        <StateView loading={agents.loading} error={agents.error} onRetry={agents.reload}
                   loadingText="Membaca konfigurasi agen..." empty={!list.length}
                   emptyTitle="Tidak ada agen yang dikenali" emptyText="Periksa instalasi Claude Code, Codex, atau Grok.">
          <div className="list">
            {list.map((agent) => {
              const status = verdict(agent);
              return (
                <button key={agent.id} className="row agent" onClick={() => setOpen(agent.id)} aria-haspopup="dialog">
                  <span className={"avatar " + agent.id}>{agent.id === "codex" ? "X" : agent.name[0]}</span>
                  <span className="grow">
                    <strong>{agent.name}</strong>
                    <span className="mono truncate">{agent.config}</span>
                    <span className="help truncate">{description(agent)}</span>
                  </span>
                  <span className={"badge " + status.tone}>{status.word}</span>
                  <span className="link">{status.tone === "ok" ? "Lihat konfigurasi" : "Cara menghubungkan"}</span>
                  <Icon name="next" size={13} />
                </button>
              );
            })}
          </div>
        </StateView>
      </Card>
      {selected && (
        <Drawer label="Konfigurasi MCP" title={selected.name} onClose={() => setOpen(null)}>
          <span className={"badge " + verdict(selected).tone}>{verdict(selected).word}</span>
          <p>{description(selected)}</p>
          <h3>File konfigurasi</h3>
          <pre>{selected.config}</pre>
          <h2>{selected.kind === "command" ? "Perintah terminal" : "Blok konfigurasi TOML"}</h2>
          <p>{verdict(selected).tone === "ok" ? "Konfigurasi yang direkomendasikan" : howText(selected)}</p>
          <CopyBlock text={selected.snippet} label={"Konfigurasi " + selected.name} />
          <div className="notice">Setelah mengubah konfigurasi secara manual, buka sesi baru di agen.</div>
        </Drawer>
      )}
    </div>
  );
}

function description(agent: Agent) {
  if (agent.problem) return problemText(agent);
  if (!agent.installed) return agent.name + " belum terpasang di komputer ini.";
  return agent.registered ? "Endpoint MCP sesuai dengan konfigurasi daemon." : "Endpoint MCP belum didaftarkan.";
}
