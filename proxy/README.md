# gushi-wechat-proxy

WeChat draft proxy service running on Render free tier. Provides a fixed egress
IP that can be added to the WeChat official account IP whitelist, solving the
GitHub Actions runner IP rotation problem.

## Architecture

```
GitHub Actions  ──POST──>  Render (gushi-wechat-proxy)  ──POST──>  WeChat API
                              (fixed IP, whitelisted)
```

## Deploy on Render

1. Create a new **Web Service** on Render, connect this repository.
2. Runtime: **Python 3**
3. Build command: `pip install -r requirements.txt`
4. Start command: `gunicorn app:app`
5. Add environment variables:
   - `WECHAT_APP_ID` — your WeChat official account AppID
   - `WECHAT_APP_SECRET` — your WeChat official account AppSecret
6. Note the service URL (e.g. `https://gushi-wechat-proxy.onrender.com`).

## Endpoints

- `GET /health` — health check (returns `{"status":"ok"}`), use for ping-pong wake-up.
- `POST /draft` — create a WeChat draft. Body:
  ```json
  {
    "title": "......",
    "content": "......",
    "cover_media_id": "......"
  }
  ```

## Keep Alive

Render free tier spins down idle web services. The proxy client
(`scripts/wechat_draft.py --mode proxy`) sends a light `GET /health` request
before each `POST /draft` to wake the service up on demand — no scheduled
cron job is needed.

If you prefer to keep the service warm proactively, add a cron (e.g. GitHub
Actions or cron-job.org) to `GET /health` every 10–15 minutes.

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
