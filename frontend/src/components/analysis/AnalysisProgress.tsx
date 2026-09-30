import type { AnalysisDetail } from "../../types/analysis";
import { STAGE_LABELS } from "../../utils/labels";

const STAGES = ["parsing", "chunking", "classification", "candidates"];

/** Step list of the preparation pipeline (spec §37: progress indicators, polling). */
export function AnalysisProgress({ analysis }: { analysis: AnalysisDetail }) {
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
