# Gushi Life

A daily local-news digest for Gushi County.

It searches across multiple LLM providers with fallback chains, normalizes and deduplicates leads, drafts evidence-checked stories, selects a cover image, and exports a WeChat-ready edition automatically.

## Pipeline

![Gushi Life pipeline](assets/pipeline.svg)

1. **Search** — collect leads from Qianfan, fallback LLM providers, and fixed sources.
2. **Normalize** — prefetch incomplete leads, then normalize with one OpenRouter request and Kilo fallback.
3. **Editorial** — select candidates, draft stories, validate source evidence, and remove duplicates.
4. **Cover** — select an image from the final stories' article pages, falling back to `assets/covers/`.
5. **Export** — produce preview HTML, WeChat HTML, review notes, edition JSON, and story history.

## Requirements

- Python 3.12+
- `beautifulsoup4>=4.12,<5`
- `requests>=2.32,<3`

```bash
python -m pip install -r requirements.txt
```
