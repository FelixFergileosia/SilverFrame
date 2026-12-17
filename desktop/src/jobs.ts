import type { Job } from "./api";

export const ACTIVE = new Set(["queued", "running", "stalled"]);
export const PROBLEM = new Set(["failed", "partial", "stalled"]);
export const STATE_WORD: Record<Job["state"], string> = {
  queued: "Queued",
  running: "Running",
  stalled: "Stalled",
  succeeded: "Done",
  partial: "Incomplete",
  failed: "Failed",
  cancelled: "Cancelled",
};
export const TOOL_WORD: Record<string, string> = {
  narrate: "Narration",
  stills: "Stills",
  check_layout: "Layout check",
  render: "Render",
};

export function filmName(job: Job) {
  return job.work_dir?.split(/[\\/]/).pop() || job.job_id;
}
