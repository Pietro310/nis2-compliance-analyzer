import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { MultiFileDropzone } from "../components/analysis/MultiFileDropzone";
import { ErrorNotice } from "../components/common/ErrorNotice";
import { Field } from "../components/common/Field";
import { HelpTip } from "../components/common/HelpTip";
import { PageHeader, SectionTitle } from "../components/common/PageHeader";
import { useResource } from "../hooks/useResource";
import { analysisService } from "../services/analysisService";
import { ApiError } from "../services/apiClient";
import type { AnalysisMode, CatalogDocument, CompanyDocument, CompanyDocumentType } from "../types/analysis";
import type { EntityType } from "../types/knowledge";
import { formatBytes, splitList } from "../utils/format";
import { DOCUMENT_TYPE_LABELS } from "../utils/labels";

interface UploadItem {
  key: string;
  name: string;
  size: number;
  state: "uploading" | "uploaded" | "error";
  doc?: CompanyDocument;
  error?: ApiError;
  declaredType: CompanyDocumentType | "";
  catalogCode: string;
}

function groupByCategory(docs: CatalogDocument[]): [string, CatalogDocument[]][] {
  const groups = new Map<string, CatalogDocument[]>();
  for (const d of docs) groups.set(d.category ?? "Altro", [...(groups.get(d.category ?? "Altro") ?? []), d]);
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

const asApiError = (err: unknown) => (err instanceof ApiError ? err : new ApiError(String(err), "UNKNOWN", 0));

export function NewAnalysisPage() {
  const navigate = useNavigate();
  const readiness = useResource((s) => analysisService.readiness(s), []);
  const catalog = useResource((s) => analysisService.catalogDocuments(s), []);
  const [mode, setMode] = useState<AnalysisMode>("DOCUMENT_ANALYSIS");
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
      state: "uploading" as const, declaredType: "" as const, catalogCode: "" }));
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
        entity_type: entityType, analysis_mode: mode, sectors: splitList(sectors), notes: notes || undefined,
        documents: uploaded.map((x) => ({ document_id: x.doc!.id, declared_type: x.declaredType || undefined,
          catalog_code: x.catalogCode || undefined })),
      });
      navigate(`/analyses/${a.id}`);
    } catch (err) {
      setError(asApiError(err));
      setBusy(false);
    }
  };

  const blocked = !!r && !r.ready;
  return (
    <div className="page">
      <PageHeader
        title="Nuova analisi"
        subtitle={<>In tre semplici passi: carica i documenti della tua azienda, indica che tipo di soggetto NIS2
          siete e avvia. Il sistema li legge e ti propone i requisiti da verificare: potrai controllarli prima della
          verifica vera e propria.</>}
        help={<>Da qui parte ogni verifica. Carica uno o più documenti aziendali (ad esempio una politica di
          sicurezza o una procedura di gestione degli incidenti). I file restano su questo computer e non vengono
          mai inviati all'esterno.</>}
      />

      {readiness.error && <ErrorNotice error={readiness.error} />}
      {blocked && (
        <section className="notice notice--warning">
          <h2 className="notice__title">La piattaforma non è ancora pronta</h2>
          <p>Prima di analizzare un documento servono la normativa di riferimento e l'elenco dei requisiti:</p>
          <ul>{r.issues.map((x) => <li key={x}>{x}</li>)}</ul>
          <p><Link to="/" className="button button--small">Vai alla pagina iniziale e segui i passi</Link></p>
        </section>
      )}
      {error && <ErrorNotice error={error} title="Operazione non riuscita" />}

      <section className="card card--padded">
        <SectionTitle help={<>Formati accettati: PDF, Word (.docx), Excel (.xlsx), testo (.txt, .md). Il sistema
          controlla che ogni file sia davvero del tipo indicato; file protetti da password o con macro vengono
          rifiutati per sicurezza. Se sai che tipo di documento è (politica, procedura…) puoi indicarlo: aiuta la
          valutazione, altrimenti lo propone il sistema.</>}>
          <span className="step-num">1</span> Carica i documenti</SectionTitle>
        <MultiFileDropzone onFiles={(f) => void addFiles(f)} disabled={busy || blocked} maxSizeMb={r?.max_upload_size_mb ?? 50} />
        {items.length > 0 && (
          <table className="table">
            <thead><tr><th>File</th><th>Stato</th><th>Che documento è? (facoltativo) <HelpTip>Se sai a quale
              documento del Catalogo documenti NIS2 corrisponde (es. «GOV-05 – Elenco dei sistemi rilevanti»),
              sceglilo: il sistema saprà subito quali requisiti spettano a questo documento. Se non lo sai, lo propone
              il sistema leggendo il contenuto.</HelpTip></th><th /></tr></thead>
            <tbody>
              {items.map((x) => (
                <tr key={x.key}>
                  <td>{x.doc?.filename ?? x.name}<div className="muted small">{formatBytes(x.size)}</div></td>
                  <td>
                    {x.state === "uploading" && <span className="badge badge--info">Caricamento…</span>}
                    {x.state === "uploaded" && <span className="badge badge--success">Pronto</span>}
                    {x.state === "error" && <><span className="badge badge--danger">Non accettato</span>
                      <div className="small">{x.error?.message}</div></>}
                  </td>
                  <td>
                    {x.state === "uploaded" && (catalog.data && catalog.data.length > 0 ? (
                      <select value={x.catalogCode} onChange={(e) => patch(x.key, { catalogCode: e.target.value })}>
                        <option value="">Non lo so (lo propone il sistema)</option>
                        {groupByCategory(catalog.data).map(([cat, docs]) => (
                          <optgroup key={cat} label={cat}>
                            {docs.map((d) => <option key={d.code} value={d.code}>{d.code} – {d.title}</option>)}
                          </optgroup>
                        ))}
                      </select>
                    ) : (
                      <select value={x.declaredType} onChange={(e) => patch(x.key, { declaredType: e.target.value as CompanyDocumentType | "" })}>
                        <option value="">Non lo so (lo propone il sistema)</option>
                        {Object.entries(DOCUMENT_TYPE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                      </select>
                    ))}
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
        <SectionTitle help={<>La normativa NIS2 prevede obblighi diversi per i soggetti <b>essenziali</b> e
          <b> importanti</b>: i primi hanno qualche requisito in più. La categoria è indicata nella comunicazione
          ricevuta dall'Agenzia per la Cybersicurezza Nazionale (ACN) dopo la registrazione. Se non la conosci,
          chiedila al referente NIS2 della tua azienda.</>}>
          <span className="step-num">2</span> Che tipo di soggetto NIS2 è la tua azienda?</SectionTitle>
        <div className="choice-grid" role="radiogroup" aria-label="Tipo di soggetto NIS2">
          {([["importante", "Soggetto importante", "La categoria più diffusa, con obblighi di base."],
             ["essenziale", "Soggetto essenziale", "Settori critici o aziende di grandi dimensioni: obblighi più estesi."]] as const)
            .map(([value, label, text]) => (
              <label key={value} className={`choice${entityType === value ? " choice--selected" : ""}`}>
                <input type="radio" name="entity" value={value} checked={entityType === value}
                  onChange={() => setEntityType(value)} />
                <span><strong>{label}</strong><span className="muted small">{text}
                  {r ? ` ${r.catalog_by_entity_type[value] ?? 0} requisiti da considerare.` : ""}</span></span>
              </label>
            ))}
        </div>
        <h3 className="section-title" style={{ marginTop: 18 }}>Cosa stai verificando? <HelpTip>Con «Uno o alcuni
          documenti» il sistema valuta solo ciò che quei documenti possono dimostrare: se un requisito spetta a un altro
          documento (es. le nomine degli amministratori in un documento HR), non viene segnato come mancante ma come «da
          verificare in un altro documento». Con «Tutta la documentazione» i requisiti possono risultare mancanti per
          l'intera azienda, ma solo se i documenti previsti dal catalogo sono stati caricati.</HelpTip></h3>
        <div className="choice-grid" role="radiogroup" aria-label="Ambito dell'analisi">
          {([["DOCUMENT_ANALYSIS", "Uno o alcuni documenti", "Verifico cosa dimostrano questi documenti. Consigliato."],
             ["CORPUS_ANALYSIS", "Tutta la documentazione dell'azienda", "Sto caricando tutti i documenti NIS2: il sistema può concludere che un requisito manca."]] as const)
            .map(([value, label, text]) => (
              <label key={value} className={`choice${mode === value ? " choice--selected" : ""}`}>
                <input type="radio" name="mode" value={value} checked={mode === value} onChange={() => setMode(value)} />
                <span><strong>{label}</strong><span className="muted small">{text}</span></span>
              </label>
            ))}
        </div>
        <details className="more-fields">
          <summary>Altre informazioni (facoltative): azienda, progetto, titolo, note</summary>
          <div className="form-grid">
            <Field label="Azienda"><input value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} /></Field>
            <Field label="Progetto"><input value={project} onChange={(e) => setProject(e.target.value)} maxLength={200} /></Field>
            <Field label="Titolo dell'analisi" hint="Se vuoto si usa progetto, azienda o nome del file.">
              <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} /></Field>
            <Field label="Settori" hint="Separati da virgola.">
              <input value={sectors} onChange={(e) => setSectors(e.target.value)} /></Field>
            <Field label="Note" wide><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={2000} /></Field>
          </div>
        </details>
      </section>

      <section className="card card--padded">
        <SectionTitle help={<>Dopo l'avvio il sistema legge i documenti e individua i requisiti pertinenti: di
          solito serve meno di un minuto per documento. Poi ti mostrerà l'elenco da confermare. Puoi chiudere la
          pagina: il lavoro continua e ritrovi tutto in «Le mie analisi».</>}>
          <span className="step-num">3</span> Avvia</SectionTitle>
        <div className="form__actions">
          <button className="button button--primary button--large" disabled={!canStart} onClick={() => void start()}>
            {busy ? "Avvio…" : "Avvia l'analisi"}</button>
          {!canStart && !busy && (
            <span className="muted">
              {uploaded.length === 0 ? "Carica almeno un documento." : !entityType ? "Scegli il tipo di soggetto." :
                uploading ? "Attendi la fine del caricamento." : ""}
            </span>
          )}
        </div>
      </section>
    </div>
  );
}
