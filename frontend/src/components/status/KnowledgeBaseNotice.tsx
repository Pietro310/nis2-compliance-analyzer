/** First-run guidance shown while the Knowledge Base has no indexed sources. */
export function KnowledgeBaseNotice() {
  return (
    <section className="notice notice--warning" role="status">
      <h2 className="notice__title">Knowledge Base non configurata.</h2>
      <p>
        L'analisi normativa non è disponibile finché la Knowledge Base non contiene fonti
        indicizzate. Per iniziare:
      </p>
      <ol>
        <li>caricare le fonti normative (NIS2, documenti ACN, requisiti, linee guida);</li>
        <li>indicizzarle;</li>
        <li>verificare lo stato dell'indicizzazione;</li>
        <li>avviare l'analisi di un documento aziendale.</li>
      </ol>
    </section>
  );
}
