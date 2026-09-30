import { type FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { AuditTimeline } from "../components/kb/AuditTimeline";
import { ChunksPanel } from "../components/kb/ChunksPanel";
import { ExtractedContentPanel } from "../components/kb/ExtractedContentPanel";
import { FileDropzone } from "../components/kb/FileDropzone";
import { SourceMetadataFields } from "../components/kb/SourceMetadataFields";
import { VersionFields } from "../components/kb/VersionFields";
import { VersionsTable } from "../components/kb/VersionsTable";
import { StatusBadge } from "../components/status/StatusBadge";
import { useResource } from "../hooks/useResource";
import { ApiError } from "../services/apiClient";
import { knowledgeService } from "../services/knowledgeService";
import type { KnowledgeSourceDetail, SourceMetadataInput, VersionMetadataInput } from "../types/knowledge";
import { PENDING_STATUSES } from "../types/knowledge";
import { AUTHORITY_HELP, entityLabel, SOURCE_TYPE_LABELS } from "../utils/labels";
import { formatDateTime } from "../utils/format";
import { HelpTip } from "../components/common/HelpTip";

const toInput = (d: KnowledgeSourceDetail): SourceMetadataInput => ({
  title: d.title, issuer: d.issuer, source_type: d.source_type, document_type: d.document_type,
  authority_level: d.authority_level, entity_types: d.entity_types, sectors: d.sectors, tags: d.tags,
  description: d.description, human_validated: d.human_validated, index_exclusions: d.index_exclusions,
});

export function KnowledgeSourcePage() {
  const { documentId = "" } = useParams();
  const navigate = useNavigate();
  const detail = useResource((s) => knowledgeService.get(documentId, s), [documentId],
    { pollWhile: (d) => d.versions.some((v) => PENDING_STATUSES.includes(v.status)) });
  const events = useResource((s) => knowledgeService.events(documentId, s), [documentId, detail.data]);

  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<SourceMetadataInput | null>(null);
  const [newFile, setNewFile] = useState<File | null>(null);
  const [newVersion, setNewVersion] = useState<VersionMetadataInput | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<string | null>(null);
  const [view, setView] = useState<"content" | "chunks">("chunks");

  const d = detail.data;
  useEffect(() => {
    if (d && !selectedVersion) {
      const v = d.current_version ?? d.versions.find((x) => x.block_count != null);
      if (v) setSelectedVersion(v.id);
    }
  }, [d, selectedVersion]);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setActionError(null);
    try {
      await fn();
      await detail.refresh();
      return true;
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));
      return false;
    } finally {
      setBusy(false);
    }
  };

  if (detail.error) return <div className="page"><ErrorNotice error={detail.error} title="Fonte non disponibile" /></div>;
  if (!d) return <div className="page"><p className="muted">Caricamento…</p></div>;

  const saveMetadata = async (e: FormEvent) => {
    e.preventDefault();
    if (editing && (await run(() => knowledgeService.update(d.document_id, editing)))) setEditing(null);
  };
  const uploadVersion = async (e: FormEvent) => {
    e.preventDefault();
    if (!newFile || !newVersion) return;
    if (await run(() => knowledgeService.addVersion(d.document_id, newFile, newVersion))) {
      setNewFile(null);
      setNewVersion(null);
    }
  };
  const remove = async () => {
    const ok = window.confirm(`Eliminare definitivamente la fonte ${d.document_id} con tutte le sue versioni e i file? ` +
      "Il registro di audit conserverà la traccia dell'operazione. In alternativa è possibile disattivarla.");
    if (ok && (await run(() => knowledgeService.remove(d.document_id)))) navigate("/kb");
  };

  return (
    <div className="page">
      <header className="page__header">
        <div>
          <p className="breadcrumb"><Link to="/kb">← Normativa</Link></p>
          <h1 className="page__title">{d.title} <HelpTip>La scheda di un documento ufficiale: a cosa si applica, le sue
            versioni, il testo estratto e come è stato suddiviso per la ricerca. Da qui puoi caricarne una nuova
            versione, disattivarlo (non verrà più usato nelle verifiche) o eliminarlo.</HelpTip></h1>
          <p className="mono muted">{d.document_id} <StatusBadge status={d.status} /></p>
        </div>
        <div className="actions">
          {d.versions.some((v) => ["PARSED", "INDEXED", "FAILED"].includes(v.status) && v.block_count != null)
            && !d.versions.some((v) => PENDING_STATUSES.includes(v.status)) && (
            <button className="button" disabled={busy} title="Rigenera chunk ed embedding della versione più recente"
              onClick={() => void run(() => knowledgeService.index(d.document_id))}>Indicizza</button>
          )}
          <button className="button" disabled={busy}
            onClick={() => void run(() => knowledgeService.update(d.document_id, { active: !d.active }))}>
            {d.active ? "Disattiva" : "Riattiva"}
          </button>
          <button className="button button--danger" disabled={busy} onClick={() => void remove()}>Elimina</button>
        </div>
      </header>

      {actionError && <ErrorNotice error={actionError} title="Operazione non riuscita" />}
      {d.notices.length > 0 && (
        <section className="notice notice--warning">
          <ul>{d.notices.map((n) => <li key={n}>{n}</li>)}</ul>
        </section>
      )}

      <section className="card card--padded">
        <div className="card__title-row">
          <h2 className="section-title">Informazioni sul documento <HelpTip>Chi lo ha emesso, a quali soggetti si applica e quanto è vincolante. Si possono modificare.</HelpTip></h2>
          {!editing && <button className="button button--small" onClick={() => setEditing(toInput(d))}>Modifica</button>}
        </div>
        {editing ? (
          <form className="form" onSubmit={saveMetadata}>
            <SourceMetadataFields value={editing} onChange={setEditing} />
            <div className="form__actions">
              <button type="button" className="button" onClick={() => setEditing(null)}>Annulla</button>
              <button type="submit" className="button button--primary" disabled={busy}>Salva</button>
            </div>
          </form>
        ) : (
          <dl className="props">
            <dt>Emittente</dt><dd>{d.issuer ?? "—"}</dd>
            <dt>Tipo di fonte</dt><dd>{SOURCE_TYPE_LABELS[d.source_type]} · <span className="mono">{d.document_type}</span></dd>
            <dt>Autorevolezza</dt>
            <dd><StatusBadge status={d.authority_level} /> <span className="muted">{AUTHORITY_HELP[d.authority_level]}</span>
              {d.authority_level === "internal" && <> · {d.human_validated ? "validata" : "non validata"}</>}</dd>
            <dt>Applicabilità</dt><dd>{entityLabel(d.entity_types)}{d.sectors.length ? ` · settori: ${d.sectors.join(", ")}` : ""}</dd>
            <dt>Tag</dt><dd>{d.tags.length ? d.tags.map((t) => <span key={t} className="tag">{t}</span>) : "—"}</dd>
            {d.index_exclusions.length > 0 && <><dt>Escluso dall'indice</dt><dd>{d.index_exclusions.join(", ")}</dd></>}
            {d.description && <><dt>Descrizione</dt><dd>{d.description}</dd></>}
            <dt>Registrata</dt><dd>{formatDateTime(d.created_at)} · aggiornata {formatDateTime(d.updated_at)}</dd>
          </dl>
        )}
      </section>

      <section className="card">
        <div className="card__header">
          <h2 className="section-title">Versioni <HelpTip>Tutte le versioni caricate di questo documento. Solo quella «in uso» viene consultata nelle verifiche; le altre restano per lo storico.</HelpTip></h2>
          {!newVersion && (
            <button className="button button--small" onClick={() => setNewVersion({ version: "", publication_date: null,
              effective_date: null, expiration_date: null, notes: null })}>Carica nuova versione</button>
          )}
        </div>
        {newVersion && (
          <form className="card--padded form form--inset" onSubmit={uploadVersion}>
            <p className="muted">La nuova versione verrà usata solo dopo un'elaborazione riuscita; fino ad allora resta in uso
              quella attuale.</p>
            <FileDropzone file={newFile} onFile={setNewFile} />
            <VersionFields value={newVersion} onChange={setNewVersion} />
            <div className="form__actions">
              <button type="button" className="button" onClick={() => { setNewVersion(null); setNewFile(null); }}>Annulla</button>
              <button type="submit" className="button button--primary" disabled={!newFile || busy}>Carica versione</button>
            </div>
          </form>
        )}
        <VersionsTable versions={d.versions} selectedId={selectedVersion} onSelect={setSelectedVersion} busy={busy}
          onReparse={(id) => void run(() => knowledgeService.reparse(id))} />
      </section>

      {selectedVersion && d.versions.some((v) => v.id === selectedVersion && v.block_count != null) && (
        <section className="card card--padded">
          <div className="card__title-row">
            <h2>v{d.versions.find((v) => v.id === selectedVersion)?.version}</h2>
            <div className="segmented">
              <button className={view === "chunks" ? "active" : ""} onClick={() => setView("chunks")}>Chunk indicizzati</button>
              <button className={view === "content" ? "active" : ""} onClick={() => setView("content")}>Contenuto estratto</button>
            </div>
          </div>
          <p className="muted">
            {view === "chunks"
              ? "Come la fonte è stata suddivisa per l'indice: intestazione di contesto, testo, stima dei token, citazione e requisito."
              : "Esattamente ciò che il parser ha estratto, con la citazione di ogni blocco."}
          </p>
          {view === "chunks" ? <ChunksPanel versionId={selectedVersion} /> : <ExtractedContentPanel versionId={selectedVersion} />}
        </section>
      )}

      <section className="card card--padded">
        <h2 className="section-title">Registro attività <HelpTip>Tutto ciò che è stato fatto su questo documento (caricamenti, elaborazioni, modifiche), con data e ora.</HelpTip></h2>
        {events.data && <AuditTimeline events={events.data} />}
      </section>
    </div>
  );
}
