# Prompts

Prompt templates live here as versioned Markdown files, never hardcoded in Python services.

Planned (introduced in the phases that use them):

| File | Phase |
|---|---|
| `document_classification.md` | 7 |
| `query_expansion.md` | 5 |
| `requirement_extraction.md` | 6 |
| `requirement_analysis.md` | 8 |
| `report_summary.md` | 10 |

Each file will start with a front-matter header (`id`, `version`, `description`).
The version used for every analysis is recorded in the `prompt_versions` table (Phase 3+).
