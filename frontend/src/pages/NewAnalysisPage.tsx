import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { MultiFileDropzone } from "../components/analysis/MultiFileDropzone";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Field } from "../components/common/Field";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { analysisService } from "../services/analysisService";
import { ApiError } from "../services/apiClient";
import type { CompanyDocument, CompanyDocumentType } from "../types/analysis";
import type { EntityType } from "../types/knowledge";
import { formatBytes, splitList } from "../utils/format";
import { DOCUMENT_TYPE_LABELS, ENTITY_LABELS } from "../utils/labels";

interface UploadItem {
  key: string;
  name: string;
  size: number;
  state: "uploading" | "uploaded" | "error";
  doc?: CompanyDocument;
  error?: ApiError;
  declaredType: CompanyDocumentType | "";
}

const asApiError = (err: unknown) => (err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));

export function NewAnalysisPage() {
  const navigate = useNavigate();
  const readiness = useResource((s) => analysisService.readiness(s), []);
  const [items, setItems] = useState<UploadItem[]>([]);
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [project, setProject] = useState("");
  const [entityType, setEntityType] = useState<EntityType | "">("");
  const [sectors, setSectors] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const r = readiness.data;

  const patch = (key: string, p: Partial<UploadItem>) =>
    setItems((xs) => xs.map((x) => (x.key === key ? { ...x, ...p } : x)));

  const addFiles = async (files: File[]) => {
    const fresh = files.map((f, i) => ({ key: `${Date.now()}-${i}-${f.name}`, name: f.name, size: f.size,
      state: "uploading" as const, declaredType: "" as const }));
    setItems((xs) => [...xs, ...fresh]);
    for (const [i, item] of fresh.entries()) {  // sequential: validation errors are reported per file
      try {
        patch(item.key, { state: "uploaded", doc: await analysisService.upload(files[i]!) });
      } catch (err) {
        patch(item.key, { state: "error", error: asApiError(err) });
      }
    }
  };

  const remove = async (item: UploadItem) => {
    if (item.doc) {
      try {
        await analysisService.deleteDocument(item.doc.id);
      } catch (err) {
        setError(asApiError(err));
        return;
      }
    }
    setItems((xs) => xs.filter((x) => x.key !== item.key));
  };

  const uploaded = items.filter((x) => x.state === "uploaded" && x.doc);
  const uploading = items.some((x) => x.state === "uploading");
  const tooMany = r ? uploaded.length > r.max_documents : false;
  const canStart = !!r?.ready && uploaded.length > 0 && !uploading && !!entityType && !tooMany && !busy;

  const start = async () => {
    if (!entityType) return;
    setBusy(true);
    setError(null);
    try {
      const a = await analysisService.create({
        title: title || undefined, company_name: company || undefined, project_name: project || undefined,
        entity_type: entityType, sectors: splitList(sectors), notes: notes || undefined,
        documents: uploaded.map((x) => ({ document_id: x.doc!.id, declared_type: x.declaredType || undefined })),
      });
      navigate(`/analyses/${a.id}`);
    } catch (err) {
      setError(asApiError(err));
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <h1>Nuova analisi</h1>
          <p className="muted">Carica uno o più documenti aziendali (politiche, procedure, piani, registri). Il sistema
            li elabora localmente, ne rileva struttura e temi e propone i requisiti NIS2 pertinenti, che potrai
            confermare prima dell'analisi requisito per requisito.</p>
        </div>
      </header>

      {readiness.error && <ErrorNotice error={readiness.error} />}
      {r && !r.ready && (
        <section className="notice notice--warning">
          <h2 className="notice__title">Knowledge Base non configurata</h2>
          <ul>{r.issues.map((i) => <li key={i}>{i}</li>)}</ul>
          <ol>
            <li>carica le fonti normative in <Link to="/kb">Knowledge Base</Link>;</li>
            <li>attendi che siano indicizzate e verificane lo stato;</li>
            <li>importa il <Link to="/requirements">Catalogo requisiti</Link>;</li>
            <li>torna qui per avviare l'analisi.</li>
          </ol>
        </section>
      )}
      {r?.ready && (
        <p className="muted small">Knowledge Base: {r.kb_usable_sources} fonti utilizzabili (impronta{" "}
          <span className="mono">{r.kb_fingerprint}</span>) · catalogo: {r.catalog_active} requisiti attivi ·
          modello {r.llm_model} · embedding {r.embedding_model}</p>
      )}
      {error && <ErrorNotice error={error} title="Operazione non riuscita" />}

      <section className="card card--padded">
        <h2>1. Documenti</h2>
        <MultiFileDropzone onFiles={(f) => void addFiles(f)} disabled={busy} maxSizeMb={r?.max_upload_size_mb ?? 50} />
        {items.length > 0 && (
          <table className="table">
            <thead><tr><th>File</th><th>Esito caricamento</th><th>Tipologia (se nota)</th><th /></tr></thead>
            <tbody>
              {items.map((x) => (
                <tr key={x.key}>
                  <td>{x.doc?.filename ?? x.name}<div className="muted small">{formatBytes(x.size)}
                    {x.doc && <> · {x.doc.file_format.toUpperCase()} · sha256 <span className="mono">{x.doc.checksum_sha256.slice(0, 12)}…</span></>}
                  </div></td>
                  <td>
                    {x.state === "uploading" && <StatusBadge status="PARSING" title="Caricamento e verifica" />}
                    {x.state === "uploaded" && <StatusBadge status="UPLOADED" />}
                    {x.state === "error" && <><StatusBadge status="FAILED" />
                      <div className="small">{x.error?.message}</div></>}
                  </td>
                  <td>
                    {x.state === "uploaded" && (
                      <select value={x.declaredType} onChange={(e) => patch(x.key, { declaredType: e.target.value as CompanyDocumentType | "" })}>
                        <option value="">Non indicata (la propone il sistema)</option>
                        {Object.entries(DOCUMENT_TYPE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                      </select>
                    )}
                  </td>
                  <td>{x.state !== "uploading" && (
                    <button className="button button--small" onClick={() => void remove(x)}>Rimuovi</button>)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {tooMany && <p className="notice notice--warning">Al massimo {r?.max_documents} documenti per analisi.</p>}
      </section>

      <section className="card card--padded">
        <h2>2. Contesto e profilo di applicabilità</h2>
        <div className="form-grid">
          <Field label="Profilo di applicabilità *" hint="Determina quali requisiti del catalogo si applicano.">
            <select value={entityType} onChange={(e) => setEntityType(e.target.value as EntityType | "")}>
              <option value="">Selezionare…</option>
              {(Object.keys(ENTITY_LABELS) as EntityType[]).map((e) => (
                <option key={e} value={e}>{ENTITY_LABELS[e]}{r ? ` (${r.catalog_by_entity_type[e] ?? 0} requisiti)` : ""}</option>
              ))}
            </select>
          </Field>
          <Field label="Azienda"><input value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} /></Field>
          <Field label="Progetto"><input value={project} onChange={(e) => setProject(e.target.value)} maxLength={200} /></Field>
          <Field label="Titolo dell'analisi" hint="Facoltativo: se vuoto si usa progetto, azienda o nome file.">
            <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
          <Field label="Settori" hint="Facoltativo, separati da virgola.">
            <input value={sectors} onChange={(e) => setSectors(e.target.value)} /></Field>
          <Field label="Note" wide><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} /></Field>
        </div>
        <div className="form__actions">
          <button className="button button--primary" disabled={!canStart} onClick={() => void start()}>
            {busy ? "Avvio…" : "Avvia analisi"}</button>
          {!entityType && uploaded.length > 0 && <span className="muted small">Selezionare il profilo di applicabilità.</span>}
        </div>
      </section>
    </div>
  );
}
