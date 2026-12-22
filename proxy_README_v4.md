# gushi-wechat-proxy

WeChat draft proxy running on Render. Provides a fixed egress IP that can be added to the WeChat official account IP whitelist, solving GitHub Actions runner IP rotation.

## Architecture

```
┌─────────────┐      POST /draft       ┌──────────────────┐      POST        ┌──────────────┐
│ GitHub      │ ──────────────────────►│ Render proxy     │ ───────────────► │ WeChat API   │
│ Actions     │                        │ (fixed IP,       │   draft/add      │              │
│ (draft job) │                        │ whitelisted)     │                  │              │
└─────────────┘                        └──────────────────┘                  └──────────────┘
       │                                                                  ▲
       │                                                                  │
       └───── GET /health (wake up on demand) ────────────────────────────┘
```

- **GitHub Actions**: builds the local news digest, then POSTs title/content to the proxy
- **Render proxy**: owns `WECHAT_APP_ID` / `WECHAT_APP_SECRET`, calls WeChat API from a fixed egress IP
- **WeChat API**: receives the draft from a whitelisted IP, no more `40164` errors from rotating GitHub Actions IPs
