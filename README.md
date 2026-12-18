# Gushi Life

Gushi Life collects local news from Gushi County and assembles about seven short stories each day. Every story links to its original report. An On This Day item closes the edition. The web preview includes a local cover photo, a masthead, and a linked table of contents.

## Set up on GitHub

1. Put the project files in the root of the repository's default branch, including `.github/workflows/digest.yml`.
2. In **Settings → Secrets and variables → Actions**, add `KILO_API_KEY` for primary editing, `GEMINI_API_KEY` and `OPENROUTER_API_KEY` as fallbacks, and `QIANFAN_API_KEY` for search as separate repository secrets.
3. Open **Actions → Gushi Life → Run workflow** and use the default inputs to collect live reports. The workflow is scheduled for 07:17 China Standard Time (UTC+8) every day.

Download the `gushi-digest-*` archive from the run's **Artifacts**. Open `preview.html` to see the complete layout, open `wechat.html` to copy the article, and read `review.md` to verify source links and excerpts.

## Preview locally

```sh
python -m pip install -r requirements.txt
python digest.py --demo
python -m unittest -v
```
Open dist/preview.html or dist/wechat.html in a browser.
