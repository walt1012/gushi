# Gushi Life

Gushi Life collects local news from Gushi County and assembles about seven short stories each day. Every story links to its original report. An On This Day item closes the edition. The web preview includes a local cover photo, a masthead, and a linked table of contents.

## Information Collection

Gushi Life gathers Gushi County-related reports from multiple channels every day:

- **Fixed sources**: Local news feeds configured in `assets/sources.json` (county news, finance, government procurement, national and provincial outlets), collecting reports from the past seven days with a publication date and article text.
- **Baidu Qianfan Search**: Covers the open web, public WeChat articles on `mp.weixin.qq.com`, and public Douyin pages on `douyin.com`. Two rotating topics each day, with social leads triggering up to two follow-up topics combined into one web search. When Qianfan is unavailable, failed queries are batched into a merged search call on Kilo or OpenRouter.
- **On This Day**: Groq generates candidate events for the current month and day, with Kilo as a fallback. The pipeline randomly selects one candidate and displays its year and event.

Each provider has its own free-tier rate limit and a cap of 16 calls / 180 seconds per build. A typical build sends about four news queries, one follow-up query, and one history query.

## Content Processing (Digest)

Raw search hits and fixed-source leads go through a normalization and editing pipeline:

1. **Normalization**: Leads are normalized into consistent structured records by Cloudflare Workers AI, with Kilo as a fallback. Original fields and full article text are preserved when the model shortens them; omitted leads are kept. If normalization returns nothing, the build fails loudly instead of falling back to raw records.
2. **Deduplication**: Remove duplicate links, titles, and near-identical articles; distinguish projects with shared procurement titles; interleave sources into up to 30 candidates. Unreadable articles are excluded.
3. **Filtering**: Remove routine meetings and commentary; group snow removal coverage; limit procurement stories. Douyin posts and unreadable pages are excluded.
4. **Editing**: The editor model ranks candidates by relevance, freshness, and variety, selecting up to seven distinct stories, each with a matching source excerpt and original link. Two reserves are available for the seven slots. Every evidence excerpt is checked against the source body.
5. **Model fallback**: Kilo is the primary editor model. On errors, rate limits, or incomplete results, remaining slots fall back to Google AI Studio, then OpenRouter.

Repeat checks compare against stories selected in the past 30 days. If all stories are repeats, WeChat sync is skipped without raising an editorial alert.

## Output Artifacts

Each build produces the following files, downloadable from the Action run's Artifacts:

- **preview.html**: Full web preview with cover photo, masthead, story text, and table of contents.
- **wechat.html**: Draft content ready to copy into the WeChat Official Accounts editor.
- **review.md**: Review notes listing source links, excerpts, and editorial decisions.
- **candidates.json**: Candidate list recording the source and selected model for each candidate.
- **cover.jpg** and **edition.json**: Used for WeChat draft sync.

## Covers

`assets/covers.json` contains `rotation` (the fixed cover pool), `weeks` (week start date to filenames), `weekly_photos` (metadata for the latest weekly batch), and `demo` (local sample metadata). `scripts/update_covers.py` downloads new covers atomically and replaces only weekly files; it keeps rotation files and never deletes existing covers when downloads fail.

## Workflows

- `digest.yml`: Daily build, tests, artifact upload, and WeChat draft sync.
- `weekly-covers.yml`: Weekly refresh of Wikimedia Commons cover photos via `scripts/update_covers.py`.
- `urgent-email.yml`: Sends an email when the daily build fails.

## Development

```bash
python -m pip install -r requirements.txt
PYTHONPATH=src python -m unittest discover -s tests -v
ruff check src tests scripts
```
