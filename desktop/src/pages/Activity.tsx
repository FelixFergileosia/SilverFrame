import { useState } from "react";
import { api, type Job } from "../api";
import type { Daemon } from "../App";
import { Icon } from "../icons";
import { ACTIVE, PROBLEM, STATE_WORD, TOOL_WORD, filmName } from "../jobs";
import { Card, Drawer, Notice, since, StateView } from "../ui";

const filters = [
  { id: "all", label: "All", icon: "queue" },
  { id: "running", label: "Running", icon: "clock" },
  { id: "problems", label: "Problems", icon: "warning" },
] as const;

function JobProgress({ job }: { job: Job }) {
  const { n, total } = job.progress;
  return total > 0 ? (
    <div className="job-progress">
      <progress value={n} max={total} aria-label="Job progress" />
      <span className="mono"><strong>{n}</strong> / {total}</span>
    </div>
  ) : <span className="help">Not available yet</span>;
}

export default function Activity(props: {
  daemon: Daemon;
  jobs: Job[];
  onChange: () => Promise<void>;
  initial: { problems: boolean; jobId?: string };
}) {
  const [selectedId, select] = useState(props.initial.jobId);
  const [refreshing, setRefreshing] = useState(false);
  const [filter, setFilter] = useState<typeof filters[number]["id"]>(props.initial.problems ? "problems" : "all");
  const { jobs } = props;
  const selected = jobs.find((job) => job.job_id === selectedId);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const counts = {
    all: jobs.length,
    running: jobs.filter((j) => ACTIVE.has(j.state)).length,
    problems: jobs.filter((j) => PROBLEM.has(j.state)).length,
  };
  const shown = jobs
    .filter((j) => filter === "all" || (filter === "running" ? ACTIVE.has(j.state) : PROBLEM.has(j.state)))
    .sort((a, b) => Number(ACTIVE.has(b.state)) - Number(ACTIVE.has(a.state)));

  async function cancel(job: Job) {
    setBusy(job.job_id);
    setError(null);
    try {
      await api.post(`/api/jobs/${job.job_id}/cancel`);
      await props.onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  }

  if (props.daemon.state !== "online") {
    return <StateView loading={props.daemon.state === "checking"} loadingText="Contacting the daemon..."
                      error={props.daemon.state === "offline" ? new Error(props.daemon.reason) : null} onRetry={props.onChange} />;
  }

  const empty = {
    all: ["No jobs yet", "Jobs show up here when an agent calls narrate, stills, check_layout, or render."],
    running: ["No running jobs", "Narration and images have separate queues; new jobs show up here right away."],
    problems: ["No jobs with problems", "Failed, incomplete, or stalled jobs show up here with their error message."],
  }[filter];

  const failure = error && <Notice tone="error"><strong>Could not cancel.</strong> {error}</Notice>;
  return (
    <div className="stack">
      <div className="three filters" role="group" aria-label="Filter jobs">
        {filters.map(({ id, label, icon }) => (
          <button key={id} className="row" aria-pressed={filter === id} onClick={() => setFilter(id)}>
            <Icon name={icon} /><strong className="grow">{counts[id]}</strong>{label}
          </button>
        ))}
      </div>
      {!selected && failure}
      <Card title="Recent jobs" note="Up to 50 jobs · refreshed every 3 seconds"
            tools={<button className="btn" disabled={refreshing} onClick={async () => {
              setRefreshing(true);
              try { await props.onChange(); } finally { setRefreshing(false); }
            }}><Icon name="refresh" />{refreshing ? "Loading…" : "Reload"}</button>}>
        <StateView loadingText="" empty={!shown.length} emptyTitle={empty[0]} emptyText={empty[1]}>
          <table>
            <thead><tr><th>Film folder / Job</th><th>Status</th><th>Progress</th><th>Updated</th><th>Action</th></tr></thead>
            <tbody>
              {shown.map((job) => (
                <tr key={job.job_id}>
                  <td>
                    <button className="job-name" onClick={() => { setError(null); select(job.job_id); }} aria-haspopup="dialog">
                      <strong>{filmName(job)} <Icon name="next" size={12} /></strong>
                      <span className="help">{TOOL_WORD[job.tool] ?? job.tool}</span>
                      {job.last_error && job.state !== "succeeded" && <span className="excerpt">{job.last_error}</span>}
                    </button>
                  </td>
                  <td><span className={"badge " + job.state}>{STATE_WORD[job.state]}</span></td>
                  <td><JobProgress job={job} /></td>
                  <td className="help">{since(job.updated_at ?? job.last_progress_at)}</td>
                  <td>{ACTIVE.has(job.state) ? (
                    <button className="btn" disabled={!!busy} onClick={() => cancel(job)}>
                      {busy === job.job_id ? "Waiting…" : "Cancel"}
                    </button>
                  ) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </StateView>
      </Card>
      {selected && (
        <Drawer label={"Job details · #" + selected.job_id.slice(0, 10)} title={filmName(selected)} onClose={() => { select(undefined); setError(null); }}>
          <span className={"badge " + selected.state}>{STATE_WORD[selected.state]}</span>
          <p>{TOOL_WORD[selected.tool] ?? selected.tool} · {since(selected.updated_at ?? selected.last_progress_at)}</p>
          <pre>{selected.work_dir || selected.job_id}</pre>
          <h2>Job progress</h2>
          <JobProgress job={selected} />
          {selected.last_error && selected.state !== "succeeded" && <Notice tone="error">{selected.last_error}</Notice>}
          {failure}
          {ACTIVE.has(selected.state) && (
            <button className="btn danger" disabled={!!busy} onClick={() => cancel(selected)}>
              {busy ? "Cancelling…" : "Cancel job"}
            </button>
          )}
        </Drawer>
      )}
    </div>
  );
}
