import type { ElementInput, RequirementElement } from "../../types/requirements";

export type EditableElement = ElementInput & { origin?: "ai" | "human"; grounded?: boolean };

export function toEditable(items: RequirementElement[]): EditableElement[] {
  return items.map((e) => ({ id: e.id, name: e.name, description: e.description, evidence_quote: e.evidence_quote,
    origin: e.origin, grounded: e.grounded }));
}

interface Props {
  title: string;
  items: EditableElement[];
  onChange: (items: EditableElement[]) => void;
  editing: boolean;
}

/** Elements list: origin (AI / human) and grounding are always visible (spec §17). */
export function ElementsEditor({ title, items, onChange, editing }: Props) {
  const set = (i: number, patch: Partial<EditableElement>) =>
    onChange(items.map((e, j) => (j === i ? { ...e, ...patch, origin: "human", grounded: undefined } : e)));
  return (
    <div className="elements">
      <h3>{title} <span className="muted">({items.length})</span></h3>
      {items.length === 0 && <p className="muted small">Nessun elemento.</p>}
      <ul>
        {items.map((e, i) => (
          <li key={e.id ?? `new-${i}`} className="element">
            <div className="element__meta">
              <span className={`tag ${e.origin === "ai" ? "tag--ai" : "tag--human"}`}>
                {e.origin === "ai" ? "proposto dall'AI" : "inserito/modificato da persona"}
              </span>
              {e.evidence_quote && e.grounded === true && <span className="tag">citazione verificata nel testo</span>}
              {e.evidence_quote && e.grounded === false && <span className="tag tag--warn">citazione non trovata nel testo</span>}
            </div>
            {editing ? (
              <div className="element__form">
                <input value={e.name} maxLength={120} placeholder="Nome elemento" onChange={(ev) => set(i, { name: ev.target.value })} />
                <input value={e.description} maxLength={600} placeholder="Cosa verificare nel documento"
                  onChange={(ev) => set(i, { description: ev.target.value })} />
                <input value={e.evidence_quote ?? ""} maxLength={800} placeholder="Citazione dal testo del requisito (opzionale)"
                  onChange={(ev) => set(i, { evidence_quote: ev.target.value || null })} />
                <button type="button" className="button button--small button--danger"
                  onClick={() => onChange(items.filter((_, j) => j !== i))}>Rimuovi</button>
              </div>
            ) : (
              <>
                <strong>{e.name}</strong>{e.description && <span className="muted"> — {e.description}</span>}
                {e.evidence_quote && <div className="quote">«{e.evidence_quote}»</div>}
              </>
            )}
          </li>
        ))}
      </ul>
      {editing && (
        <button type="button" className="button button--small"
          onClick={() => onChange([...items, { name: "", description: "", evidence_quote: null, origin: "human" }])}>
          Aggiungi elemento
        </button>
      )}
    </div>
  );
}
