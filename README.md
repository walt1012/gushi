# Gushi Life

Gushi Life collects local news from Gushi County and assembles about seven short stories each day. Every story links to its original report. An On This Day item closes the edition. The web preview includes a local cover photo, a masthead, and a linked table of contents.

## Information Collection

Gushi Life gathers Gushi County-related reports from multiple channels every day:

- **Fixed sources**: Five local news feeds (Henan County Economy Network Xinyang Channel, Dahe Caifang Gushi Channel, Henan Government Procurement Network Gushi Column, CRI Online Henan Channel, China Education Online Henan Station), collecting reports from the past seven days with a publication date and article text.
- **Baidu Qianfan Search**: Covers the open web, public WeChat articles on `mp.weixin.qq.com`, and public Douyin pages on `douyin.com`. Two rotating topics each day, with social leads triggering up to two follow-up web searches.
- **On This Day**: Qianfan searches for historical events on the same month and day in earlier years, and verifies them against source pages.

News and history searches share a budget of 23 requests per build.

## Content Processing (Digest)

Raw search hits go through a deduplication and editing pipeline:

1. **Deduplication**: Remove duplicate links, titles, and near-identical articles; distinguish projects with shared procurement titles; interleave sources into up to 30 candidates.
2. **Filtering**: Remove routine meetings and commentary; group snow removal coverage; limit procurement stories. Douyin posts and unreadable pages are excluded.
3. **Editing**: The editor model ranks candidates by relevance, freshness, and variety, selecting up to seven distinct stories, each with a matching source excerpt and original link. Two reserves are available for the seven slots.
4. **Model fallback**: Kilo is the primary editor model. On errors, rate limits, or incomplete results, it falls back to Google AI Studio, then OpenRouter as the final fallback.

Implementation is organized under `gushi/`: `common/` owns shared text, URL, time, path, and environment helpers; `search/` owns provider adapters, query scheduling, and safe article retrieval; `digest/` owns edition selection, notices, history, and rendering; `publishing/` owns the WeChat client and draft flow; and `maintenance/` owns scheduled repository updates. The original root-level CLI script names remain as compatibility entry points.

Repeat checks compare against stories selected in the past 30 days. If all stories are repeats, WeChat sync is skipped without raising an editorial alert.

## Output Artifacts

Each build produces the following files, downloadable from the Action run's Artifacts:

- **preview.html**: Full web preview with cover photo, masthead, story text, and table of contents.
- **wechat.html**: Draft content ready to copy into the WeChat Official Accounts editor.
- **review.md**: Review notes listing source links, excerpts, and editorial decisions.
- **candidates.json**: Candidate list recording the source and selected model for each candidate.
- **cover.jpg** and **edition.json**: Used for WeChat draft sync.
