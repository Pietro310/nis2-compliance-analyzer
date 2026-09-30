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
| 3 | Knowledge Base + schema DB metadata | da fare |
| 4 | Chunking + embedding + ingestione Qdrant | da fare |
| 5 | Retrieval ibrido + debug retrieval | da fare |
| 6 | Catalogo requisiti | da fare |
| 7 | Analisi documento aziendale | da fare |
| 8 | Analisi LLM strutturata | da fare |
| 9 | Requirements Engine | da fare |
| 10 | Report + frontend risultati | da fare |
| 11 | Test (RAG evaluation) | da fare |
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
make setup            # crea backend/.venv, installa backend e frontend, copia .env.example -> .env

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
make test               # unit test, nessun servizio esterno richiesto
make test-integration   # test contro Ollama e Qdrant reali + parsing dei file in knowledge-base/
make lint               # ruff + typecheck TypeScript
```

## Struttura

```
.
├── backend/
│   ├── app/
│   │   ├── api/              # router FastAPI (solo HTTP, nessuna logica)
│   │   ├── core/             # config, logging, errori, database, composition root
│   │   ├── models/           # modelli ORM SQLAlchemy (Fase 3)
│   │   ├── schemas/          # modelli Pydantic dell'API
│   │   ├── services/
│   │   │   ├── llm/          # OllamaClient (unico punto di accesso HTTP a Ollama) + LLMProvider
│   │   │   ├── embeddings/   # EmbeddingProvider + OllamaEmbeddingProvider
│   │   │   ├── rag/          # VectorStore + QdrantVectorStore (retrieval: Fase 5)
│   │   │   ├── parsers/      # DocumentParser + PDF/DOCX/XLSX/TXT/MD, detection, OCR interface
│   │   │   ├── system/       # health/readiness
│   │   │   └── requirements/ analysis/ reports/   # fasi successive
│   │   ├── repositories/     # accesso dati (Fase 3)
│   │   ├── prompts/          # prompt versionati in Markdown
│   │   └── main.py
│   ├── alembic/              # migrazioni DB
│   ├── tests/{unit,integration,evaluation}/
│   └── requirements*.txt
├── frontend/src/{components,pages,services,types,hooks,utils}
├── data/{knowledge_base,uploads,processed,reports,temp}/   # dati runtime (esclusi da git)
├── qdrant_storage/           # persistenza Qdrant (esclusa da git)
├── knowledge-base/           # cartella sorgente delle fonti fornite dall'utente (esclusa da git)
├── scripts/{verify_environment,inspect_document}.py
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

## Knowledge Base

La cartella `knowledge-base/` contiene le fonti normative fornite (PDF e XLSX ACN/NIS2); tutte vengono
già lette correttamente dai parser (test di regressione: `make test-integration`).
L'ingestione (chunking → embedding → Qdrant) arriverà nelle Fasi 3–4 tramite la sezione
"Knowledge Base" dell'interfaccia e lo script `scripts/ingest_kb.py`. Fino ad allora la dashboard mostra
"Knowledge Base non configurata".

## Troubleshooting

| Sintomo | Causa / rimedio |
|---|---|
| `ollama: error` in dashboard | Ollama non avviato: aprire l'app Ollama o `ollama serve`. Verificare `OLLAMA_BASE_URL`. |
| `llm_model: not_installed` | `ollama pull qwen3.5:9b` (o il valore di `LLM_MODEL`). |
| `qdrant: error` | `docker compose up -d qdrant`; controllare `docker compose logs qdrant`. Docker Desktop deve essere avviato. |
| Frontend: "Backend non raggiungibile" | Backend non avviato su :8000 (`make backend`). |
| Porta 5173/8000 occupata | Chiudere l'altro processo (`lsof -i :8000`) o cambiare porta (`API_PORT`, `VITE_BACKEND_URL`). |
| Risposte LLM lente / swap | Chiudere altre app pesanti; ridurre `LLM_NUM_CTX`; evitare altri modelli caricati (`ollama ps`, `ollama stop <modello>`). |
| `Database reachable; migrations not applied yet` | Normale in Fase 1 (nessuna tabella ancora). Dalla Fase 3: `make migrate`. |
