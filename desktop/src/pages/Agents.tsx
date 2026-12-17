import { useState } from "react";
import { api, MCP_URL, type Agent } from "../api";
import type { Daemon } from "../App";
import { Card, CopyBlock, CopyButton, Drawer, StateView, useLoad } from "../ui";
import { Icon } from "../icons";

function problemText(agent: Agent): string {
  if (agent.problem_kind === "url_mismatch") {
    return `Registered to ${agent.url}, but the daemon listens on ${MCP_URL}.`;
  }
  if (agent.problem_kind === "disabled") return "Registered, but disabled (enabled = false).";
  return `The configuration file cannot be read: ${agent.problem ?? ""}`;
}

function howText(agent: Agent): string {
  if (agent.kind === "command") {
    return agent.registered
      ? "Register it again with this terminal command:"
      : "Run this command in a terminal (applies to every project):";
  }
  return agent.registered ? "Replace the existing explainer-media block with this one:" : "Add this block to its configuration file:";
}

function verdict(agent: Agent): { word: string; tone: "ok" | "warn" | "fail" } {
  if (!agent.installed) return { word: "Not installed", tone: "warn" };
  if (agent.problem) return { word: "Needs a fix", tone: "warn" };
  if (!agent.registered) return { word: "Not connected", tone: "fail" };
  return { word: "Connected", tone: "ok" };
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
              {connected} of {list.length} connected
            </span>
          )}
          <p className="help">The panel only reads the agents' local configuration.</p>
        </div>
        <button className="btn" onClick={agents.reload} disabled={agents.loading}>
          <Icon name="refresh" />Check again
        </button>
      </div>
      <Card title="MCP endpoint" note="Use this endpoint in the agent configuration." tools={<CopyButton text={MCP_URL} />}>
        <pre>{MCP_URL}</pre>
      </Card>
      <Card title="Detected agents" note="Status shows whether each configuration matches the local endpoint.">
        <StateView loading={agents.loading} error={agents.error} onRetry={agents.reload}
                   loadingText="Reading agent configuration..." empty={!list.length}
                   emptyTitle="No agents detected" emptyText="Check the Claude Code, Codex, or Grok installation.">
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
                  <span className="link">{status.tone === "ok" ? "View configuration" : "How to connect"}</span>
                  <Icon name="next" size={13} />
                </button>
              );
            })}
          </div>
        </StateView>
      </Card>
      {selected && (
        <Drawer label="MCP configuration" title={selected.name} onClose={() => setOpen(null)}>
          <span className={"badge " + verdict(selected).tone}>{verdict(selected).word}</span>
          <p>{description(selected)}</p>
          <h3>Configuration file</h3>
          <pre>{selected.config}</pre>
          <h2>{selected.kind === "command" ? "Terminal command" : "TOML configuration block"}</h2>
          <p>{verdict(selected).tone === "ok" ? "Recommended configuration" : howText(selected)}</p>
          <CopyBlock text={selected.snippet} label={selected.name + " configuration"} />
          <div className="notice">After editing the configuration by hand, start a new session in the agent.</div>
        </Drawer>
      )}
    </div>
  );
}

function description(agent: Agent) {
  if (agent.problem) return problemText(agent);
  if (!agent.installed) return agent.name + " is not installed on this computer.";
  return agent.registered ? "The MCP endpoint matches the daemon configuration." : "The MCP endpoint is not registered yet.";
}
