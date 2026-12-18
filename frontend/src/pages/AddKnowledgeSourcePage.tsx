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
import { HelpTip } from "../components/common/HelpTip";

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
          <p className="breadcrumb"><Link to="/kb">← Normativa</Link></p>
          <h1 className="page__title">Aggiungi documento ufficiale <HelpTip>Carica un documento normativo ufficiale (ad
            esempio un allegato ACN) e descrivilo: titolo, chi lo ha emesso, a chi si applica e quanto è vincolante.
            Queste informazioni servono a dare priorità alle fonti giuste. Se è una versione aggiornata di un documento
            già presente, aprilo e usa «Carica nuova versione».</HelpTip></h1>
          <p className="page__subtitle">Solo documenti normativi ufficiali: i documenti della tua azienda vanno in «Nuova analisi».</p>
        </div>
      </header>

      {error && <ErrorNotice error={error} title="Caricamento non riuscito" />}

      <form className="card card--padded form" onSubmit={submit}>
        <h2 className="section-title">File <HelpTip>Il documento ufficiale da caricare (PDF, Word, Excel, testo). Il formato viene controllato sul contenuto del file.</HelpTip></h2>
        <FileDropzone file={file} onFile={onFile} />

        <h2 className="section-title">Di che documento si tratta <HelpTip>Titolo, ente che lo ha emesso, tipo e soprattutto quanto è vincolante: una legge o un allegato ACN pesano più di una linea guida quando il sistema sceglie le fonti.</HelpTip></h2>
        <div className="form-grid">
          <Field label="ID fonte" hint="stabile tra le versioni; maiuscole, cifre, - _ . (vuoto = derivato dal nome file)">
            <input pattern="[A-Z0-9][A-Z0-9._\-]{2,63}" value={documentId}
              onChange={(e) => setDocumentId(e.target.value.toUpperCase())} placeholder="ACN-DET-ALL1-MISURE" />
          </Field>
        </div>
        <SourceMetadataFields value={source} onChange={setSource} />

        <h2 className="section-title">Versione e validità <HelpTip>Numero o data della versione e da quando è in vigore. Così, se esce un aggiornamento, le analisi precedenti restano collegate alla versione che avevano usato.</HelpTip></h2>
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
