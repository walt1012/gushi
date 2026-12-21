"""Main orchestration pipeline."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time
from html import escape
from pathlib import Path
from shutil import copyfile

from gushi.config import (
    CHINA,
    COVER_FILENAME,
    DEMO_DAY,
    ISSUE_STORY_TARGET,
    LEAD_DETAIL_LABELS,
    MASTHEAD,
)
from gushi.models.drafts import draft_stories, prepare_drafts
from gushi.models.leads import candidate_text, editorial_pool, model_candidates
from gushi.models.notices import Notice, confirmed_notices
from gushi.on_this_day import DEMO_HISTORY, history_event_for
from gushi.render import (
    ASSETS,
    cover_credit,
    cover_for,
    issue_date,
    preview_html,
    render_history,
    render_stories,
    wechat_html,
)
from gushi.search import FallbackSearch, GroqSearch, KiloSearch, OpenRouterSearch, Search, find_news
from gushi.sources import collect, load_list, submitted_lead
from gushi.story_history import FILENAME, StoryIndex, previous, record, write_history_file
from gushi.utils.env import get_env
from gushi.utils.logging import get_logger

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent

logger = get_logger("pipeline")


def review_text(checks, leads, problems, model_status, drafts, selected, candidates, excluded):
    lines = ["# 采集与核对", "", model_status, "", "## 栏目状态", ""]
    for name, status in checks:
        lines.extend([f"{name} · {status}", ""])
    if not checks:
        lines.extend(["本次没有运行公开网页采集。", ""])
    lines.extend(["## 待核实线索", ""])
    for index, lead in enumerate(leads):
        draft = drafts.get(index)
        title = draft["headline"] if draft else lead["title"]
        lines.extend([f"### {escape(title)}", ""])
        if draft:
            for paragraph in draft["paragraphs"]:
                lines.extend([escape(paragraph), ""])
            lines.extend([f"原文摘录「{escape(draft['evidence'])}」", ""])
        elif lead.get("submitted") or lead["detail"] == "search_snippet":
            lines.extend([escape(lead["text"][:320]), ""])
        parts = [escape(lead["source"])]
        if published := lead.get("published_on"):
            parts.append(published)
        parts.append(LEAD_DETAIL_LABELS.get(lead["detail"], lead["detail"]))
        if index in excluded:
            parts.append(f"与 {excluded[index]} 入选新闻重复，已跳过")
        if index in candidates:
            parts.append("已进入候选池")
        if index in selected:
            parts.append("已进入本期草稿")
        if lead["url"]:
            parts.append(f"<{lead['url']}>")
        lines.extend([" · ".join(parts), ""])
    for problem in problems:
        lines.extend([escape(problem), ""])
    if not leads and not problems:
        lines.append("当前没有待核实条目。")
    return "\n".join(lines) + "\n"


def _load_confirmed(options, now):
    """Load confirmed notices, apply story-history repeat filtering.

    Returns (items, problems, seen_stories, prior, skipped_notices, records).
    """
    if options.demo:
        confirmed = [Notice.from_input(row) for row in load_list(PROJECT_ROOT / "demo.json")]
        problems = []
    else:
        confirmed, problems = confirmed_notices(load_list(PROJECT_ROOT / "inbox.json"), now)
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
        if not options.demo and seen_stories.match(
            item.url, item.title, item.text, item.cancelled, today=now.date()
        ):
            skipped_notices += 1
            continue
        items.append(item)
        seen_stories.add(record(now.date(), item))
        if len(items) == ISSUE_STORY_TARGET:
            break
    return items, problems, seen_stories, prior, skipped_notices, records


def _run_search_phase(options, now, seen_stories, problems):
    """Run fixed-source and LLM search, return (checks, leads, history, search_stats)."""
    checks, leads = [], []
    history = DEMO_HISTORY if options.demo else None
    search_stats = {}
    if options.redraft and not options.demo:
        from gushi.pipeline.redraft import replay

        checks, leads, history = replay(options.redraft, now.date())
    elif not options.demo:
        # 固定来源抓取在子线程中进行，主线程同时执行 Qianfan 搜索，
        # 两者并行以节省总时长；max_workers=1 仅限制固定来源内部并发。
        with ThreadPoolExecutor(max_workers=1) as pool:
            fixed = pool.submit(collect, load_list(PROJECT_ROOT / "sources.json"), now.date())
            qianfan_news = Search(get_env("QIANFAN_API_KEY"))
            groq = GroqSearch(get_env("GROQ_API_KEY")) if get_env("GROQ_API_KEY") else None
            kilo = KiloSearch(get_env("KILO_API_KEY")) if get_env("KILO_API_KEY") else None
            openrouter = (
                OpenRouterSearch(get_env("OPENROUTER_API_KEY"))
                if get_env("OPENROUTER_API_KEY")
                else None
            )
            # History events come from LLMs; Qianfan is reserved for news web search.
            history_search = FallbackSearch(groq, kilo, fallback_on_empty=True) if groq else kilo
            # News search: Qianfan → Kilo → OpenRouter (Groq is not used for news search).
            # Fall back to Kilo, then OpenRouter, only when Qianfan is stopped (quota/auth failure).
            # All fallbacks use merged multi-intent queries to save free-tier API quota.
            news_search = FallbackSearch(qianfan_news, kilo, openrouter, fallback_on_empty=False)
            try:
                if not qianfan_news.key and not groq and not kilo:
                    problems.append("No search API key configured (Qianfan, Groq, or Kilo).")
                else:
                    if history_search:
                        history = history_event_for(now.date(), history_search)
                        if hasattr(history_search, "flush_merged"):
                            history_search.flush_merged()
                    leads = find_news(news_search, now.date())
            finally:
                qianfan_news.session.close()
                if groq is not None:
                    groq.session.close()
                if kilo is not None:
                    kilo.session.close()
                if openrouter is not None:
                    openrouter.session.close()
            try:
                checks, fixed_leads = fixed.result()
            except Exception as error:
                checks.append(
                    (
                        "Fixed sources",
                        f"Fetch failed · {type(error).__name__}",
                    )
                )
                fixed_leads = []
        leads = fixed_leads + leads
        if history_search:
            checks.extend(history_search.reports())
        checks.extend(news_search.reports())
        # Collect per-provider, per-channel search stats for edition.json and step summary.
        search_stats = {}
        for provider, label in (
            (qianfan_news, "Qianfan news"),
            (groq, "Groq"),
            (kilo, "Kilo"),
            (openrouter, "OpenRouter"),
        ):
            if provider is None:
                continue
            for channel, stats in provider.stats.items():
                search_stats[f"{label} {channel}"] = dict(stats)
    if not options.demo:
        leads.sort(key=lambda entry: entry.get("published_on", ""), reverse=True)
    return checks, leads, history, search_stats


def _run_editorial_phase(leads, items, now, seen_stories, options):
    """Run candidate selection + editorial drafting.

    Returns (drafts, model_status, pool, candidates).
    """
    if options.demo:
        return {}, "This edition uses the manually written sample stories.", [], []
    indices = model_candidates(leads, items, seen_stories, today=now.date())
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
        kilo_key=get_env("KILO_API_KEY"),
    )
    return drafts, model_status, pool, candidates


def build_edition(options, now):
    """Build a full edition and return all data needed for output.

    Returns a dict with keys: items, model_items, selected, candidates, drafts,
    search_stats, checks, leads, problems, history, cover, headline, article,
    providers, editorial_failed, duplicate_count, records, prior, skipped_notices,
    seen_stories, out_dir.
    """
    items, problems, seen_stories, prior, skipped_notices, records = _load_confirmed(options, now)
    checks, leads, history, search_stats = _run_search_phase(options, now, seen_stories, problems)
    if not options.demo:
        raw = get_env("DIGEST_NOTICE_TEXT")
        try:
            clip = submitted_lead(raw, get_env("DIGEST_NOTICE_URL"))
        except ValueError:
            clip = submitted_lead(raw, "")
            problems.append("The submitted notice link is invalid. The notice text was kept.")
        if clip:
            leads.insert(0, clip)
    drafts, model_status, pool, candidates = _run_editorial_phase(
        leads, items, now, seen_stories, options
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
        problems.append("No historical events were returned for On This Day.")
    cover = cover_for(now.date(), demo=options.demo)
    article += (
        '\n<p style="margin:24px 0 0;color:#52646b;font-size:12px;line-height:1.6">'
        f"{cover_credit(cover)}</p>"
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
    return {
        "items": items,
        "model_items": model_items,
        "selected": selected,
        "candidates": candidates,
        "drafts": drafts,
        "search_stats": search_stats,
        "checks": checks,
        "leads": leads,
        "problems": problems,
        "history": history,
        "cover": cover,
        "headline": headline,
        "article": article,
        "providers": providers,
        "editorial_failed": editorial_failed,
        "duplicate_count": duplicate_count,
        "records": records,
        "prior": prior,
        "skipped_notices": skipped_notices,
        "seen_stories": seen_stories,
        "model_status": model_status,
        "audit": audit,
        "out_dir": options.out,
    }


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
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "dist")
    options = parser.parse_args()
    if options.demo and options.date:
        parser.error("--demo uses its own fixed date and cannot be combined with --date")
    now = datetime.now(CHINA)
    if options.demo or options.date:
        day = date.fromisoformat(DEMO_DAY) if options.demo else options.date
        now = datetime.combine(day, time.min, CHINA)
    edition = build_edition(options, now)
    out_dir = edition["out_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "wechat.html").write_text(
        wechat_html(now.date(), edition["article"]), encoding="utf-8"
    )
    (out_dir / "preview.html").write_text(
        preview_html(now.date(), edition["items"], edition["history"], edition["cover"]),
        encoding="utf-8",
    )
    copyfile(ASSETS / COVER_FILENAME, out_dir / COVER_FILENAME)
    (out_dir / "review.md").write_text(
        review_text(
            edition["checks"],
            edition["leads"],
            edition["problems"],
            edition["model_status"],
            edition["drafts"],
            edition["selected"],
            edition["candidates"],
            edition["seen_stories"].excluded,
        ),
        encoding="utf-8",
    )
    (out_dir / "candidates.json").write_text(
        json.dumps(edition["audit"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if (
        not options.demo
        and not options.redraft
        and edition["items"]
        and not edition["editorial_failed"]
    ):
        sources = {
            edition["leads"][i]["url"]: {
                "title": edition["leads"][i]["title"],
                "excerpt": candidate_text(edition["leads"][i]),
            }
            for i in edition["selected"]
        }
        today = {row["url"]: row for row in edition["records"] if row["day"] == str(now.date())}
        for item in edition["items"]:
            today[item.url] = record(now.date(), item, sources.get(item.url))
        rows = edition["prior"] + list(today.values())
        write_history_file(out_dir / FILENAME, rows)
    (out_dir / "edition.json").write_text(
        json.dumps(
            {
                "title": edition["headline"],
                "content": edition["article"],
                "date": str(now.date()),
                "demo": options.demo,
                "entries": len(edition["items"]),
                "modeled": len(edition["model_items"]),
                "history": bool(edition["history"]),
                "candidates": len(edition["candidates"]),
                "leads": len(edition["leads"]),
                "editorial_failed": edition["editorial_failed"],
                "story_history": len(edition["prior"]),
                "duplicates": edition["duplicate_count"],
                "search": edition["search_stats"],
                "providers": edition["providers"],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    logger.info(
        "Edition %s · %d stories (%d model drafts) · %d candidates · %d leads",
        now.date(),
        len(edition["items"]),
        len(edition["model_items"]),
        len(edition["candidates"]),
        len(edition["leads"]),
    )
    for provider, count in edition["providers"].items():
        logger.info("Drafts by %s · %d", provider, count)
    for name, status in edition["checks"]:
        logger.info("%s · %s", name, status)


if __name__ == "__main__":
    main()
