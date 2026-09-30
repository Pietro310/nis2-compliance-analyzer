type Tone = "success" | "warning" | "danger" | "neutral";

const MAP: Record<string, { label: string; tone: Tone }> = {
  ok: { label: "OK", tone: "success" },
  error: { label: "Errore", tone: "danger" },
  available: { label: "Disponibile", tone: "success" },
  not_installed: { label: "Non installato", tone: "danger" },
  unknown: { label: "Sconosciuto", tone: "neutral" },
  ready: { label: "Pronta", tone: "success" },
  not_configured: { label: "Non configurata", tone: "warning" },
  degraded: { label: "Degradato", tone: "warning" },
  down: { label: "Non operativo", tone: "danger" },
};

export function StatusBadge({ status }: { status: string }) {
  const { label, tone } = MAP[status] ?? { label: status, tone: "neutral" as Tone };
  return <span className={`badge badge--${tone}`}>{label}</span>;
}
