import type { AuthorityLevel, EntityType, SourceMetadataInput, SourceType } from "../../types/knowledge";
import { AUTHORITY_HELP, AUTHORITY_LABELS, ENTITY_LABELS, SOURCE_TYPE_LABELS } from "../../utils/labels";
import { splitList } from "../../utils/format";
import { Field } from "../common/Field";

interface Props {
  value: SourceMetadataInput;
  onChange: (v: SourceMetadataInput) => void;
}

/** Controlled fields for source-level metadata (shared by "Aggiungi fonte" and "Modifica"). */
export function SourceMetadataFields({ value, onChange }: Props) {
  const set = <K extends keyof SourceMetadataInput>(k: K, v: SourceMetadataInput[K]) => onChange({ ...value, [k]: v });
  const toggleEntity = (e: EntityType) =>
    set("entity_types", value.entity_types.includes(e) ? value.entity_types.filter((x) => x !== e)
      : [...value.entity_types, e]);

  return (
    <div className="form-grid">
      <Field label="Titolo *" wide>
        <input required minLength={3} maxLength={300} value={value.title} onChange={(e) => set("title", e.target.value)} />
      </Field>
      <Field label="Emittente">
        <input maxLength={120} value={value.issuer ?? ""} placeholder="es. ACN"
          onChange={(e) => set("issuer", e.target.value || null)} />
      </Field>
      <Field label="Tipo di fonte *">
        <select value={value.source_type} onChange={(e) => set("source_type", e.target.value as SourceType)}>
          {Object.entries(SOURCE_TYPE_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </Field>
      <Field label="Tipologia documento *" hint="minuscole e underscore, es. security_measures, guideline">
        <input required pattern="[a-z0-9_]{2,60}" value={value.document_type}
          onChange={(e) => set("document_type", e.target.value)} />
      </Field>
      <Field label="Autorevolezza *" hint={AUTHORITY_HELP[value.authority_level]}>
        <select value={value.authority_level} onChange={(e) => set("authority_level", e.target.value as AuthorityLevel)}>
          {Object.entries(AUTHORITY_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </Field>
      <Field label="Applicabilità" hint="Nessuna selezione = si applica a tutti i soggetti">
        <div className="checks">
          {(Object.keys(ENTITY_LABELS) as EntityType[]).map((e) => (
            <label key={e} className="check">
              <input type="checkbox" checked={value.entity_types.includes(e)} onChange={() => toggleEntity(e)} />
              {ENTITY_LABELS[e]}
            </label>
          ))}
        </div>
      </Field>
      <Field label="Settori" hint="separati da virgola; vuoto = tutti">
        <input defaultValue={value.sectors.join(", ")} onBlur={(e) => set("sectors", splitList(e.target.value))} />
      </Field>
      <Field label="Tag" hint="separati da virgola">
        <input defaultValue={value.tags.join(", ")} onBlur={(e) => set("tags", splitList(e.target.value))} />
      </Field>
      <Field label="Esclusioni dall'indicizzazione" hint="nomi di fogli o sezioni di primo livello, separati da virgola">
        <input defaultValue={value.index_exclusions.join(", ")}
          onBlur={(e) => set("index_exclusions", splitList(e.target.value))} />
      </Field>
      {value.authority_level === "internal" && (
        <Field label="Validazione" hint="Le fonti interne sono usate come riferimento solo dopo validazione umana">
          <label className="check">
            <input type="checkbox" checked={value.human_validated}
              onChange={(e) => set("human_validated", e.target.checked)} />
            Contenuto verificato e validato
          </label>
        </Field>
      )}
      <Field label="Descrizione" wide>
        <textarea rows={2} maxLength={4000} value={value.description ?? ""}
          onChange={(e) => set("description", e.target.value || null)} />
      </Field>
    </div>
  );
}
