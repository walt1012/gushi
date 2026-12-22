# gushi-wechat-proxy

WeChat draft proxy running on Render. Provides a fixed egress IP that can be added to the WeChat official account IP whitelist, solving GitHub Actions runner IP rotation.

## Architecture

```
┌─────────────┐      POST /draft       ┌──────────────────┐      POST        ┌──────────────┐
│ GitHub      │ ──────────────────────►│ Render proxy     │ ───────────────► │ WeChat API │
│ Actions     │                        │ (fixed IP,       │   draft/add      │            │
│ (draft job) │                        │ whitelisted)     │                  │            │
└─────────────┘                        └──────────────────┘                  └──────────────┘
       │                                                                  ▲
       │                                                                  │
       └───── GET /health (wake up on demand) ────────────────────────────┘
```

- **GitHub Actions**: builds the digest, then POSTs title/content to the proxy
- **Render proxy**: owns `WECHAT_APP_ID` / `WECHAT_APP_SECRET`, calls WeChat API from a fixed egress IP
- **WeChat API**: receives the draft from a whitelisted IP, no more `40164` errors from rotating GH Actions IPs

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Health check. Called by the client before each draft submission to wake up the Render free service on demand. |
| `POST` | `/draft` | Create a WeChat draft. Body: `{"title": "...", "content": "...", "cover_media_id": "..."}` |

## Deploy on Render

1. Create a **Web Service** on Render, connect `https://github.com/walt1012/gushi-wechat-proxy`
2. Build command: `pip install -r requirements.txt`
3. Start command: `gunicorn app:app`
4. Environment variables: `WECHAT_APP_ID`, `WECHAT_APP_SECRET`

## Use from GitHub Actions

```yaml
- name: Sync to WeChat via proxy
  env:
    WECHAT_MODE: proxy
    WECHAT_PROXY_URL: ${{ secrets.WECHAT_PROXY_URL }}
    WECHAT_PROXY_TOKEN: ${{ secrets.WECHAT_PROXY_TOKEN }}
  run: python scripts/wechat_draft.py --mode proxy --proxy-url "$WECHAT_PROXY_URL" --proxy-token "$WECHAT_PROXY_TOKEN" dist/edition.json
```

The proxy client sends `GET /health` first to wake the service, then `POST /draft` to create the draft. No scheduled cron job needed.
