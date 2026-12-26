# Gushi Life

Gushi Life is a local news digest for Gushi County, Henan Province. Every day it collects publicly available reports about Gushi, screens and deduplicates them, and assembles about seven short local stories with an "On This Day" item. Each story keeps a link to its original report, and the build produces review material and WeChat-ready draft assets.

## Architecture

```mermaid
flowchart TD
    SRC[Public sources: search APIs, fixed sites, manual inbox] --> COL[Collection and article fetching]
    COL --> NORM[Normalization and field cleanup]
    NORM --> DEDUP[Deduplication and candidate selection]
    DEDUP --> EDIT[Editorial drafting and evidence checks]
    EDIT --> RENDER[Rendering and artifacts]
    RENDER --> WECHAT[Optional WeChat draft sync]

    HIST[Rolling story history] <--> DEDUP
    PROV[Provider layer: shared rate limiting and fallbacks] --> COL
    PROV --> EDIT
    PROV --> HIST
```

The project separates infrastructure, domain models, business services, and orchestration. External LLM and search providers sit behind a common provider interface; the editorial stage validates source evidence before stories are rendered, while the rolling history archive supplies cross-day repeat checks.
