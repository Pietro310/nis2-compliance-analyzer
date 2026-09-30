import type { Job } from "../../types/requirements";
import { formatDateTime } from "../../utils/format";
import { StatusBadge } from "../status/StatusBadge";

export function JobProgress({ job, onCancel }: { job: Job; onCancel?: () => void }) {
  const pct = job.total ? Math.round((job.done / job.total) * 100) : 0;
  const active = job.status === "QUEUED" || job.status === "RUNNING";
  return (
    <div className="job">
      <div className="job__row">
        <StatusBadge status={job.status} />
        <span>{job.done}/{job.total} requisiti{job.failed ? ` · ${job.failed} errori` : ""}</span>
        <span className="muted small">{job.message}</span>
        {active && onCancel && !job.cancel_requested && (
          <button className="button button--small" onClick={onCancel}>Annulla</button>
        )}
        {job.cancel_requested && active && <span className="muted small">annullamento richiesto…</span>}
        {!active && <span className="muted small">{formatDateTime(job.finished_at)}</span>}
      </div>
      <div className="progress"><div className="progress__bar" style={{ width: `${pct}%` }} /></div>
      {job.result.errors && job.result.errors.length > 0 && (
        <details className="small"><summary>Errori ({job.result.errors.length})</summary>
          <ul>{job.result.errors.map((e) => <li key={e}>{e}</li>)}</ul>
        </details>
      )}
    </div>
  );
}
