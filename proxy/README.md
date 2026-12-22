# gushi-wechat-proxy

WeChat draft proxy service running on Render free tier. Provides a fixed egress
IP that can be added to the WeChat official account IP whitelist, solving the
GitHub Actions runner IP rotation problem.

## Architecture

```
GitHub Actions
   └─ GET  /health          (wake up Render free service on demand)
   └─ POST /draft  ──JSON──> Render (fixed IP)  ──POST──> WeChat draft/add API
                              (WECHAT_APP_ID / WECHAT_APP_SECRET)
```

The proxy owns the WeChat app credentials and calls the WeChat API from a fixed
egress IP. GitHub Actions only needs to POST title/content/cover_media_id to
`/draft`.

## Endpoints

- `GET /health` — health check (returns `{"status":"ok"}`). Called by the client
  before each draft submission to wake up the Render free service on demand.
- `POST /draft` — create a WeChat draft. Body:
  ```json
  {
    "title": "固始生活 · 2026-12-22",
    "content": "<html>......</html>",
    "cover_media_id": "MEDIA_ID"
  }
  ```

## Deploy on Render

1. Create a new **Web Service** on Render, connect this repository.
2. Runtime: **Python 3**
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn app:app`
5. Environment variables:
   - `WECHAT_APP_ID` — your WeChat official account AppID
   - `WECHAT_APP_SECRET` — your WeChat official account AppSecret
6. Note the service URL (e.g. `https://gushi-wechat-proxy.onrender.com`).

## Use from GitHub Actions

In `.github/workflows/digest.yml`, change the `draft` job to call the proxy:

```yaml
- name: Sync to WeChat via proxy
  env:
    WECHAT_MODE: proxy
    WECHAT_PROXY_URL: ${{ secrets.WECHAT_PROXY_URL }}
    WECHAT_PROXY_TOKEN: ${{ secrets.WECHAT_PROXY_TOKEN }}
  run: |
    python scripts/wechat_draft.py --mode proxy --proxy-url "$WECHAT_PROXY_URL" --proxy-token "$WECHAT_PROXY_TOKEN" dist/edition.json
```

## Local Testing

```bash
pip install -r requirements.txt
gunicorn app:app
# Then in another terminal:
curl -X POST http://localhost:10000/draft \
  -H "Content-Type: application/json" \
  -d '{"title":"Test","content":"Hello","cover_media_id":""}'
```
