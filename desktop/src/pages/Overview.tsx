import { useEffect, useState } from "react";
import { api, inTauri, MCP_URL, type Agent, type Doctor, type Job, type Settings } from "../api";
import type { Daemon, PageId } from "../App";
import { Card, CopyBlock, CopyButton, Notice, uptime, StateView, useLoad } from "../ui";
import { Icon } from "../icons";
import { ACTIVE, PROBLEM, STATE_WORD, TOOL_WORD, filmName } from "../jobs";

let doctorOnce: Doctor | null = null; // one environment check per app session; it starts Chromium

/** The launcher's Run button starts the daemon; this card explains why it is still not answering. */
function Offline(props: { reason: string; onRetry: () => void; onLauncher: () => void }) {
  return (
    <Card title="Daemon unavailable" note="SilverFrame starts the daemon when you press Run SilverFrame in the launcher.">
      {inTauri ? (
        <div className="form">
          <p className="help">
            If the daemon stopped or failed while starting, go back to the launcher and press Run SilverFrame again.
            Startup errors are written to <span className="mono">daemon.err.log</span> in the explainer-media data folder.
          </p>
          <div className="row">
            <button className="btn" onClick={props.onRetry}><Icon name="refresh" />Check connection</button>
            <button className="btn" onClick={props.onLauncher}><Icon name="home" />Back to launcher</button>
          </div>
        </div>
      ) : (
        <div className="form">
          <p className="help">Run this command in a terminal:</p>
          <CopyBlock label="Command that starts the daemon" text="explainer-media serve" action="Copy command" />
        </div>
      )}
      <p className="help" style={{ marginTop: 10 }}>Details: <span className="mono">{props.reason}</span></p>
    </Card>
  );
}

export default function Overview(props: {
  daemon: Daemon;
  jobs: Job[];
  go: (page: PageId, problems?: boolean, jobId?: string) => void;
  onRetry: () => void;
  onLauncher: () => void;
}) {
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

  const status = props.daemon.state === "online" ? props.daemon.status : null;
  const settings = summary.data?.settings;
  const agents = summary.data?.agents ?? [];
  const connected = agents.filter((agent) => agent.registered && !agent.problem).length;
  const active = props.jobs.filter((job) => ACTIVE.has(job.state));
  const problems = props.jobs.filter((job) => PROBLEM.has(job.state));
  const eleven = settings?.values.tts_provider === "elevenlabs";
  const voice = eleven
    ? settings?.values.elevenlabs_voice_name || settings?.values.elevenlabs_voice || "Choose a voice"
    : String(settings?.values.default_voice ?? "").split("-").slice(2).join("-");
  const locked = settings?.locked.includes("render_workers");
  const ready = doctor?.checks.filter((check) => check.status === "ok").length;
  const shortcuts = [
    { page: "narration", title: "Active narration", icon: "voice", value: eleven ? "ElevenLabs" : "Microsoft", detail: voice },
    { page: "agents", title: "Registered agents", icon: "link", value: connected + " / " + agents.length, detail: "MCP configuration matches" },
    { page: "activity", title: "Active jobs", icon: "film", value: active.length, detail: problems.length + (problems.length === 1 ? " job needs" : " jobs need") + " attention" },
  ] as const;

  return (
    <div className="stack">
      <section className={online ? "hero" : "hero offline"}>
        <div className="row">
          <span className="server-icon"><Icon name="server" size={24} /></span>
          <div>
            <div className="eyebrow">Local daemon</div>
            <h2>{online ? "Daemon running" : "Daemon offline"}</h2>
            <p>{online ? "The service is ready for agent requests over MCP." : "The service cannot take narration or render requests yet."}</p>
          </div>
        </div>
        <div className="facts">
          <div>
            <h3>MCP endpoint</h3>
            <div className="row"><code>{MCP_URL}</code><CopyButton text={MCP_URL} /></div>
          </div>
          <div><h3>Version</h3><strong>{status ? "v" + status.version : "—"}</strong></div>
          <div><h3>Uptime</h3><strong>{status ? uptime(status.uptime_secs) : "—"}</strong></div>
        </div>
      </section>
      {props.daemon.state === "offline" && <Offline reason={props.daemon.reason} onRetry={props.onRetry} onLauncher={props.onLauncher} />}
      {status && <>
        <StateView loading={summary.loading} error={summary.error} onRetry={summary.reload} loadingText="Loading settings…">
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
          <Card title="Environment check" note="Doctor · dependencies and render readiness"
                tools={<button className="btn" onClick={runDoctor} disabled={checking}>
                  <Icon name="refresh" />{checking ? "Checking…" : "Check again"}
                </button>}>
            {doctorError && <Notice tone="error">The check failed. {doctorError}</Notice>}
            {doctor && !doctorError && <>
              <span className={doctor.checks.length === ready ? "badge ok" : "badge warn"}>
                {ready} / {doctor.checks.length} ready
              </span>
              <div className="checks">
                {doctor.checks.map((check) => (
                  <div className="check-row" key={check.name}>
                    <span className={"badge " + check.status}>
                      {check.status === "ok" ? "OK" : check.status === "warn" ? "Check" : "Failed"}
                    </span>
                    <strong>{check.name}</strong>
                    <div>
                      <div className="mono truncate" title={check.detail}>{check.detail}</div>
                      {check.fix && <p className="help">Fix · {check.fix}</p>}
                    </div>
                  </div>
                ))}
              </div>
            </>}
          </Card>
          <div className="stack">
            <Card title="Needs attention" tools={<button className="link" onClick={() => props.go("activity", true)}>View all →</button>}>
              {!problems.length && <p>No jobs have problems.</p>}
              {problems.slice(0, 3).map((job) => (
                <button className="row problem" key={job.job_id} onClick={() => props.go("activity", true, job.job_id)}>
                  <Icon name="warning" />
                  <span className="grow">
                    <strong className="truncate">{filmName(job)}</strong>
                    <span className="help">{STATE_WORD[job.state]} · {TOOL_WORD[job.tool] ?? job.tool}</span>
                  </span>
                  <Icon name="next" size={13} />
                </button>
              ))}
            </Card>
            <Card title="Runtime configuration">
              <div className="form">
                <h3>Render workers</h3>
                <div className="seg" role="group" aria-label="Number of render workers">
                  {[1, 2, 3, 4].map((n) => (
                    <button key={n} aria-pressed={Number(settings?.values.render_workers) === n}
                            disabled={workersBusy || locked || !settings} onClick={() => setWorkers(n)}>{n}</button>
                  ))}
                </div>
                <p className="help">{locked ? "Set by an environment variable" : "Applies immediately. More workers use more CPU."}</p>
                {workerError && <Notice tone="error">{workerError}</Notice>}
                <h3>Data folder</h3>
                <code>{status.data_dir}</code>
              </div>
            </Card>
          </div>
        </div>
      </>}
    </div>
  );
}
