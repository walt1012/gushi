# Gushi Life

Gushi Life collects local news from Gushi County and uses the Kilo API (primary), Google AI Studio, and OpenRouter (fallback) to assemble about seven short stories each day. Every story links to its original report. An On This Day item closes the edition. The web preview includes a local cover photo, a masthead, and a linked table of contents.

## Set up on GitHub

1. Put the project files in the root of the repository's default branch, including `.github/workflows/digest.yml`.
2. In **Settings → Secrets and variables → Actions**, add `KILO_API_KEY` for primary editing, `GEMINI_API_KEY` and `OPENROUTER_API_KEY` as fallbacks, and `QIANFAN_API_KEY` for search as separate repository secrets. [Kilo API](https://kilo.ai) · [Google AI Studio keys](https://aistudio.google.com/apikey) · [Baidu Qianfan search](https://cloud.baidu.com/doc/qianfan/s/nmweljpt3) · [GitHub Actions secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) · [OpenRouter free models](https://openrouter.ai/openrouter/free)
3. Open **Actions → Gushi Life → Run workflow** and use the default inputs to collect live reports. The workflow is scheduled for 07:17 China Standard Time (UTC+8) every day. [GitHub Actions schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

Download the `gushi-digest-*` archive from the run's **Artifacts**. Open `preview.html` to see the complete layout, open `wechat.html` to copy the article, and read `review.md` to verify source links and excerpts. Use `candidates.json` to see the shortlist and which reports were selected. The archive also includes the issue's `cover.jpg` and the `edition.json` payload for WeChat draft sync.

Live editions use a different photo of Gushi for each day of a prepared week and use the photo rotation when a weekly batch is unavailable. Rebuilding an issue on the same date keeps its photo. Each issue includes the photographer's name, the year, and the license. The demo uses the original Shi River photo.

## Urgent notifications

If eligible public reports need editing and neither Google AI Studio nor OpenRouter nor Kilo produces a usable story, the build saves the review files, blocks WeChat sync, and fails. Missing API keys count as unavailable providers. A partial edition, a successful fallback, an empty shortlist, and demo runs do not trigger this alert.

On the default branch a separate job opens one public issue per failed run with an `[URGENT]` subject, a link to the run, and an @mention of the repository owner. Enable Issues and select **Email** for **Participating, @mentions and custom** in [GitHub notification settings](https://github.com/settings/notifications). GitHub controls email delivery and the recipient's mail client controls the importance flag. The alert uses the built-in workflow token and excludes draft text, credentials, and API responses.

## Scheduled maintenance

**Daily Actions IPv4 Check** runs at 06:11 China Standard Time (UTC+8). It reads the [GitHub Meta API](https://docs.github.com/en/rest/meta/meta?apiVersion=2026-03-10#get-github-meta-information), filters the `actions` list to IPv4, and merges ranges without changing address coverage. Use **Actions → Daily Actions IPv4 Check → Run workflow** for a manual check.

The workflow only commits when the merged [plain-text allowlist](github-actions-ipv4.txt) changes. It contains one IPv4 address or CIDR per line for the WeChat IP allowlist field. The [JSON snapshot](github-actions-ipv4.json) records the time, source counts, and observed runner IPv4 of the last change. A different runner IP or timestamp alone never triggers a commit.

After pushing a changed allowlist, the bot opens an `[URGENT]` issue and mentions the owner using the same notification settings as editorial failures. The issue includes entry counts, a direct TXT link and the commit diff. The commit SHA prevents duplicate mentions when retrying the notification job.

**Weekly Cover Update** runs on Sundays at 06:41 China Standard Time (UTC+8). It prepares seven different covers for the following Monday through Sunday. It adds licensed images from Wikimedia Commons and fills any remaining days from the [cover catalog](assets/covers.json). The workflow keeps each week's cover selection once it is set. [Gushi County photos on Wikimedia Commons](https://commons.wikimedia.org/wiki/Category:Gushi_County)

## Preview the December 15, 2026 demo locally

```sh
python -m pip install -r requirements.txt
python digest.py --demo
```

Open `dist/preview.html` or `dist/wechat.html` in a browser. The `--demo` flag uses the same seven stories and On This Day item each time. Run `python digest.py` to collect live reports locally. Use the same environment variable names as the repository secrets.

## Collect and edit stories

The five fixed feeds in [sources.json](sources.json) run alongside Baidu Qianfan Standard search. The defaults are the Xinyang channel of Henan County Economy Network, the Gushi channel of Dahe Cailifang, the Gushi section of the Henan Government Procurement Network, the Henan channel of CRI Online, and the Henan site of China Education Online. The workflow looks for reports from the past seven days with a publication date and article text.

[Search queries](search_queries.json) cover the open web, public WeChat articles on `mp.weixin.qq.com`, and public Douyin pages on `douyin.com`. Two topics rotate each day. Social leads can trigger up to two follow-up web searches. The shared budget for news and history is 23 requests per live build, including manual builds. A missing key, quota error or outage leaves the fixed feeds available. Check the provider console for your actual quota and billing settings.

Raw search hits include repeats. The review notes keep local leads with a recent date, including social posts that need confirmation. Douyin posts and unreadable pages stay out of the draft. The search client reads public articles without forwarding credentials and compares the body with the search result. An accessible article found through a follow-up query can qualify on its own.

The editor aims for 20–30 candidates and seven distinct stories. It removes repeated links, titles and near-identical articles, distinguishes projects with shared procurement titles, and interleaves sources up to 30 candidates. The editorial model ranks these by relevance, freshness and variety. Drafts must include a matching source excerpt. The renderer attaches the source link from the original record. The issue can be shorter if evidence or model availability is limited.

Before drafting, the editor sets aside routine meetings and commentary, groups snow removal coverage and limits procurement stories. The model can provide two reserves for the seven slots.

### Repeat checks

Each live build checks the past 30 days of selected stories from successful default-branch runs. A small `gushi-stories-*` artifact carries the rolling list across runners. The first build can import selected stories from older digest archives that are still available. The archive tracks stories included in finished editions, since the final WeChat publication happens outside this workflow. Demo builds, shortlist re-edits and unselected candidates do not add records. A same-day rebuild can revise the same issue. The Actions demo runs the tests and verifies read access to previous editions without filtering the sample or saving it to history.

The editor checks original URLs, normalized source and final headlines, and overlapping passages before ranking and again during editing. It shares earlier headlines with the model to catch rewritten accounts. A cancellation can update a previous notice. When only a few new reports qualify, the edition stays short. If all stories are repeats, the workflow skips WeChat sync without raising a provider alert. The build summary counts skipped repeats and `review.md` shows matched dates for excluded leads.

Local builds reuse `dist/story-history.json` automatically. To use an archive from Actions, pass `--story-history path/to/story-history.json`.

### Editorial providers

Kilo handles selection and drafting first (most stable API), then Google AI Studio, then OpenRouter as final fallback. Customize the order in **Settings → Secrets and variables → Actions → Variables**. Enter one model ID per line or separate IDs with commas. The first model has the highest priority. Each variable replaces its provider's default list. Remove the variable to restore defaults.

- `KILO_MODELS` defaults to `nvidia/nemotron-3.5-super-vl:free, particle-ai/particle-1:free, baidu/ernie-5.5-flash-preview:free, kilo-auto/free`.
- `GEMINI_MODELS` defaults to `gemini-4-hydrogen, gemini-3.8-flash, gemma-4-31b-it`. The legacy `GEMINI_MODEL` setting still works when `GEMINI_MODELS` is blank.
- `OPENROUTER_MODELS` defaults to `~z-ai/glm-latest:free, z-ai/glm-5.3:free, meta/muse-ember-1.1:free, nvidia/nemotron-3-ultra-550b-a55b:free, openrouter/free`.

Only use model IDs in these variables. Store credentials in Secrets. Check [Kilo API](https://kilo.ai), [Google model pricing](https://aistudio.google.com/docs/pricing), and [OpenRouter model pricing](https://openrouter.ai/models) before adding paid models.

The editor keeps verified drafts and sends only remaining candidates to the next model on errors, rate limits or incomplete results. Google AI Studio runs after the configured Kilo models, and OpenRouter runs last. The build summary counts selected stories by provider. See `review.md` for individual attempts and `candidates.json` for the provider and requested model of each selected story.

To re-edit today's shortlist without new Qianfan requests, set `redraft_run_id` to the numeric ID of a successful live run on the default branch. The job re-reads the original pages, keeps the previous history item, and generates a preview only. A source that is no longer accessible can drop out of the shortlist.

To give a verified story priority, add it to `inbox.json` with `title`, `posted_on`, `source`, `url`, and `paragraphs`. Set `"lead": true` for a lead story. See `demo.json` for examples. When running manually, use `notice_text` and `notice_url` to submit a flyer or notice for review. The result appears in `review.md`.

On This Day uses Qianfan without the news time filter. It looks for an earlier year with the exact month and day, checks the event against its source page or a second publication, and uses the edition date to seed the draw. If no event passes, the preview flags the missing item in `review.md` and draft sync is skipped. The fixed demo uses no search calls.

Existing stories using the `text` field can also be exported. Service outages and time-limited events can include `start`, `end`, and `cancelled`. Keep the same `id` when an arrangement changes. For public notices and on-the-ground reporting, use the status each source can confirm.

To build locally, export the search key and the available editorial keys in the process environment and run `python digest.py`. Run `python -m unittest -v` for offline tests.

## Sync to the WeChat draft box

You can copy the contents of `wechat.html` into the WeChat Official Accounts editor. To sync automatically from Actions, use an Official Account with access to the draft API and configure the repository.

- Add `WECHAT_APP_ID` and `WECHAT_APP_SECRET` as repository secrets. The workflow uploads the issue's `cover.jpg` as a permanent asset and uses the returned asset ID to create the draft. [WeChat permanent material API](https://developers.weixin.qq.com/doc/subscription/api/material/permanent/api_addmaterial.html)
- Set the `WECHAT_RUNNER_LABEL` repository variable to the label of a runner that can reach the WeChat API. Add that runner's fixed public egress IP address to the Official Account's IP allowlist. [WeChat IP allowlist](https://cloud.tencent.cn/document/product/1301/100187)

Scheduled runs sync issues that contain at least one local story and an On This Day item. Select `sync_wechat_draft` when running the workflow manually to test the sync. If the draft box already contains that title, the workflow keeps the existing draft for editing. Publish the finished article from the Official Accounts dashboard. [WeChat add draft API](https://developers.weixin.qq.com/doc/subscription/api/draftbox/draftmanage/api_draft_add.html)

You can also sync a downloaded live edition from a machine whose egress IP is already on the WeChat allowlist. Set the two `WECHAT_` environment variables and extract `edition.json` and `cover.jpg` into the same directory.

```sh
python wechat_draft.py dist/edition.json
```

### Check runner IP addresses

The GitHub Meta API publishes address ranges for GitHub-hosted runners in the `actions` field. With `jq` installed, this command lists the CIDR ranges without authentication. [GitHub Meta API](https://docs.github.com/en/rest/meta/meta?apiVersion=2026-03-10#get-github-meta-information)

```sh
curl -fsS -H 'Accept: application/vnd.github+json' \
  -H 'X-GitHub-Api-Version: 2026-03-10' \
  https://api.github.com/meta | jq -r '.actions[]'
```

Run the following command inside the job that will call WeChat to see its current outbound public IPv4 address. [ipify API](https://www.ipify.org/)

```sh
curl -4fsS --max-time 10 https://api.ipify.org
```

GitHub updates the published ranges weekly. For the WeChat allowlist, use a runner with fixed public egress so scheduled jobs keep using an allowed IP. [GitHub-hosted runner IP addresses](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#ip-addresses)

## Editorial references

[taste-skill](https://github.com/Leonxlnx/taste-skill) · [avoid-ai-writing](https://github.com/conorbronsdon/avoid-ai-writing)
