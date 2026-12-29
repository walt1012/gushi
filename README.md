# Gushi Life

Gushi Life is an automated local-news digest for Gushi County, Henan Province. It collects public reports, normalizes and deduplicates candidates, drafts a daily set of local stories with source evidence, and produces review and WeChat-ready artifacts.

## Features

- **Multi-source discovery**: Qianfan search with OpenRouter/Kilo fallback, fixed HTML feeds, and manually maintained inbox items.
- **Structured normalization**: incomplete leads are enriched from their source pages, then normalized by a single OpenRouter LLM pass with Kilo fallback.
- **Grounded editorial drafting**: candidate stories are drafted with a source excerpt and evidence checks before entering an edition.
- **Cross-day deduplication**: recent published stories are filtered at the end of the search phase so repeats do not reach editorial.
- **Dynamic cover selection**: the cover is selected from images found on the final stories' article pages, falling back to the curated cover catalog.
- **Reviewable outputs**: each build produces an HTML preview, WeChat HTML, review notes, candidate audit data, and edition metadata.
- **Weekly cover refresh**: a scheduled workflow maintains the fallback cover catalog from multiple free image sources.
- **WeChat integration**: an optional proxy service handles draft creation from a stable, whitelistable egress IP.

## Pipeline

```mermaid
flowchart LR
    SEARCH[Search<br/>Qianfan, fallback LLM, fixed sources] --> DEDUP[History dedupe<br/>last 14 days]
    DEDUP --> NORMALIZE[Normalize<br/>prefetch + one LLM pass]
    NORMALIZE --> EDITORIAL[Editorial<br/>candidates, drafting, evidence checks]
    EDITORIAL --> COVER[Cover<br/>article image or catalog fallback]
    COVER --> EXPORT[Export<br/>HTML, WeChat, review, audit]
    EXPORT --> WECHAT[Optional WeChat draft sync]
```

| Stage | Responsibility |
| --- | --- |
| Search | Collect candidates from Qianfan, LLM fallback providers, and fixed HTTP sources. |
| History dedupe | Exclude leads matching stories published in the previous 14 days, excluding the current day. |
| Normalize | Prefetch incomplete leads, fill required fields, and normalize the batch into structured records. |
| Editorial | Select candidates, build a pool, draft stories, validate evidence, and reject duplicates. |
| Cover | Fetch article pages, extract suitable images, and save `cover.jpg`; fall back to `assets/covers/`. |
| Export | Render artifacts and write edition metadata and rolling story history. |

## Project Structure

```text
.
├── assets/                  # Cover catalog and HTML templates
├── scripts/
│   ├── digest.py            # Build an edition
│   ├── update_covers.py     # Refresh weekly cover catalog
│   └── wechat_draft.py      # Create a WeChat draft via proxy
├── src/gushi/
│   ├── infra/               # Configuration, providers, utilities, rendering
│   ├── models/              # Notices, leads, story index
│   ├── pipeline/            # Phase orchestration and export
│   └── services/            # Search, normalization, editorial, fetching, covers
└── tests/                   # Unit tests
```

## Requirements

- Python 3.12+
- Dependencies: `beautifulsoup4`, `requests`

```bash
python -m pip install -r requirements.txt
```

## Configuration

Set the required provider keys in the environment or through GitHub Actions secrets.

| Variable | Purpose |
| --- | --- |
| `QIANFAN_API_KEY` | Primary search provider |
| `OPENROUTER_API_KEY` | Search fallback and normalize primary |
| `KILO_API_KEY` | Search and normalize fallback |
| `GEMINI_API_KEY` | Editorial provider |
| `GROQ_API_KEY` | History search |
| `CLOUDFLARE_API_KEY` | History search fallback |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account identifier |
| `EDITORIAL_PROVIDER_ORDER` | Optional comma-separated editorial provider order |
| `WECHAT_PROXY_URL` | WeChat proxy base URL |
| `WECHAT_PROXY_TOKEN` | WeChat proxy authentication token |
| `GITHUB_REPOSITORY` / `GH_TOKEN` | Story history restore in workflow |

## Local Development

Build an edition for a specific date:

```bash
PYTHONPATH=src python scripts/digest.py --date 2026-12-29
```

Use a custom output directory:

```bash
PYTHONPATH=src python scripts/digest.py --out dist --story-history story-history.json
```

Run tests and lint:

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
ruff check src/ tests/ scripts/
```

Refresh the cover catalog:

```bash
python scripts/update_covers.py
```

## Output Artifacts

A successful build writes the following files into `dist/`:

| File | Description |
| --- | --- |
| `preview.html` | Browser preview of the completed edition |
| `wechat.html` | HTML body prepared for WeChat |
| `edition.json` | Edition metadata and article payload |
| `review.md` | Editorial review notes and source context |
| `candidates.json` | Candidate and selection audit trail |
| `cover.jpg` | Cover image selected for the edition |
| `story-history.json` | Rolling history for repeat detection |

## GitHub Actions

- **Daily Gushi Life** (`.github/workflows/digest.yml`): runs daily at 02:00 UTC, restores history, builds the edition, and optionally syncs a WeChat draft.
- **Weekly Covers** (`.github/workflows/weekly-covers.yml`): refreshes `assets/covers.json` and the cover catalog on a weekly schedule.
- **Urgent Email** (`.github/workflows/urgent-email.yml`): reusable notification workflow invoked when the daily build or draft job fails.

## Related Service

The WeChat draft sync uses the companion `gushi-wechat-proxy` service, which exposes a small HTTP API for media upload and draft creation from a fixed egress IP.
