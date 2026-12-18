# NIS2 Document Compliance Analysis Engine

Piattaforma web **locale** per l'analisi semantica e la gap analysis di documenti aziendali rispetto a una
Knowledge Base normativa (NIS2, documenti ACN, misure, linee guida). LLM + RAG + motore requisiti + evidenze.

> Strumento di **supporto** alla compliance e alla revisione documentale. Non certifica la conformità legale:
> ogni valutazione automatizzata deve poter essere sottoposta a revisione umana.

**Local-first:** nessun documento lascia il computer. Nessuna API AI cloud, nessuna telemetria
(la telemetria di Qdrant è disabilitata in `docker-compose.yml`).

## Stato dello sviluppo

| Fase | Contenuto | Stato |
|---|---|---|
| 1 | Scaffold, configurazione, Qdrant, FastAPI, React, health check | ✅ completata |
| 2 | Document parsers (PDF, DOCX, XLSX, TXT, MD) | ✅ completata |
| 3 | Knowledge Base + schema DB metadata | ✅ completata |
| 4 | Chunking + embedding + ingestione Qdrant | ✅ completata |
| 5 | Retrieval ibrido + debug retrieval | ✅ completata |
| 6 | Catalogo requisiti | ✅ completata |
| 7 | Analisi documento aziendale (upload, parsing, struttura, classificazione, requisiti pertinenti) | ✅ completata |
| 8 | Analisi LLM strutturata requisito per requisito | ✅ completata |
| 9 | Requirements Engine (verifica deterministica degli esiti) | ✅ completata |
| 10 | Report, revisione umana, storico e dashboard | ✅ completata |
| 11 | Test e valutazione (retrieval, requisiti pertinenti, esiti, end-to-end) | ✅ completata |
| 12 | Hardening, sicurezza, documentazione | da fare |

L'MVP **non** è completo finché tutti i criteri di accettazione (§60 della specifica) non sono soddisfatti.

## Requisiti

- macOS su Apple Silicon (target: Mac mini, 16 GB RAM)
- Python ≥ 3.12 (testato con 3.13)
- Node.js ≥ 20 (testato con 24)
- Docker Desktop (solo per Qdrant)
- [Ollama](https://ollama.com) installato **nativamente** (non in Docker: su Mac Docker non accede alla GPU Metal)

## Installazione

```bash
# 1. Modelli locali
ollama pull qwen3.5:9b
ollama pull qwen3-embedding:0.6b

# 2. Dipendenze + .env
make setup            # crea backend/.venv, installa backend e frontend, copia .env.example -> .env, migra il DB

# 3. Verifica ambiente
make verify           # controlli statici
make smoke            # + un embedding e una risposta LLM reali
```

Senza `make`:

```bash
cp .env.example .env
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements-dev.txt
(cd frontend && npm install)
(cd backend && .venv/bin/alembic upgrade head)
python3 scripts/verify_environment.py --smoke
```

## Avvio

Quattro processi, ognuno nel proprio terminale:

| # | Componente | Comando | URL |
|---|---|---|---|
| 1 | Qdrant | `make qdrant` (`docker compose up -d qdrant`) | http://127.0.0.1:6333/dashboard |
| 2 | Ollama | app Ollama aperta, oppure `ollama serve` | http://127.0.0.1:11434 |
| 3 | Backend | `make backend` | http://127.0.0.1:8000/api/docs |
| 4 | Frontend | `make frontend` | http://127.0.0.1:5173 |

Tutti i servizi sono legati a `127.0.0.1` (non raggiungibili dalla rete locale).
Il frontend chiama sempre `/api/...`; in sviluppo Vite inoltra le richieste al backend (vedi `frontend/vite.config.ts`).

## Health check

- `GET /api/health` — liveness: il processo backend risponde.
- `GET /api/system/status` — readiness di tutti i componenti:

```json
{
  "backend": "ok",
  "database": "ok",
  "qdrant": "ok",
  "ollama": "ok",
  "llm_model": "available",
  "embedding_model": "available",
  "knowledge_base": "not_configured",
  "overall": "degraded",
  "checked_at": "…",
  "details": { "…": "versioni, modelli installati, dimensione quantizzazione, collection, n. chunk" }
}
```

| Campo | Valori |
|---|---|
| backend, database, qdrant, ollama | `ok` · `error` |
| llm_model, embedding_model | `available` · `not_installed` · `unknown` (Ollama irraggiungibile) |
| knowledge_base | `ready` (collection con chunk) · `not_configured` · `unknown` (Qdrant irraggiungibile) |
| overall | `ok` (analisi possibile) · `degraded` · `down` (database non disponibile) |

Il check è leggero: non carica modelli e non genera embedding. La dimensione reale del vettore
viene misurata dal modello di embedding (non è configurata a mano): vedi `make smoke`.

## Configurazione

Tutta la configurazione è in `.env` (modello: `.env.example`). Modelli, URL, timeout, limiti, top-k e
parametri di chunking non sono hardcodati nel codice. I percorsi relativi sono risolti rispetto alla root
del progetto.

Per cambiare LLM o modello di embedding basta modificare `LLM_MODEL` / `EMBEDDING_MODEL`
(dopo un cambio di modello di embedding servirà il rebuild dell'indice — Fase 4).

## Test

```bash
make test               # unit test (≈210, ~10 s), nessun servizio esterno richiesto
make test-integration   # Ollama e Qdrant reali: servizi, parsing KB, indicizzazione, cancelli di qualità (~15 min)
make test-e2e           # analisi completa reale su una COPIA del database (~2 min)
make eval               # tutte le valutazioni, risultati in data/evaluations/
make lint               # ruff + typecheck TypeScript
```

Vedi «Valutazione della qualità (Fase 11)» per le metriche e i dataset.

## Struttura

```
.
├── backend/
│   ├── app/
│   │   ├── api/              # router FastAPI (solo HTTP, nessuna logica)
│   │   ├── core/             # config, logging, errori, database, composition root
│   │   ├── models/           # modelli ORM SQLAlchemy + vocabolari controllati
│   │   ├── schemas/          # modelli Pydantic dell'API
│   │   ├── services/
│   │   │   ├── llm/          # OllamaClient (unico punto di accesso HTTP a Ollama) + LLMProvider
│   │   │   ├── embeddings/   # EmbeddingProvider + OllamaEmbeddingProvider
│   │   │   ├── rag/          # chunker, indexer, keyword index (FTS5), retrieval ibrido, valutazione
│   │   │   ├── parsers/      # DocumentParser + PDF/DOCX/XLSX/TXT/MD, detection, OCR interface
│   │   │   ├── knowledge/    # Knowledge Base: servizio, pipeline di elaborazione, storage file
│   │   │   ├── system/       # health/readiness
│   │   │   ├── requirements/ # catalogo requisiti: import, proposta elementi, validazione
│   │   │   └── analysis/ reports/   # fasi successive
│   │   ├── repositories/     # accesso dati
│   │   ├── prompts/          # prompt versionati in Markdown
│   │   └── main.py
│   ├── alembic/              # migrazioni DB
│   ├── tests/{unit,integration,evaluation}/
│   └── requirements*.txt
├── frontend/src/{components,pages,services,types,hooks,utils}
├── data/{knowledge_base,uploads,processed,reports,temp}/   # dati runtime (esclusi da git)
├── qdrant_storage/           # persistenza Qdrant (esclusa da git)
├── knowledge-base/           # cartella sorgente delle fonti fornite dall'utente (esclusa da git)
├── scripts/{verify_environment,inspect_document,ingest_kb,rebuild_index,evaluate_retrieval}.py
├── knowledge_base_manifest.toml   # metadati delle fonti della Knowledge Base
├── docs/architecture.md
├── docker-compose.yml
└── Makefile
```

## Parsing dei documenti (Fase 2)

Ogni file passa per un unico punto di ingresso, `ParserRegistry.parse()`:

1. **rilevamento del formato dal contenuto** (magic bytes), che deve coincidere con l'estensione;
   vengono rifiutati file Office cifrati/protetti da password, formati legacy `.doc/.xls`,
   pacchetti con macro, ZIP bomb e file binari mascherati da testo;
2. **parser specifico** (`PdfParser`, `DocxParser`, `XlsxParser`, `TxtParser`, `MarkdownParser`,
   tutti implementazioni di `DocumentParser`);
3. **modello normalizzato** `DocumentContent`: blocchi ordinati (titoli, paragrafi, punti elenco,
   tabelle, righe di foglio, note), albero delle sezioni con breadcrumb, info per pagina/foglio,
   warning, checksum SHA-256, parser e versione usati.

Ogni blocco ha una **provenienza citabile**, ad esempio:
`pagina 5 – §2.2.1 ID.RA-01` · `sezione «Account privilegiati» / paragrafo 2` ·
`Foglio "Misure di sicurezza", celle A3:G3` · `§4.2 Account privilegiati / righe 12–14`.

**PDF scansionati:** se un PDF non ha testo estraibile (o il testo è illeggibile) lo stato è
`OCR_REQUIRED` e **nessun contenuto viene restituito**; se solo alcune pagine sono scansioni lo stato è
`PARTIAL` e le pagine sono elencate nei warning. L'OCR locale è predisposto tramite l'interfaccia
`OCRProvider` (non implementato nell'MVP).

Per vedere esattamente cosa viene estratto da un file:

```bash
backend/.venv/bin/python scripts/inspect_document.py knowledge-base/Allegato-1-importanti.pdf --sections --blocks 40
backend/.venv/bin/python scripts/inspect_document.py documento.docx --json /tmp/estratto.json
```

Limiti noti (documentati in `backend/app/services/parsers/pdf_parser.py`): nei PDF privi di struttura logica
i titoli sono riconosciuti in modo euristico (numerazione, grassetto, corpo del carattere); i layout
multicolonna sono letti riga per riga; le informazioni solo grafiche (es. pallini colorati) non sono testo.
Nei DOCX la numerazione automatica di Word non viene ricostruita.

> **Licenza PyMuPDF:** AGPL-3.0. Adatta all'uso locale/interno; valutare la licenza commerciale prima di
> distribuire il software a terzi.

## Knowledge Base (Fase 3)

La Knowledge Base contiene **solo le fonti di riferimento** (normativa, atti ACN, misure, linee guida,
mapping validati), mai i documenti aziendali da analizzare.

### Import iniziale dal manifest

Le fonti in `knowledge-base/` sono descritte in `knowledge_base_manifest.toml` (versionato in git: contiene
solo metadati). Ogni valore è ricavato dal documento stesso (copertina, tabella versioni, firma, articoli) o
dalle proprietà del file; ciò che non è noto è lasciato vuoto.

```bash
make kb-plan     # mostra cosa verrebbe importato (nessuna modifica)
make kb-ingest   # importa / aggiorna e indicizza (idempotente: i file già presenti vengono saltati)
```

Decisioni sulle fonti fornite:

| Fonte | Autorevolezza | Note |
|---|---|---|
| Determinazione ACN + Allegati 1–4 (PDF) | vincolante | in vigore dal 15/01/2026; Allegati 1/3 → importanti, 2/4 → essenziali |
| "Modalità e specifiche di base" XLSX | ufficiale | stesso contenuto degli allegati in forma strutturata (base del catalogo requisiti, Fase 6); le citazioni legali puntano ai PDF |
| Linee Guida ACN (Guida alla lettura v2.1, Gestione incidenti v1.1) | ufficiale | |
| `Catalogo_documenti_NIS2.xlsx` | interna, **non validata** | non usata come riferimento finché non validata; foglio "Migrazione tue categorie" escluso dall'indice |
| file `*-globsit.xlsx` | **esclusi** | copie di lavoro con colonne di autovalutazione: duplicherebbero i requisiti ufficiali |

### Regole

- **Metadati** per fonte: `document_id` stabile, titolo, emittente, tipo di fonte, tipologia, autorevolezza
  (`authoritative` > `official` > `internal` > `reference`), applicabilità (essenziali/importanti), settori,
  tag; per versione: versione, file, checksum SHA-256, date di pubblicazione (anche parziale, es. `2026-04`),
  efficacia e scadenza.
- **Versioni**: un file aggiornato si carica come nuova versione della stessa fonte. Diventa "in uso" solo
  dopo un'elaborazione riuscita: se fallisce, resta in uso la precedente. Una sola versione in uso per fonte;
  lo storico è conservato.
- **Deduplicazione**: lo stesso file (SHA-256) non può esistere due volte; il caricamento viene rifiutato
  indicando fonte e versione esistenti.
- **Fonte utilizzabile** = attiva, versione in uso indicizzata, in vigore (date), e — se interna — validata.
- **Disattivazione** invece di cancellazione per le fonti obsolete; la cancellazione rimuove file e record,
  ma il registro di audit conserva l'operazione con i checksum.
- **Impronta KB** (`kb_fingerprint`): hash deterministico delle fonti utilizzabili (id, versione, checksum);
  le analisi la registreranno per sapere esattamente quale Knowledge Base hanno usato.
- **Stati**: `UPLOADED → PARSING → PARSED → INDEXING → INDEXED`, `FAILED`, `OCR_REQUIRED`, `DISABLED`.
- **Audit**: caricamenti, rifiuti (duplicati, file non validi), elaborazioni (parser, versione, durata,
  esito), promozioni di versione, modifiche dei metadati, attivazioni/disattivazioni, cancellazioni.

### Interfaccia e API

Pagine: **Knowledge Base** (elenco, stato, riepilogo), **Aggiungi fonte**, **Dettaglio fonte** (metadati
modificabili, versioni, nuova versione, rielaborazione, disattivazione, eliminazione, contenuto estratto con
citazioni, registro attività).

| Metodo | Endpoint | |
|---|---|---|
| GET | `/api/kb/documents` | elenco fonti (`?active=true/false`) |
| POST | `/api/kb/documents` | nuova fonte (multipart: `file` + `metadata` JSON) |
| GET/PATCH/DELETE | `/api/kb/documents/{document_id}` | dettaglio / metadati e attivazione / eliminazione |
| POST | `/api/kb/documents/{document_id}/versions` | nuova versione (multipart) |
| GET | `/api/kb/documents/{document_id}/events` | registro di audit della fonte |
| GET/PATCH | `/api/kb/versions/{version_id}` | versione / date e note |
| POST | `/api/kb/versions/{version_id}/parse` | rielaborazione |
| GET | `/api/kb/versions/{version_id}/content` | contenuto estratto con citazioni (paginato) |
| GET | `/api/kb/stats` | riepilogo e impronta KB |

| POST | `/api/kb/documents/{document_id}/index` | re-indicizzazione della fonte |
| GET | `/api/kb/versions/{version_id}/chunks` | come la versione è stata suddivisa (chunk, citazioni, requisiti) |
| GET | `/api/kb/index` | stato dell'indice vettoriale (modello, dimensione, vettori, da ricostruire) |
| POST | `/api/kb/reindex` | Rebuild Knowledge Base Index |

## Indicizzazione (Fase 4)

Dopo il parsing ogni versione viene automaticamente suddivisa in chunk, trasformata in embedding
(`qwen3-embedding:0.6b` via Ollama) e salvata in Qdrant; diventa "in uso" solo a indicizzazione riuscita.

**Chunking strutturale** (`backend/app/services/rag/chunker.py`):
- unità = sezione del documento; una sezione che sta nel limite (`CHUNK_MAX_TOKENS`, 900) non viene mai divisa;
- sezioni grandi: finestre di ~`CHUNK_TARGET_TOKENS` (750) ai confini dei blocchi, sovrapposizione
  ~`CHUNK_OVERLAP_TOKENS` (100), breadcrumb ripetuto in ogni chunk; tabelle divise solo tra righe;
- fogli XLSX: righe raggruppate per codice (tutti i punti di una misura in un chunk), celle comuni scritte una volta;
- ogni chunk ha intestazione di contesto (fonte, versione, breadcrumb) incorporata nell'embedding, citazione
  (pagine / celle / righe), `requirement_id` **solo se ricavato dalla struttura** (titolo di sezione o colonna
  codice), famiglia (es. `GV.OC`), identificativi citati nel testo;
- i token sono stimati (caratteri / `CHARS_PER_TOKEN` = 3,0, tarato sul tokenizer reale: mediana 3,4, minimo 2,3);
  gli embedding usano `truncate=false`, quindi un testo troppo lungo è un errore esplicito, mai un troncamento.

**Indice vettoriale** (§45): l'app usa l'alias `nis2_knowledge_base`, dietro cui c'è una collection versionata
(`nis2_knowledge_base__vN`) registrata con modello e dimensione **misurata**. In Qdrant stanno solo le versioni in
uso; il testo di tutti i chunk resta in SQLite (`kb_chunks`). Metadati modificati (attiva, applicabilità,
autorevolezza, validazione, date) vengono propagati subito ai vettori.

**Rebuild** (`make kb-reindex` o "Ricostruisci indice"): costruisce una nuova collection in parallelo e sposta
l'alias in modo atomico; se qualcosa fallisce l'indice precedente resta in uso. Se `EMBEDDING_MODEL` cambia,
l'indice risulta **da ricostruire** (bloccante: le nuove fonti restano in attesa, mai vettori di modelli diversi
nello stesso indice); se cambia solo il chunker, la ricostruzione è **consigliata** ma non bloccante.
Gli embedding sono in cache per SHA-256 del testo: un rebuild con lo stesso modello ricalcola solo i chunk cambiati.

```bash
make kb-index-status   # indice attivo, modello, dimensione, vettori
make kb-reindex        # rielabora le versioni fatte con un parser più vecchio e ricostruisce l'indice
```

## Retrieval ibrido (Fase 5)

`backend/app/services/rag/retrieval.py`: query → normalizzazione → identificativi (GV.OC-04, IS-1, art. 21)
→ filtri sui metadati → **tre canali** → Reciprocal Rank Fusion → peso di autorevolezza → deduplicazione →
contesto numerato per l'LLM.

| Canale | Come | Serve per |
|---|---|---|
| semantico | Qdrant, embedding della query (con istruzione Qwen3) | significato, parafrasi |
| parole chiave | SQLite FTS5 + BM25 (`kb_chunks_fts`), codice proprio del chunk con peso 8, codici citati 3, testo 1 | codici, articoli, termini tecnici |
| codice requisito | lookup esatto dei chunk il cui `requirement_id` è nominato nella query | "GV.RR-02" |

- **Filtri** (una sola definizione, applicata a tutti i canali): tipo di soggetto, settore, fonte, tipologia,
  autorevolezza, requisito, famiglia, versione, data di vigenza. Per default sono escluse fonti disattivate,
  interne non validate, non in vigore; solo le versioni in uso sono indicizzate.
- **Punteggio**: `RRF = Σ 1/(60 + rank)`, moltiplicato per il peso di autorevolezza (vincolante 1,10 ·
  ufficiale 1,00 · interna validata 0,90 · riferimento 0,85).
- **Deduplicazione**: lo stesso requisito con la stessa applicabilità in più fonti (Allegato PDF e XLSX)
  mantiene la fonte più autorevole; testi quasi identici (Jaccard ≥ 0,85) vengono rimossi. Tutto tracciato.
- **Contesto**: fonti numerate `[S1]…` con documento, versione, autorevolezza e citazione, entro
  `RAG_CONTEXT_MAX_TOKENS` (2500).
- **Tracce**: ogni ricerca è salvata in `retrieval_traces` (canali, punteggi, esclusioni, contesto, tempi).

**Valutazione** (§52, retrieval separato dall'LLM) su 20 casi golden ancorati al testo delle misure
(`backend/tests/evaluation/retrieval_cases.toml`):

```bash
backend/.venv/bin/python scripts/evaluate_retrieval.py [--verbose] [--semantic-k N --keyword-k N]
```

| canale | hit@1 | hit@3 | hit@6 | MRR | violazioni |
|---|---|---|---|---|---|
| semantico | 0,80 | 0,95 | 0,95 | 0,87 | 0 |
| parole chiave | 0,90 | 0,95 | 1,00 | 0,93 | 0 |
| **ibrido** | **0,90** | **0,95** | **1,00** | **0,94** | **0** |

Il test `tests/evaluation/test_retrieval_quality.py` (`make test-integration`) fallisce se la qualità scende
sotto le soglie. Nella Fase 11 il set è stato esteso a 22 casi con i documenti attesi (vedi «Valutazione della qualità»).

**Debug RAG** (§53): con `DEBUG_RAG=true` compaiono la voce di menu "Debug RAG" (query, filtri, risultati di
ogni canale con punteggi, fusione, esclusioni, contesto esatto per l'LLM, tracce salvate) e le API
`/api/rag/search`, `/api/rag/traces`. Con `DEBUG_RAG=false` (default) sono disattivate (404).

## Catalogo requisiti (Fase 6)

Pagina **Catalogo requisiti** (API `/api/requirements`). Un requisito = **un punto di una misura ACN**
(es. `GV.RR-02.4`) o un tipo di incidente significativo (`IS-2`): la granularità a cui un obbligo si verifica
in un documento aziendale. Attualmente: 121 requisiti (116 punti + 5 incidenti), 120 applicabili agli
essenziali, 90 agli importanti.

**Import deterministico** ("Aggiorna dal Knowledge Base", nessun LLM):
- testo, misura, categoria, funzione, ambiti delle politiche dagli XLSX ACN (`document_type =
  security_measures_dataset`);
- applicabilità dagli elenchi per soggetti importanti/essenziali; se il testo differisce tra i due, una
  **variante** per tipo di soggetto (oggi solo IS-2), mai fuse;
- citazione nell'**Allegato vincolante** (PDF): documento, versione, pagina, sezione del punto e chunk
  indicizzato (base per le citazioni cliccabili);
- re-import idempotente: testo cambiato → elementi `da rivalidare` (mai cancellati); requisito sparito →
  disattivato con storico; la pagina segnala le fonti aggiornate dopo l'ultimo import.

**Elementi obbligatori ed evidenze attese** (§17): proposti dall'AI (`qwen3.5:9b`, prompt versionato
`backend/app/prompts/requirement_extraction.md`), **mai considerati veri finché una persona non li valida**:
- ogni elemento proposto deve citare alla lettera il testo del requisito; se la citazione non si trova
  (apostrofi/maiuscole/spazi normalizzati, `...` ammessi) l'elemento è **scartato** e registrato;
- ogni elemento mostra l'origine (AI / persona) e se la citazione è verificata;
- stati: senza elementi → da validare → validato; una modifica dopo la validazione richiede una nuova
  validazione; una proposta AI non sovrascrive mai elementi validati senza conferma esplicita;
- la severità non viene mai dedotta: la imposta solo una persona.

La proposta impiega ~20–90 s per requisito (un'inferenza alla volta): gira come job in background con
avanzamento e annullamento (`/api/jobs`). Output LLM validato con Pydantic, un solo tentativo di correzione
controllato; ogni prompt usato è registrato in `prompt_versions` (id, versione, SHA-256).

## Analisi documento aziendale (Fase 7)

Pagine **Nuova analisi** e **Analisi** (API `/api/documents/*`, `/api/analyses/*`). Pipeline asincrona (job in-process,
un'analisi alla volta, polling dal frontend):

```
QUEUED → PARSING → DISCOVERING → PREPARED            (FAILED / CANCELLED in qualsiasi passo)
         parsing    evidenze + embedding
         struttura  classificazione e temi (Qwen, prompt document_classification v1.0.0)
                    requisiti pertinenti
```

- **Upload** (`POST /api/documents/upload`): stesse regole della KB (formato verificato sul contenuto, MIME, dimensione,
  struttura minima; cifrati/macro/legacy rifiutati), file salvato con nome UUID in `data/uploads/`. I documenti aziendali
  **non entrano mai** nella Knowledge Base né in Qdrant: le evidenze e i loro vettori stanno in `document_chunks` (SQLite)
  e vengono cancellati con l'analisi.
- **Struttura**: indice delle sezioni, indicatori di qualità (documento senza intestazioni segnalato).
- **Classificazione e temi**: il modello vede solo un **estratto** (indice + apertura di ogni sezione, budget
  `ANALYSIS_CLASSIFICATION_MAX_TOKENS`), mai il documento intero. I temi sono scelti solo tra i domini del catalogo
  (a)…p)) e ciascuno deve avere una **citazione letterale** verificata: i temi non verificati vengono scartati e mostrati.
  La tipologia dichiarata dall'utente prevale su quella proposta (il disaccordo è segnalato). Se la classificazione
  fallisce l'analisi prosegue con la sola corrispondenza semantica, con avviso.
- **Requisiti pertinenti** (deterministico, nessun giudizio di conformità): requisiti applicabili al profilo
  (essenziale/importante) confrontati per similarità semantica con le evidenze dei documenti; candidato se
  similarità ≥ `ANALYSIS_CANDIDATE_MIN_SCORE` (0.62) oppure tema del documento corrispondente e similarità ≥
  `ANALYSIS_CANDIDATE_DOMAIN_MIN_SCORE` (0.55). Per ogni requisito: punteggio, motivazioni e passaggi più simili con
  citazione. Soglie calibrate su documenti di prova (politica accessi → 24 candidati, procedura incidenti → 14,
  regolamento mensa → 0); vanno ricalibrate se cambia il modello di embedding.
- **PREPARED**: l'utente conferma/modifica la selezione (`PATCH /api/analyses/{id}/requirements`, registrata come scelta
  manuale) e avvia l'analisi requisito per requisito (Fase 8).
- **Tracciabilità**: per ogni analisi modello LLM, embedding, impronta KB, versione catalogo, prompt (id, versione,
  SHA-256), parametri, tempi per passo; eventi di audit per upload, parsing, classificazione, selezione, eliminazione.
- **Ciclo di vita**: annulla (cooperativo), rilancia (se fallita/annullata), elimina (file, contenuto estratto, evidenze,
  risultati, trace; resta l'audit). All'avvio le analisi interrotte dal riavvio diventano FAILED e gli upload mai
  associati a un'analisi più vecchi di `ORPHAN_UPLOAD_TTL_HOURS` vengono eliminati. Con `RETAIN_UPLOADED_DOCUMENTS=false`
  l'originale è cancellato dopo l'elaborazione (il contenuto estratto resta come evidenza).

Tempi indicativi sul Mac mini: parsing < 0,1 s, evidenze + embedding ~1 s, classificazione 6–25 s per documento,
requisiti pertinenti ~6 s alla prima analisi (embedding dei requisiti, poi in cache) e pochi ms dopo.

## Analisi requisito per requisito (Fase 8)

Dalla pagina dell'analisi (stato PREPARED) il pulsante **Avvia l'analisi dei requisiti** (`POST /api/analyses/{id}/run`)
accoda un job che, per ogni requisito selezionato:

```
QUEUED → RETRIEVING (fonti KB + evidenze) → ANALYZING (Qwen) → … → ANALYZED
```

1. **Fonti normative**: retrieval ibrido sulla KB (Fase 5) con il testo del punto e il codice della misura, filtrato per
   profilo di applicabilità; trace salvata e collegata all'analisi (`/debug/rag`).
2. **Evidenze aziendali**: i passaggi dei documenti più simili al requisito (`ANALYSIS_EVIDENCE_TOP_K`, budget
   `ANALYSIS_EVIDENCE_MAX_TOKENS`).
3. **Valutazione** con il prompt `requirement_analysis` (v2.2.0): stato CONFORME / PARZIALE / MANCANTE / NON_APPLICABILE /
   NON_DETERMINABILE, elementi FOUND / PARTIAL / MISSING (quelli del catalogo se presenti), citazioni, motivazione,
   azioni correttive, testo suggerito con segnaposto `[… DA DEFINIRE]`, confidenza operativa. Output validato con Pydantic
   (un solo tentativo di correzione, poi il requisito è registrato come non riuscito e l'analisi prosegue).
4. **Controlli deterministici sull'output**: ogni citazione deve comparire alla lettera nella fonte indicata (altrimenti
   è scartata e segnalata); le posizioni (pagina, sezione, paragrafo) le mette il sistema dal chunk, mai il modello;
   riferimenti inesistenti scartati; elementi "presenti" senza evidenza segnalati; numeri/date nel testo suggerito non
   presenti nei documenti segnalati come possibili dati inventati; incoerenze stato/elementi segnalate.
5. **Revisione umana** richiesta (`needs_human_review`) se: segnalata dal modello, confidenza < 0,6, evidenze deboli
   (< `ANALYSIS_EVIDENCE_MIN_SCORE`), misura non tra le fonti recuperate, elementi del catalogo non validati, estrazione
   parziale, oppure uno qualsiasi dei controlli al punto 4.

Risultati in `GET /api/analyses/{id}/findings` (tabelle `findings`, `evidences`) e nella pagina dell'analisi: filtro per
esito, dettaglio con requisito/fonte normativa a sinistra ed evidenze aziendali a destra, elementi, azioni, testo
suggerito. L'esito mostrato è quello verificato dal Requirements Engine (Fase 9), eventualmente modificato da un revisore
(Fase 10). La selezione si può modificare e l'analisi ripetere (i risultati vengono sostituiti).

Tempi sul Mac mini: ~50–60 s per requisito con qwen3.5:9b (≈3.400 token di input, ≈600 di output).
Test di qualità con il modello reale (risposta, non retrieval): `pytest -m integration tests/integration/test_live_assessment.py`.

## Requirements Engine (Fase 9)

Modulo deterministico `backend/app/services/analysis/engine.py` (versione registrata su ogni finding): l'LLM fa l'analisi
semantica, il motore verifica coerenza e completezza e decide l'**esito finale** (`status`; quello del modello resta in
`llm_status`).

1. **Elementi richiesti**: quelli obbligatori del catalogo se definiti (un elemento del catalogo non valutato dal modello
   conta come mancante), altrimenti quelli ricavati dal modello.
2. **Copertura** di ogni elemento: *coperto* solo se il modello lo dà FOUND **e** lo collega a un'evidenza aziendale
   esistente; FOUND/PARTIAL senza evidenza = *non verificato* (non conta come coperto).
3. **Esito del motore**: tutti coperti → CONFORME; nessuno coperto/parziale → MANCANTE; altrimenti PARZIALE; nessun
   elemento → NON_DETERMINABILE.
4. **Esito finale** (il più prudente, mai incertezza → conformità):

   | modello \ motore | CONFORME | PARZIALE | MANCANTE |
   |---|---|---|---|
   | CONFORME | CONFORME* | PARZIALE | MANCANTE |
   | PARZIALE | PARZIALE | PARZIALE | MANCANTE |
   | MANCANTE | NON_DETERMINABILE (contraddizione) | PARZIALE | MANCANTE |

   \* solo con almeno una citazione aziendale verificata alla lettera, altrimenti NON_DETERMINABILE.
   NON_DETERMINABILE e NON_APPLICABILE del modello restano tali (NON_APPLICABILE va sempre confermato).
5. **Confidenza operativa** (§28): quella del modello, limitata da esito corretto (0,5), contraddizione (0,3), nessuna
   citazione (0,4), evidenze deboli (0,5), elementi non validati (0,75) o ricavati dal modello (0,6), problemi
   nell'output (0,6).

Ogni correzione è spiegata (regole applicate, copertura) e rende il finding "da rivedere". Test: `tests/unit/analysis/
test_engine.py` (tabella di decisione completa e caso della §51: responsabile ed evidenza presenti, periodicità assente →
PARZIALE anche se il modello dice CONFORME).

## Report e revisione umana (Fase 10)

Al termine dell'analisi dei requisiti la pipeline passa per `BUILDING_REPORT` e arriva a **`COMPLETED`**, generando il
report (`backend/app/services/analysis/report.py`, deterministico: nessun testo è scritto da un LLM in questa fase).

- **Contenuto** (§31): informazioni dell'analisi (ID, date, documenti con SHA-256, impronta KB e fonti normative
  effettivamente citate con versione, modelli, prompt, versione del Requirements Engine), executive summary per esito,
  matrice dei requisiti, dettaglio di ogni requisito (spiegazione, evidenze, elementi coperti/mancanti, azioni, testo
  suggerito, fonte, revisione umana) e la dichiarazione che non è una certificazione legale (§30).
- **Formati**: JSON (`GET /api/analyses/{id}/report`), HTML stampabile (`/report.html`, PDF con «Stampa → Salva come
  PDF»), CSV della matrice per Excel (`/report.csv`, `;` e UTF-8 con BOM). File in `data/reports/`.
- **Versioni**: ogni report è una versione immutabile (`reports`); una nuova versione viene creata a fine analisi, a ogni
  revisione umana e su richiesta (`POST /api/analyses/{id}/report`, pulsante «Rigenera»). Le versioni precedenti restano
  consultabili.
- **Revisione umana** (`PATCH /api/analyses/{id}/findings/{finding_id}`): *conferma* l'esito, *modifica* l'esito (nuovo
  stato + motivazione obbligatoria) o *annulla* la revisione. L'esito del Requirements Engine resta registrato accanto a
  quello del revisore; ogni decisione è nel registro di audit. Il report e i conteggi usano l'esito del revisore.
- **Pagine**: nella pagina dell'analisi il riquadro «Report» (apri, scarica HTML/CSV, rigenera) e la revisione nel
  dettaglio di ogni requisito; **Storico analisi** (analisi concluse con esiti e report); la **Dashboard** mostra analisi
  effettuate, in corso, completate, esiti da rivedere e ultimi report (§32).
- Citazioni (§35): le fonti normative aprono la fonte nella Knowledge Base; le evidenze aziendali riportano documento e
  posizione (il modello dati conserva `chunk_id` per l'anteprima futura della porzione di documento).

## Mappa dei documenti e valutazione prudente (motore v2)

Obiettivo: distinguere classificazione del documento, pertinenza rispetto al requisito, presenza, qualità e validità
dell'evidenza, conformità del singolo documento e dell'organizzazione. L'assenza di un'evidenza **nel documento
analizzato** non è automaticamente una non conformità.

- **Catalogo documenti NIS2 come mappa** (`catalog_documents`, importato con «Aggiorna dalla normativa» dal file
  `document_catalog` della normativa): per ogni documento aziendale atteso (POL-01, GOV-05…) i requisiti che dimostra.
  I codici `GV.RR-02/1` del catalogo corrispondono 1:1 a `GV.RR-02.1` (verificato: 116 codici, stessi testi). È una
  mappa interna: orienta classificazione e pertinenza, **non è mai citato come fonte normativa**. La ricerca dei
  requisiti accetta entrambe le forme del codice; la scheda di ogni requisito mostra i documenti che lo dimostrano.
- **Ambito dell'analisi**: `DOCUMENT_ANALYSIS` (predefinito) valuta ciò che i documenti caricati possono dimostrare;
  `CORPUS_ANALYSIS` (scelta esplicita in «Nuova analisi») permette di concludere «Mancante» a livello aziendale solo se
  i documenti attesi dal catalogo sono stati caricati.
- **Classificazione su catalogo** (prompt `document_classification` v2.0.0): candidati = codici citati nel documento +
  voci del catalogo più simili; il modello sceglie il documento del catalogo (o nessuno) e segnala incongruenze tra ciò
  che il documento dichiara e ciò che contiene; la tipologia del catalogo (es. «Elenco») prevale su quella generica.
  L'utente può indicare direttamente il documento del catalogo.
- **Controlli deterministici su date e tabelle** (`temporal.py`, alla **data di analisi**): date impossibili, orari e
  durate impossibili o non normalizzati, intervalli incoerenti, riesami/validità scaduti, aggiornamenti oltre la frequenza
  dichiarata, eventi futuri presentati come avvenuti, scadenze di attività superate (distinte dal riesame del documento),
  tabelle con righe incomplete o disallineate («tabella ambigua»).
- **Valutazione** (prompt `requirement_analysis` v2.2.0): relazione documento–requisito PRIMA dello stato (PRIMARIO /
  SECONDARIO / CORRELATO / FUORI_AMBITO); controllo soggetto–azione–oggetto; tipo di evidenza (diretta, indiretta,
  dichiarazione); atto di approvazione (presa d'atto, redazione, pubblicazione… non sono approvazione) e competenza
  dell'approvatore; obblighi separati dalle raccomandazioni implementative.
- **Arbitro deterministico di pertinenza** (`key_overlap`, parole chiave dell'obbligo nelle evidenze): conferma
  «oggetto diverso» solo se le parole chiave dell'obbligo sono davvero assenti dal passaggio citato, e vale solo per
  elementi dichiarati pienamente presenti (blocca i falsi positivi, non crea falsi negativi); un elemento dato per
  mancante ma con una frase pertinente citata (≥50% delle parole chiave) — o, nel documento giusto, un passaggio
  mostrato che ne contiene ≥60% — è parziale, mai «mancante». Una dichiarazione prova una regola scritta (una
  politica la dichiara), non un atto: indebolisce solo gli elementi di approvazione/adozione.
- **Limitazioni dichiarate**: se il requisito chiede completezza (elenco, inventario, «tutti») e il documento dichiara
  esclusioni o eccezioni («escluso», «senza ulteriore registrazione», «solo quando», «a discrezione»…), non può essere
  CONFORME; le frasi sono mostrate nel risultato e nel report.
- **Requirements Engine v2** (regole in testa a `engine.py`): PRIMARIO solo se lo assegna il catalogo; in analisi di
  singolo documento CORRELATO/FUORI_AMBITO → NON_DETERMINABILE con «Verificare/creare/aggiornare il documento previsto
  dal catalogo: …» (mai MANCANTE, nessun testo da aggiungere al documento sbagliato); evidenza su un oggetto diverso,
  sole dichiarazioni o tabella ambigua non coprono un elemento; approvazione non dimostrata o futura → niente CONFORME;
  requisiti su aggiornamento/periodicità con validità scaduta → niente CONFORME, e un documento previsto esistente ma
  scaduto è PARZIALE, non MANCANTE; affidabilità alta/media/bassa e revisione umana obbligatoria nei casi dubbi.
- **Regressione con documenti volutamente fallaci** (`tests/evaluation/fallacious/`, `regression_cases.toml`, separata dai
  prompt di produzione): `python scripts/evaluate_analysis.py --regression` esegue l'intera pipeline su una copia del
  database e controlla classificazione, anomalie, relazioni, stati e violazioni di sicurezza; include il test di
  accettazione GOV-05.

## Valutazione della qualità (Fase 11)

La qualità è misurata **separatamente per componente** (§52), così un problema di retrieval non viene confuso con un
problema dell'LLM. Dataset in `backend/tests/evaluation/`, ogni esecuzione salvata in `data/evaluations/*.json` per il
confronto nel tempo (dopo un cambio di prompt, modello, soglia).

| Componente | Comando | Dataset | Metriche | Misura 30/09/2026 |
|---|---|---|---|---|
| Retrieval normativo | `make eval-retrieval` | `retrieval_cases.toml` (22 casi: requisiti e documenti attesi, requisiti/documenti vietati) | hit@1/3/k, MRR, doc@k, violazioni | ibrido hit@1 0,86, hit@6 1,00, MRR 0,92, doc@k 1,00, 0 violazioni |
| Requisiti pertinenti | `make eval-discovery` | `discovery_cases.toml` + `documents/` (politica accessi, procedura incidenti, regolamento mensa) | recall dei requisiti attesi, violazioni | recall 1,00, 0 violazioni (22 / 12 / 0 candidati) |
| Esiti (LLM + motore) | `make eval-assessment` | `assessment_cases.toml` (12 casi con evidenze **fisse**, stato atteso, stati accettabili e **vietati**) | accuratezza LLM e finale, violazioni di sicurezza, citazioni verificate, dati inventati | finale 0,83, accettabili 11/12, **0 violazioni di sicurezza**, citazioni 0,88, 0 dati inventati (identico su esecuzioni ripetute) |
| Flusso completo | `make test-e2e` | `documents/procedura_incidenti.md` | criteri §60 passi 14–27 | superato (~2 min) |

I cancelli di qualità (`tests/evaluation/test_*_quality.py`, `pytest -m integration`) falliscono se le metriche scendono
sotto le soglie; la **violazione di sicurezza** (concludere CONFORME quando un elemento manca) ha soglia zero.

Cosa ha fatto emergere la valutazione (e cosa è stato corretto):
- con il prompt v1.1.0 Qwen trasformava gli altri punti della stessa misura (presenti tra le fonti S) in elementi del
  requisito, giudicando PARZIALI documenti conformi (accuratezza 0,58). Prompt v1.2.0: gli elementi derivano solo dal
  testo del punto e citano la parte del requisito da cui derivano; gli elementi non ancorati sono «fuori ambito» e il
  motore non li conta (0,83);
- il motore non deve concludere NON_DETERMINABILE se nessun elemento è ancorato (ora li considera tutti);
- ogni finding mostra sempre la fonte normativa: se il modello non ne cita una verificabile, il sistema aggiunge la fonte
  del requisito recuperata (segnalato come `regulatory_source_added`).

- **Riproducibilità**: senza seed Qwen dava esiti diversi tra esecuzioni con lo stesso input (il cancello di qualità
  passava o falliva a caso). Con `LLM_SEED=42` (default, registrato nei parametri di ogni analisi) stesso input, modello
  e macchina producono la stessa risposta: le analisi sono ripetibili e i cancelli stabili.

Limite noto: su evidenze molto sintetiche Qwen tende a essere più severo del necessario (es. backup notturni senza copia
offline → MANCANTE invece di PARZIALE). L'errore è sempre dal lato prudente e il caso resta nel dataset come riferimento.

## Interfaccia utente

Pensata per chi non è esperto di NIS2 né di intelligenza artificiale:

- **Marchio Globsit**: logo (dal sito ufficiale globsit.com, in `frontend/public/brand/`; la variante per sfondo scuro è
  ricavata dal logo originale mantenendo i colori del marchio) e palette bianco / nero / arancione, anche nel report
  stampabile. L'arancione pieno (#EC8219) è usato per pulsanti ed evidenze; per testi e link su bianco una tonalità più
  scura, per la leggibilità (contrasto WCAG AA).
- **Tema chiaro / scuro**: pulsante in basso nella barra laterale; la scelta resta memorizzata nel browser (al primo
  accesso segue l'impostazione del sistema).
- **Linguaggio semplice**: voci di menu per compiti («Nuova analisi», «Le mie analisi», «Report», «Normativa»,
  «Requisiti NIS2»); pagina iniziale con i 3 passi e il loro stato; analisi guidata da una barra dei passi e da un
  riquadro «cosa fare adesso»; i dettagli tecnici (tracciabilità, audit, parser) sono chiusi in sezioni «Dettagli tecnici».
- **Suggerimenti «?»**: accanto al titolo di ogni pagina e delle sezioni principali; si aprono passando il mouse o con la
  tastiera (Tab) e spiegano in breve a cosa serve la sezione.

## Troubleshooting

| Sintomo | Causa / rimedio |
|---|---|
| `ollama: error` in dashboard | Ollama non avviato: aprire l'app Ollama o `ollama serve`. Verificare `OLLAMA_BASE_URL`. |
| `llm_model: not_installed` | `ollama pull qwen3.5:9b` (o il valore di `LLM_MODEL`). |
| `qdrant: error` | `docker compose up -d qdrant`; controllare `docker compose logs qdrant`. Docker Desktop deve essere avviato. |
| Frontend: "Backend non raggiungibile" | Backend non avviato su :8000 (`make backend`). |
| Porta 5173/8000 occupata | Chiudere l'altro processo (`lsof -i :8000`) o cambiare porta (`API_PORT`, `VITE_BACKEND_URL`). |
| Risposte LLM lente / swap | Chiudere altre app pesanti; ridurre `LLM_NUM_CTX`; evitare altri modelli caricati (`ollama ps`, `ollama stop <modello>`). |
| `Database reachable; migrations not applied yet` | Applicare le migrazioni: `make migrate`. |
| Fonte in `FAILED` con "Indicizzazione non riuscita" | Ollama o Qdrant non raggiungibili al momento dell'indicizzazione: avviarli e premere "Indicizza". |
| Indice "da ricostruire" | È cambiato `EMBEDDING_MODEL`: `make kb-reindex` o "Ricostruisci indice". |
| Fonte in `FAILED` / `OCR_REQUIRED` | Leggere il messaggio nella pagina della fonte; per le scansioni serve un PDF con testo. Dopo la correzione: "Rielabora" o nuova versione. |
| Caricamento rifiutato `DUPLICATE_DOCUMENT` | Il file è già presente: il messaggio indica fonte e versione. |
