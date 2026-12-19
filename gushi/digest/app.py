"""Build a daily review packet and a WeChat-ready article."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time
from pathlib import Path
from shutil import copyfile

from gushi.common.constants import CHINA, REPO_ROOT
from gushi.common.env import get_env
from gushi.digest.drafting import prepare_drafts
from gushi.digest.editorial import (
    ISSUE_STORY_TARGET,
    candidate_text,
    draft_stories,
    editorial_pool,
    model_candidates,
)
from gushi.digest.history import FILENAME, StoryIndex, previous, record
from gushi.digest.history_today import DEMO_HISTORY, history_event_for
from gushi.digest.layout import (
    ASSETS,
    COVER_FILENAME,
    MASTHEAD,
    cover_credit,
    cover_for,
    issue_date,
    preview_html,
    render_history,
    render_stories,
    wechat_html,
)
from gushi.digest.notices import Notice, confirmed_notices, load_list
from gushi.digest.review import review_text
from gushi.digest.sources import collect, submitted_lead
from gushi.search.fallback import FallbackSearch
from gushi.search.news import find_news
from gushi.search.providers.groq import GroqSearch
from gushi.search.providers.kilo import KiloSearch
from gushi.search.qianfan import Search

ROOT = REPO_ROOT
DEMO_DAY = date(2026, 12, 15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--demo", action="store_true", help="Build the edition from the fixed-date sample stories"
    )
    parser.add_argument(
        "--date", type=date.fromisoformat, help="Build for the specified date at local midnight"
    )
    parser.add_argument("--redraft", type=Path, help="Re-read a same-day candidate archive")
    parser.add_argument("--story-history", type=Path, help="Selected stories from prior editions")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    options = parser.parse_args()
    if options.demo and options.date:
        parser.error("--demo uses its own fixed date and cannot be combined with --date")
    now = datetime.now(CHINA)
    if options.demo or options.date:
        now = datetime.combine(DEMO_DAY if options.demo else options.date, time.min, CHINA)
    if options.demo:
        confirmed = [Notice.from_input(row) for row in load_list(ROOT / "demo.json")]
        problems = []
    else:
        confirmed, problems = confirmed_notices(load_list(ROOT / "inbox.json"), now)
    archive = options.story_history or options.out / FILENAME
    records = (
        []
        if options.demo or (not options.story_history and not archive.exists())
        else load_list(archive)
    )
    prior = previous(records, now.date())
    seen_stories = StoryIndex(prior)
    items = []
    skipped_notices = 0
    for item in confirmed:
        if not options.demo and seen_stories.match(item.url, item.title, item.text, item.cancelled):
            skipped_notices += 1
            continue
        items.append(item)
        seen_stories.add(record(now.date(), item))
        if len(items) == ISSUE_STORY_TARGET:
            break
    checks, leads, candidates = [], [], []
    history = DEMO_HISTORY if options.demo else None
    search_stats = {}
    kilo_key = ""
    if options.redraft and not options.demo:
        kilo_key = get_env("KILO_API_KEY")
        from gushi.digest.redraft import replay

        checks, leads, history = replay(options.redraft, now.date())
    elif not options.demo:
        qianfan_key = get_env("QIANFAN_API_KEY")
        groq_key = get_env("GROQ_API_KEY")
        kilo_key = get_env("KILO_API_KEY")
        with ThreadPoolExecutor(max_workers=1) as pool:
            fixed = pool.submit(collect, load_list(ROOT / "sources.json"), now.date())
            # Separate Qianfan instances to avoid stats double-counting between history and news
            qianfan_history = Search(qianfan_key)
            qianfan_news = Search(qianfan_key)
            groq = GroqSearch(groq_key) if groq_key else None
            kilo = KiloSearch(kilo_key) if kilo_key else None
            # History search: Qianfan → Groq → Kilo (Groq handles history only).
            history_search = FallbackSearch(FallbackSearch(qianfan_history, groq), kilo)
            # News search: Qianfan → Kilo (Groq is not used for news search).
            news_search = FallbackSearch(qianfan_news, kilo)
            try:
                if not qianfan_history.key and not groq and not kilo:
                    problems.append("No search API key configured (Qianfan, Groq, or Kilo).")
                else:
                    history = history_event_for(now.date(), history_search)
                    leads = find_news(news_search, now.date())
            finally:
                qianfan_history.session.close()
                qianfan_news.session.close()
                if groq is not None:
                    groq.session.close()
                if kilo is not None:
                    kilo.session.close()
            checks, fixed_leads = fixed.result()
        leads = fixed_leads + leads
        # Collect per-provider, per-channel search stats for edition.json and step summary.
        search_stats = {}
        for provider, label in (
            (qianfan_history, "Qianfan history"),
            (qianfan_news, "Qianfan news"),
            (groq, "Groq"),
            (kilo, "Kilo"),
        ):
            if provider is None:
                continue
            checks.extend(provider.reports())
            for channel, stats in provider.stats.items():
                search_stats[f"{label} {channel}"] = dict(stats)
    if not options.demo:
        leads.sort(key=lambda entry: entry.get("published_on", ""), reverse=True)
        raw = get_env("DIGEST_NOTICE_TEXT")
        try:
            clip = submitted_lead(raw, get_env("DIGEST_NOTICE_URL"))
        except ValueError:
            clip = submitted_lead(raw, "")
            problems.append("The submitted notice link is invalid. The notice text was kept.")
        if clip:
            leads.insert(0, clip)
    pool = []
    if options.demo:
        drafts, model_status = {}, "This edition uses the manually written sample stories."
    else:
        indices = model_candidates(leads, items, seen_stories)
        candidates = [i for i in indices if not leads[i].get("submitted")]
        pool = editorial_pool(leads, indices)
        drafts, model_status = prepare_drafts(
            leads,
            items,
            now.date(),
            pool,
            seen_stories=seen_stories,
            gemini_key=get_env("GEMINI_API_KEY"),
            openrouter_key=get_env("OPENROUTER_API_KEY"),
            kilo_key=kilo_key,
        )
    model_items, selected = draft_stories(leads, drafts, items)
    editorial_failed = (
        len(items) < ISSUE_STORY_TARGET
        and not model_items
        and any(not leads[i].get("submitted") and i not in seen_stories.excluded for i in pool)
    )
    duplicate_count = skipped_notices + len(seen_stories.excluded)
    items.extend(model_items)
    providers = Counter(drafts[i]["provider"] for i in sorted(selected))
    headline = f"{MASTHEAD} · {issue_date(now.date())}"
    article = render_stories(items)
    if history:
        article += "\n" + render_history(now.date(), history)
    else:
        problems.append("No dated Qianfan source could be verified for On This Day.")
    cover = cover_for(now.date(), demo=options.demo)
    article += (
        '\n<p style="margin:24px 0 0;color:#52646b;font-size:12px;line-height:1.6">'
        f"{cover_credit(cover)}</p>"
    )
    options.out.mkdir(parents=True, exist_ok=True)
    (options.out / "wechat.html").write_text(wechat_html(now.date(), article), encoding="utf-8")
    (options.out / "preview.html").write_text(
        preview_html(now.date(), items, history, cover), encoding="utf-8"
    )
    copyfile(ASSETS / cover["file"], options.out / COVER_FILENAME)
    (options.out / "review.md").write_text(
        review_text(
            checks,
            leads,
            problems,
            model_status,
            drafts,
            selected,
            candidates,
            seen_stories.excluded,
        ),
        encoding="utf-8",
    )
    audit = [
        {
            "title": leads[i]["title"],
            "source": leads[i]["source"],
            "url": leads[i]["url"],
            "channel": leads[i].get("channel", "fixed"),
            "date": leads[i]["published_on"],
            "excerpt": candidate_text(leads[i])[:140],
            "selected": i in selected,
            "provider": drafts[i]["provider"] if i in selected else None,
            "model": drafts[i]["model"] if i in selected else None,
        }
        for i in candidates
    ]
    (options.out / "candidates.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not options.demo and not options.redraft and items and not editorial_failed:
        sources = {
            leads[i]["url"]: {"title": leads[i]["title"], "excerpt": candidate_text(leads[i])}
            for i in selected
        }
        today = {row["url"]: row for row in records if row["day"] == str(now.date())}
        for item in items:
            today[item.url] = record(now.date(), item, sources.get(item.url))
        rows = prior + list(today.values())
        (options.out / FILENAME).write_text(
            json.dumps(rows, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    (options.out / "edition.json").write_text(
        json.dumps(
            {
                "title": headline,
                "content": article,
                "date": str(now.date()),
                "demo": options.demo,
                "entries": len(items),
                "modeled": len(model_items),
                "history": bool(history),
                "candidates": len(candidates),
                "leads": len(leads),
                "editorial_failed": editorial_failed,
                "story_history": len(prior),
                "duplicates": duplicate_count,
                "search": search_stats,
                "providers": providers,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"Edition {now.date()} · {len(items)} stories ({len(model_items)} model drafts) · {len(candidates)} candidates · {len(leads)} leads"
    )
    for provider, count in providers.items():
        print(f"Drafts by {provider} · {count}")
    for name, status in checks:
        print(f"{name} · {status}")


if __name__ == "__main__":
    main()
