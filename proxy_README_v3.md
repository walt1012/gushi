# gushi-wechat-proxy

WeChat draft proxy running on Render. Provides a fixed egress IP that can be added to the WeChat official account IP whitelist, solving GitHub Actions runner IP rotation.

## Architecture

```
GitHub Actions
   └─ GET /health        (wake up Render free service on demand)
   └─ POST /draft  ──JSON──> Render proxy (fixed IP)  ──POST──> WeChat draft/add API
                              (WECHAT_APP_ID / WECHAT_APP_SECRET)
```

The proxy owns the WeChat app credentials and calls the WeChat API from a fixed
egress IP that can be whitelisted. GitHub Actions only needs to POST
title/content/cover_media_id to `/draft`.

## Endpoints

- **GET** `/health` — health check (returns `{"status":"ok"}`). Called by the client
  before each draft submission to wake up the Render free service on demand.
- **POST** `/draft` — create a WeChat draft. Body:
  ```json
  {
    "title": "固始生活 · 2026-12-22",
    "content": "<html>......</html>",
    "cover_media_id": "MEDIA_ID"
  }
  ```
