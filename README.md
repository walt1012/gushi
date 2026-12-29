# Gushi Life

A daily local-news digest for Gushi County.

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
- Provider API keys: `QIANFAN_API_KEY`, `OPENROUTER_API_KEY`, `KILO_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `CLOUDFLARE_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`
- Optional WeChat sync: `WECHAT_PROXY_URL`, `WECHAT_PROXY_TOKEN`

```bash
python -m pip install -r requirements.txt
```
