# Gushi Life Digest

Gushi Life Digest collects local news from Gushi County and uses OpenRouter to assemble about seven short stories each day. Every story links to its original report. An On This Day item closes the edition. The web preview includes a local cover photo, a masthead, and a linked table of contents.

## Set up on GitHub

1. Put the project files in the root of the repository's default branch, including `.github/workflows/digest.yml`.
2. In **Settings → Secrets and variables → Actions**, add `OPENROUTER_API_KEY`. [GitHub Actions secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) · [OpenRouter free models](https://openrouter.ai/openrouter/free)
3. Open **Actions → Gushi Life Digest → Run workflow** and use the default inputs to collect live reports. The workflow is scheduled for 07:17 China Standard Time (UTC+8) every day. [GitHub Actions schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

Download the `gushi-digest-*` archive from the run's **Artifacts**. Open `preview.html` to see the complete layout, open `wechat.html` to copy the article, and read `review.md` to verify source links and excerpts. The archive also includes the issue's `cover.jpg` and the `edition.json` payload for WeChat draft sync.

Live editions use a different photo of Gushi for each day of a prepared week and use the photo rotation when a weekly batch is unavailable. Rebuilding an issue on the same date keeps its photo. Each issue includes the photographer's name, the year, and the license. The demo uses the original Shi River photo.

## Scheduled maintenance

**Daily Actions IPv4 Check** runs at 06:11 China Standard Time (UTC+8). It reads the [GitHub Meta API](https://docs.github.com/en/rest/meta/meta?apiVersion=2026-03-10#get-github-meta-information), filters the `actions` list to IPv4, and merges ranges without changing address coverage. Use **Actions → Daily Actions IPv4 Check → Run workflow** for a manual check.

The workflow only commits when the merged [plain-text allowlist](github-actions-ipv4.txt) changes. It contains one IPv4 address or CIDR per line for the WeChat IP allowlist field. The [JSON snapshot](github-actions-ipv4.json) records the time, source counts, and observed runner IPv4 of the last change. A different runner IP or timestamp alone never triggers a commit.

After a successful push, the bot mentions the repository owner in a commit comment with entry counts and links to the TXT and diff. Enable **Email** for **Participating, @mentions and custom** in [GitHub notification settings](https://github.com/settings/notifications) to receive these alerts at your GitHub notification address. If the comment fails, re-run the failed notification job.

**Weekly Cover Update** runs on Sundays at 06:41 China Standard Time (UTC+8). It prepares seven different covers for the following Monday through Sunday. It adds licensed images from Wikimedia Commons and fills any remaining days from the [cover catalog](assets/covers.json). The workflow keeps each week's cover selection once it is set. [Gushi County photos on Wikimedia Commons](https://commons.wikimedia.org/wiki/Category:Gushi_County)

## Preview the December 15, 2026 demo locally

```sh
python -m pip install -r requirements.txt
python digest.py --demo
```

Open `dist/preview.html` or `dist/wechat.html` in a browser. The `--demo` flag uses the same seven stories and On This Day item each time. Run `python digest.py` to collect live reports locally. The script reads the OpenRouter key from the `OPENROUTER_API_KEY` environment variable.

## Collect and edit stories

The public sources are listed in `sources.json`. The defaults are the Xinyang channel of Henan County Economy Network, the Gushi channel of Dahe Cailifang, the Gushi section of the Henan Government Procurement Network, the Henan channel of CRI Online, and the Henan site of China Education Online. The workflow looks for reports from the past seven days with a publication date and article text.

OpenRouter selects stories, writes headlines and copy, and returns a short excerpt from each source for fact-checking. Headlines lead with what happened and use full proper names where needed. The script takes original links from the collected reports and adds the edited copy to the draft. An issue can contain fewer than seven stories when there are fewer usable reports. If the key is missing or the models are unavailable, `review.md` still lists the reports collected for review.

To give a verified story priority, add it to `inbox.json` with `title`, `posted_on`, `source`, `url`, and `paragraphs`. Set `"lead": true` for a lead story. See `demo.json` for examples. When running manually, use `notice_text` and `notice_url` to submit a flyer or notice for review. The result appears in `review.md`.

At the end of each issue, On This Day features one event from Chinese Wikipedia for the issue's month and day, along with its source. Rebuilding the same date selects the same event when the available entries are the same.

Existing stories using the `text` field can also be exported. Service outages and time-limited events can include `start`, `end`, and `cancelled`. Keep the same `id` when an arrangement changes. For public notices and on-the-ground reporting, use the status each source can confirm.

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
