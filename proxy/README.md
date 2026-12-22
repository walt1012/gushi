# gushi-wechat-proxy

WeChat draft proxy running on Render. Provides a fixed egress IP that can be added to the WeChat official account IP whitelist, solving GitHub Actions runner IP rotation.

## Architecture

```
GitHub Actions
   └─ GET /health        (wake up Render free service on demand)
   └─ POST /draft  ──JSON──> Render proxy (fixed IP)  ──POST──> WeChat draft/add API
                              (WECHAT_APP_ID / WECHAT_APP_SECRET)
```

- **GitHub Actions**: sends title/content to proxy
- **Render proxy**: owns WeChat credentials, calls WeChat API from fixed IP
- **WeChat API**: receives draft from whitelisted IP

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

## Deploy

Render Web Service:
- Build: `pip install -r requirements.txt`
- Start: `gunicorn app:app`
- Env: `WECHAT_APP_ID`, `WECHAT_APP_SECRET`, `WECHAT_PROXY_TOKEN`

## GitHub Actions

```yaml
- name: Sync to WeChat via proxy
  env:
    WECHAT_MODE: proxy
    WECHAT_PROXY_URL: ${{ secrets.WECHAT_PROXY_URL }}
    WECHAT_PROXY_TOKEN: ${{ secrets.WECHAT_PROXY_TOKEN }}
  run: python scripts/wechat_draft.py --mode proxy --proxy-url "$WECHAT_PROXY_URL" --proxy-token "$WECHAT_PROXY_TOKEN" dist/edition.json
```

## Local Testing

```bash
pip install -r requirements.txt
gunicorn app:app
curl -X POST http://localhost:10000/draft -d '{"title":"Test","content":"Hi","cover_media_id":""}'
```
