import type { VersionMetadataInput } from "../../types/knowledge";
import { Field } from "../common/Field";

export function VersionFields({ value, onChange }: { value: VersionMetadataInput;
  onChange: (v: VersionMetadataInput) => void }) {
  const set = <K extends keyof VersionMetadataInput>(k: K, v: VersionMetadataInput[K]) => onChange({ ...value, [k]: v });
  return (
    <div className="form-grid">
      <Field label="Versione *" hint="come indicata nel documento, es. 2.1 oppure 2025-12-18">
        <input required maxLength={40} value={value.version} onChange={(e) => set("version", e.target.value)} />
      </Field>
      <Field label="Data di pubblicazione" hint="AAAA, AAAA-MM o AAAA-MM-GG (solo ciò che è noto)">
        <input pattern="\d{4}(-\d{2}(-\d{2})?)?" placeholder="2026-04" value={value.publication_date ?? ""}
          onChange={(e) => set("publication_date", e.target.value || null)} />
      </Field>
      <Field label="In vigore dal">
        <input type="date" value={value.effective_date ?? ""} onChange={(e) => set("effective_date", e.target.value || null)} />
      </Field>
      <Field label="Scadenza">
        <input type="date" value={value.expiration_date ?? ""}
          onChange={(e) => set("expiration_date", e.target.value || null)} />
      </Field>
      <Field label="Note sulla versione" wide>
        <input maxLength={2000} value={value.notes ?? ""} onChange={(e) => set("notes", e.target.value || null)} />
      </Field>
    </div>
  );
}
