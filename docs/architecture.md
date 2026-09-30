# Architettura

## Principi

1. **Local-first**: LLM ed embedding via Ollama locale, Qdrant locale, SQLite locale. Nessuna chiamata cloud.
2. **No magic**: nessun framework RAG (no LangChain/LlamaIndex). Ogni passo della pipeline è un servizio Python
   esplicito, testabile e ispezionabile.
3. **Astrazioni sostituibili**: il codice di business dipende da interfacce, non da implementazioni.
4. **Grounding e tracciabilità** prima di tutto (vedi specifica §24–§29, §41, §56).

## Astrazioni

| Interfaccia | Implementazione | File |
|---|---|---|
| `LLMProvider` | `OllamaLLMProvider` | `backend/app/services/llm/` |
| `EmbeddingProvider` | `OllamaEmbeddingProvider` | `backend/app/services/embeddings/` |
| `VectorStore` | `QdrantVectorStore` | `backend/app/services/rag/vector_store.py` |
| `DocumentParser` | `PdfParser`, `DocxParser`, `XlsxParser`, `TxtParser`, `MarkdownParser` | `backend/app/services/parsers/` |
| `OCRProvider` | `NoOCRProvider` (OCR non attivo nell'MVP) | `backend/app/services/parsers/ocr.py` |

Tutte le chiamate HTTP a Ollama passano da `OllamaClient` (timeout, retry controllati, mappatura errori,
log della durata). Le istanze sono costruite in un unico punto, `backend/app/core/dependencies.py`:
sostituire un'implementazione significa modificare solo quel file.

### Politica di retry di `OllamaClient`

- Errori di connessione: ritentati fino a `OLLAMA_MAX_RETRIES` con backoff lineare.
- HTTP 5xx: ritentati.
- HTTP 4xx: mai ritentati; 404 su un modello → `MODEL_NOT_INSTALLED`.
- Read timeout: non ritentato (raddoppierebbe solo l'attesa) → `LLM_REQUEST_FAILED`.
- Chiamate di health (`/api/version`, `/api/tags`): nessun retry, timeout breve.

### Embedding

- Batch configurabile (`EMBEDDING_BATCH_SIZE`).
- La dimensione del vettore è **misurata** dall'output del modello (`dimension()`), mai configurata.
  Un cambio di dimensione a runtime solleva un errore (indice da ricostruire).
- Qwen3-Embedding è instruction-aware lato query: `embed_query` antepone un'istruzione,
  `embed_documents` no.

### LLM

- Structured output tramite il parametro `format` (JSON schema) di Ollama.
- Thinking mode di Qwen disattivato di default (`LLM_THINK=false`): serve output strutturato, e la
  chain-of-thought non va conservata.
- `LLM_NUM_CTX`, `LLM_KEEP_ALIVE`, temperatura configurabili.

## Errori

Ogni errore esposto al client ha la forma:

```json
{ "error": { "code": "OLLAMA_UNAVAILABLE", "message": "…", "request_id": "…" } }
```

I codici sono l'enum `ErrorCode` (`backend/app/core/errors.py`). Le eccezioni non gestite restituiscono
`INTERNAL_ERROR` con un messaggio generico: il traceback va solo nel log, correlabile tramite `request_id`
(header `X-Request-ID`).

## Infrastruttura

- **Qdrant** in Docker (`qdrant/qdrant:v1.19.1`), porte legate a `127.0.0.1`, storage persistente in
  `./qdrant_storage`, telemetria disabilitata, limite memoria 2 GB.
- **Ollama** nativo su macOS (accesso alla GPU Metal).
- **SQLite** in `data/app.db`, WAL mode, foreign key attive; migrazioni Alembic (`render_as_batch` per SQLite).
  Lo strato DB è isolato in `core/database.py` per il futuro passaggio a PostgreSQL.

## Budget di memoria (16 GB)

| Componente | Circa |
|---|---|
| qwen3.5:9b Q4_K_M + contesto 8k | 7–8 GB |
| qwen3-embedding:0.6b Q8_0 | ~0.7 GB |
| Qdrant (limite) | ≤ 2 GB |
| Backend + frontend dev | < 1 GB |

Da qui `MAX_CONCURRENT_LLM_JOBS=1` di default.

## Parsing (Fase 2)

```
file ──► detect_file()  (magic bytes ≡ estensione; rifiuto cifrati/macro/legacy/zip-bomb/binari)
     ──► DocumentParser.parse()  ──► ParsedParts
     ──► ParserRegistry: + checksum SHA-256, parser/versione, durata ──► DocumentContent
```

`DocumentContent` è il contratto tra parsing e fasi successive (chunking, analisi, citazioni):

| Elemento | Contenuto |
|---|---|
| `blocks[]` | `heading` · `paragraph` · `list_item` · `table` · `sheet_row` · `footnote`, in ordine di lettura |
| `Block.location` | formato + breadcrumb + pagina/bbox (PDF) · indice paragrafo/tabella (DOCX) · righe (TXT/MD) · foglio/riga/range celle (XLSX) |
| `Block.identifiers` | codici normativi trovati nel testo (GV.OC-04, IS-1, POL-01, art. 21) |
| `sections[]` | albero delle sezioni (livello, numero, titolo, parent, breadcrumb) |
| `pages[]` / `sheets[]` | qualità del testo per pagina (OCR) · header e righe per foglio |
| `status` | `OK` · `PARTIAL` · `OCR_REQUIRED` (in questo caso nessun blocco) |

Il `DocumentBuilder` condiviso garantisce che tutti i formati producano sezioni e breadcrumb con la
stessa logica (stack dei livelli: un titolo di livello N chiude le sezioni di livello ≥ N).

Validazione sulle fonti reali: le misure e i punti estratti dagli Allegati 1 e 2 (PDF) coincidono al
100% con i fogli XLSX ufficiali ACN (37 misure/87 punti e 43 misure/116 punti),
verificato da `tests/integration/test_kb_parsing.py`.

## Knowledge Base e database (Fase 3)

Tabelle (migrazione Alembic `31d68d31fd30`):

| Tabella | Contenuto |
|---|---|
| `knowledge_documents` | fonte logica: `document_id` stabile, metadati, autorevolezza, applicabilità, attiva, validata, esclusioni dall'indice |
| `knowledge_versions` | file di una fonte: versione, checksum SHA-256 (unico), date di validità, stato pipeline, statistiche di parsing, nome file interno (UUID) |
| `audit_events` | registro append-only (tipo, entità, dettagli JSON, request_id); nessuna FK, sopravvive alle cancellazioni |

Vincoli nel DB: `document_id` unico; `(fonte, versione)` unico; checksum unico; al più una versione
`is_current` per fonte (indice unico parziale, valido per SQLite e PostgreSQL). I datetime sono sempre UTC
con offset esplicito (`UTCDateTime`). Le enum sono salvate come stringhe (nessuna migrazione per aggiungere valori).
Le altre tabelle della specifica §44 (requirements, analyses, findings, evidences, reports, prompt_versions,
settings) sono introdotte con migrazioni dedicate nelle fasi che le usano.

Flusso di caricamento:

```
upload ─► FileStorage.receive (stream su temp, limite dimensione, SHA-256)
       ─► detect_file (contenuto ≡ estensione, cifrati/macro/legacy/zip-bomb/PDF protetti rifiutati) + MIME
       ─► deduplicazione per checksum ─► file salvato come <uuid>.<ext> ─► record UPLOADED + audit
       ─► JobRunner (thread, fuori dalla richiesta) ─► KnowledgeParsePipeline:
            PARSING ─► ParserRegistry ─► data/processed/<version_id>.json ─► PARSED | OCR_REQUIRED | FAILED
            ─► promozione a versione corrente (solo se PARSED)
```

La coda è in-process: all'avvio le versioni rimaste `UPLOADED/PARSING` vengono rimesse in coda.
Il test `tests/unit/test_migrations.py` verifica che le migrazioni producano esattamente lo schema dei modelli.

## Indicizzazione (Fase 4)

```
PARSED ─► Chunker (struttura → chunk + citazioni + requirement_id) ─► cache embedding (modello, SHA-256)
       ─► OllamaEmbeddingProvider (batch, truncate=false) ─► Qdrant upsert (collection fisica dietro l'alias)
       ─► kb_chunks (SQLite) ─► INDEXED ─► promozione a versione corrente (vettori della precedente rimossi)
```

Tabelle (migrazione `9fad40eddf8c`): `vector_indexes` (registro collection: alias, versione, modello,
dimensione misurata, chunker, stato BUILDING/ACTIVE/RETIRED/FAILED), `kb_chunks` (testo e payload di ogni
chunk, anche delle versioni sostituite), `embedding_cache` (vettori float32 per modello + hash del testo).

Payload Qdrant indicizzati per i filtri: `document_id`, `version_id`, `authority_level`, `authority_rank`,
`active`, `usable_as_reference`, `document_type`, `source_type`, `entity_types`, `sectors`, `tags`,
`requirement_id`, `requirement_family`, `identifiers`, `issuer`, `embedding_model`, `index_version`, `chunk_index`.

I job di indicizzazione e rebuild girano su una coda dedicata a un solo worker (scritture Ollama/Qdrant
serializzate). Il rebuild registra l'indice BUILDING in modo sincrono prima di rispondere, poi lavora in
background; lo scambio dell'alias è un'unica richiesta atomica a Qdrant.

Validazione sulle fonti reali: 504 chunk per 10 fonti; ogni misura degli Allegati 1/2 ha il proprio
`requirement_id` (37/43); nessun chunk supera 900 token stimati; rebuild completo ~35 s a freddo, ~2 s con cache.

## Retrieval ibrido (Fase 5)

Migrazioni `d03fc98df75b` (tabella `retrieval_traces`, indice FTS5 `kb_chunks_fts`) e `6636b4c1bf1c`
(colonna `req` con il codice proprio del chunk). L'indice FTS5 è specifico di SQLite ed è creato solo dalle
migrazioni (ignorato dall'autogenerate tramite `include_object`); con PostgreSQL andrebbe sostituito da una
colonna `tsvector` dietro la stessa interfaccia `KeywordIndex`.

```
query ─► identificativi ─► RetrievalFilters ─┬─► Qdrant (qdrant_filter)        ─┐
                                              ├─► FTS5 BM25 (payload_matches)   ─┼─► RRF × autorevolezza ─► dedup ─► contesto [S1..Sn]
                                              └─► lookup requirement_id          ─┘            └─► retrieval_traces
```

Bacini di candidati (`RAG_SEMANTIC_TOP_K`, `RAG_KEYWORD_TOP_K` = 30) scelti misurando il set golden: ogni
misura esiste in ~4 copie (Allegati PDF 1/2 + XLSX), con 12 candidati si coprivano pochi requisiti distinti.

## Catalogo requisiti (Fase 6)

Migrazioni `fc0262341392` (`requirements`, `prompt_versions`, `background_jobs`) e `a259af90892a`
(`requirements.source_chunk_id`). Univocità `(requirement_id, variant)`.

```
XLSX ACN (dataset) ──► righe per punto/incidente ──┐
Allegati PDF (vincolanti) ──► citazione punto/chunk ─┴─► CatalogBuilder (deterministico, idempotente) ─► requirements
                                                             │
Requisito ─► prompt requirement_extraction ─► run_structured (Pydantic, 1 repair, semaforo LLM)
          ─► controllo di ancoraggio delle citazioni ─► elementi "da validare" ─► validazione umana
```

Infrastruttura LLM riusabile (Fasi 7–8): `services/llm/prompts.py` (prompt Markdown versionati, registrati
per hash), `services/llm/structured.py` (output strutturato validato, un tentativo di correzione, semaforo
`MAX_CONCURRENT_LLM_JOBS`), `services/job_store.py` (job persistenti con avanzamento e annullamento
cooperativo; i job interrotti da un riavvio sono marcati FAILED all'avvio).

Il parser PDF è passato a 1.0.2 (titoli di categoria lunghi "… (GV.SC): testo" separati correttamente):
le fonti sono state rielaborate e l'indice ricostruito (510 chunk).
