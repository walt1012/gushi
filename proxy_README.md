# gushi-wechat-proxy

WeChat draft proxy running on Render. Provides a fixed egress IP for WeChat API whitelisting, solving GitHub Actions runner IP rotation.

## Architecture

```
GitHub Actions ──POST /draft──> Render proxy (fixed IP) ──POST──> WeChat API
                                                └─ GET /health  (wake-up)
```

- **GitHub Actions**: sends title/content to proxy
- **Render proxy**: owns WeChat credentials, calls WeChat API from fixed IP
- **WeChat API**: receives draft from whitelisted IP

## Endpoints

- **GET** `/health` — wake up service on demand (Render free tier)
- **POST** `/draft` — create WeChat draft:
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
- Env: `WECHAT_APP_ID`, `WECHAT_APP_SECRET`

## GitHub Actions

```yaml
- name: Sync to WeChat via proxy
  env:
    WECHAT_MODE: proxy
    WECHAT_PROXY_URL: ${{ secrets.WECHAT_PROXY_URL }}
    WECHAT_PROXY_TOKEN: ${{ secrets.WECHAT_PROXY_TOKEN }}
  run: python scripts/wechat_draft.py --mode proxy --proxy-url "$WECHAT_PROXY_URL" --proxy-token "$WECHAT_PROXY_TOKEN" dist/edition.json
```

## Local

```bash
pip install -r requirements.txt
gunicorn app:app
curl -X POST http://localhost:10000/draft -d '{"title":"Test","content":"Hi"}'
```
