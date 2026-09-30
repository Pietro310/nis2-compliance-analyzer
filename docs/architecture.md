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
