import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Field } from "../components/common/Field";
import { FileDropzone } from "../components/kb/FileDropzone";
import { SourceMetadataFields } from "../components/kb/SourceMetadataFields";
import { VersionFields } from "../components/kb/VersionFields";
import { ApiError } from "../services/apiClient";
import { knowledgeService } from "../services/knowledgeService";
import type { SourceMetadataInput, VersionMetadataInput } from "../types/knowledge";

const EMPTY_SOURCE: SourceMetadataInput = {
  title: "", issuer: null, source_type: "technical_specification", document_type: "security_measures",
  authority_level: "authoritative", entity_types: [], sectors: [], tags: [], description: null,
  human_validated: false, index_exclusions: [],
};
const EMPTY_VERSION: VersionMetadataInput = {
  version: "", publication_date: null, effective_date: null, expiration_date: null, notes: null,
};

function suggestId(filename: string): string {
  return filename.replace(/\.[^.]+$/, "").toUpperCase().replace(/[^A-Z0-9]+/g, "-").replace(/^-+|-+$/g, "")
    .slice(0, 56);
}

export function AddKnowledgeSourcePage() {
  const navigate = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [documentId, setDocumentId] = useState("");
  const [source, setSource] = useState(EMPTY_SOURCE);
  const [version, setVersion] = useState(EMPTY_VERSION);
  const [error, setError] = useState<ApiError | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const onFile = (f: File | null) => {
    setFile(f);
    if (f) {
      if (!documentId) setDocumentId(suggestId(f.name));
      if (!source.title) setSource({ ...source, title: f.name.replace(/\.[^.]+$/, "") });
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await knowledgeService.create(file, { ...source, ...version, document_id: documentId || null });
      navigate(`/kb/${encodeURIComponent(created.document_id)}`);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
      setSubmitting(false);
    }
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <p className="breadcrumb"><Link to="/kb">Knowledge Base</Link> ›</p>
          <h1>Aggiungi fonte</h1>
          <p className="muted">
            Per un file aggiornato di una fonte già presente usare "Carica nuova versione" nella pagina della fonte.
          </p>
        </div>
      </header>

      {error && <ErrorNotice error={error} title="Caricamento non riuscito" />}

      <form className="card card--padded form" onSubmit={submit}>
        <h2>File</h2>
        <FileDropzone file={file} onFile={onFile} />

        <h2>Identificazione</h2>
        <div className="form-grid">
          <Field label="ID fonte" hint="stabile tra le versioni; maiuscole, cifre, - _ . (vuoto = derivato dal nome file)">
            <input pattern="[A-Z0-9][A-Z0-9._\-]{2,63}" value={documentId}
              onChange={(e) => setDocumentId(e.target.value.toUpperCase())} placeholder="ACN-DET-ALL1-MISURE" />
          </Field>
        </div>
        <SourceMetadataFields value={source} onChange={setSource} />

        <h2>Versione</h2>
        <VersionFields value={version} onChange={setVersion} />

        <div className="form__actions">
          <Link to="/kb" className="button">Annulla</Link>
          <button type="submit" className="button button--primary" disabled={!file || submitting}>
            {submitting ? "Caricamento…" : "Carica e elabora"}
          </button>
        </div>
      </form>
    </div>
  );
}
