import type { AnalysisDetail } from "../../types/analysis";
import { STAGE_LABELS } from "../../utils/labels";

const STAGES = ["parsing", "chunking", "classification", "candidates"];

/** Step list of the preparation pipeline (spec §37: progress indicators, polling). */
export function AnalysisProgress({ analysis }: { analysis: AnalysisDetail }) {
  if (analysis.analysis_requested_at) {
    const p = analysis.summary.progress;
    const pct = p && p.total ? Math.round((p.done / p.total) * 100) : 0;
    return (
      <div className="job">
        <div className="job__row">
          <strong>{p ? `${p.done}/${p.total} requisiti analizzati` : "In coda"}</strong>
          {p && p.failed > 0 && <span className="muted small">{p.failed} non riusciti</span>}
        </div>
        <div className="progress"><div className="progress__bar" style={{ width: `${pct}%` }} /></div>
        <p className="muted small">{analysis.progress_message} Circa 30–90 secondi per requisito sul Mac mini
          (un'inferenza alla volta).</p>
      </div>
    );
  }
  const current = analysis.status === "QUEUED" ? -1 : STAGES.indexOf(analysis.stage ?? "");
  return (
    <div className="job">
      <ol className="steps">
        {STAGES.map((s, i) => {
          const state = i < current ? "done" : i === current ? "current" : "todo";
          const ms = analysis.step_durations_ms[s];
          return (
            <li key={s} className={`steps__item steps__item--${state}`}>
              {STAGE_LABELS[s]}{ms != null && <span className="muted small"> · {(ms / 1000).toFixed(1)} s</span>}
            </li>
          );
        })}
      </ol>
      <div className="progress"><div className="progress__bar progress__bar--indeterminate" /></div>
      <p className="muted small">{analysis.progress_message}
        {analysis.stage === "classification" && " Un'inferenza alla volta: circa 10–40 secondi per documento sul Mac mini."}</p>
    </div>
  );
}
