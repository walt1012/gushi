"""Main orchestration pipeline."""

import argparse
import json
import re
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time
from html import escape
from pathlib import Path
from time import monotonic

from bs4 import BeautifulSoup

from gushi.infra.config import (
    CHINA,
    ISSUE_STORY_TARGET,
    LEAD_DETAIL_LABELS,
    MASTHEAD,
    MIN_LEAD_TEXT_LEN,
    ON_THIS_DAY_MAX_TOTAL_SECONDS,
    SEARCH_MAX_TOTAL_SECONDS,
)
from gushi.infra.providers import (
    CloudflareProvider,
    GroqProvider,
    KiloProvider,
    OpenRouterProvider,
    QianfanProvider,
)
from gushi.infra.render import (
    cover_credit,
    issue_date,
    preview_html,
    random_cover,
    render_history,
    render_stories,
    wechat_html,
)
from gushi.infra.sources import collect, load_list, load_sources
from gushi.infra.utils import canonical_url, grams, public_url
from gushi.infra.utils.env import get_env
from gushi.infra.utils.logging import get_logger
from gushi.infra.utils.wechat import wake_proxy
from gushi.models.leads import candidate_text, editorial_pool, model_candidates
from gushi.models.notices import confirmed_notices
from gushi.models.story_index import filter_new_leads
from gushi.services.cover import build_cover
from gushi.services.editorial import draft_stories, prepare_drafts
from gushi.services.fallback_search import FallbackSearch
from gushi.services.fetch import article_body
from gushi.services.merged_search import MERGED_SEARCH_PROMPT
from gushi.services.news_discovery import find_news
from gushi.services.normalize import normalize_leads
from gushi.services.on_this_day import DEMO_ON_THIS_DAY, OnThisDayEvent, on_this_day_event
from gushi.services.story_history import FILENAME, StoryIndex, previous, record, write_history_file


class StageFailure(RuntimeError):
    """Raised when a pipeline stage fails; carries the stage name."""

    def __init__(self, stage: str, cause: BaseException) -> None:
        self.stage = stage
        self.cause = cause
        super().__init__(f"{stage} phase failed: {cause}")


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent

logger = get_logger("pipeline")


@dataclass
class EditionResult:
    items: list
    model_items: list
    selected: set
    candidates: list
    story_drafts: dict
    search_stats: dict
    checks: list
    leads: list
    problems: list
    history: OnThisDayEvent | None
    cover: dict
    headline: str
    article: str
    providers: Counter
    editorial_failed: bool
    duplicate_count: int
    records: list
    prior: list
    skipped_notices: int
    model_status: str
    audit: list
    out_dir: Path
    redraft: Path | None = None


def review_text(checks, leads, problems, model_status, story_drafts, selected, candidates):
    lines = ["# 采集与核对", "", model_status, "", "## 栏目状态", ""]
    for name, status in checks:
        lines.extend([f"{name} · {status}", ""])
    if not checks:
        lines.extend(["本次没有运行公开网页采集。", ""])
    lines.extend(["## 待核实线索", ""])
    for index, lead in enumerate(leads):
        draft = story_drafts.get(index)
        title = draft["headline"] if draft else lead["title"]
        lines.extend([f"### {escape(title)}", ""])
        if draft:
            for paragraph in draft["paragraphs"]:
                lines.extend([escape(paragraph), ""])
            lines.extend([f"原文摘录「{escape(draft['evidence'])}」", ""])
        elif lead["detail"] == "search_snippet":
            lines.extend([escape(lead["text"][:320]), ""])
        parts = [escape(lead["source"])]
        if published := lead.get("published_on"):
            parts.append(published)
        parts.append(LEAD_DETAIL_LABELS.get(lead["detail"], lead["detail"]))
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
    confirmed, problems = confirmed_notices(load_list(PROJECT_ROOT / "assets" / "inbox.json"), now)

    archive = options.story_history or options.out / FILENAME
    records = [] if not options.story_history and not archive.exists() else load_list(archive)
    prior = previous(records, now.date())
    seen_stories = StoryIndex(prior)

    items = []
    skipped_notices = 0
    for item in confirmed:
        if seen_stories.match(item.url, item.title, item.text, item.cancelled, today=now.date()):
            skipped_notices += 1
            continue
        items.append(item)
        if len(items) == ISSUE_STORY_TARGET:
            break
    return items, problems, seen_stories, prior, skipped_notices, records


def _close_sessions(providers):
    for p in providers:
        if p is not None:
            p.session.close()


def _run_search_phase(options, now, fixed_sources, seen_stories=None):
    checks, leads = [], []
    history = DEMO_ON_THIS_DAY
    search_stats = {}

    if options.redraft:
        checks, leads, history = _replay(options.redraft, now.date())
    else:
        qianfan_news = QianfanProvider(
            get_env("QIANFAN_API_KEY"), max_total=SEARCH_MAX_TOTAL_SECONDS
        )
        kilo = KiloProvider(get_env("KILO_API_KEY"), max_total=SEARCH_MAX_TOTAL_SECONDS)
        openrouter = OpenRouterProvider(
            get_env("OPENROUTER_API_KEY"), max_total=SEARCH_MAX_TOTAL_SECONDS
        )
        groq = GroqProvider(get_env("GROQ_API_KEY"), max_total=ON_THIS_DAY_MAX_TOTAL_SECONDS)
        # Keep history and news provider instances separate so a timeout/429
        # during history search cannot stop the news fallback (and vice versa).
        cloudflare_history = CloudflareProvider(
            get_env("CLOUDFLARE_API_KEY"),
            get_env("CLOUDFLARE_ACCOUNT_ID"),
            max_total=ON_THIS_DAY_MAX_TOTAL_SECONDS,
        )

        try:
            history_search = FallbackSearch(
                groq,
                cloudflare_history,
                fallback_on_empty=True,
                use_merged=False,
            )
            history = on_this_day_event(now.date(), history_search)

            # Qianfan multi-route search first; if no route yields results,
            # one merged LLM search fallback (OpenRouter first, then Kilo).
            news_search = FallbackSearch(
                qianfan_news,
                openrouter,
                kilo,
                fallback_on_empty=True,
                merged_search_prompt=MERGED_SEARCH_PROMPT,
            )
            leads = find_news(news_search, now.date())
        finally:
            _close_sessions(
                [qianfan_news, groq, kilo, openrouter, cloudflare_history]
            )

        search_stats = _collect_search_stats(
            qianfan_news, groq, kilo, openrouter, cloudflare_history
        )

        # Collect from fixed HTTP sources (sources.json) and merge with
        # LLM-search leads so both feed the same downstream editorial pipeline.
        if fixed_sources:
            source_checks, source_leads = collect(fixed_sources, now.date())
            checks.extend(source_checks)
            today_str = now.date().isoformat()
            seen_urls = {canonical_url(lead["url"]) for lead in leads if lead.get("url")}
            for lead in source_leads:
                # Unreadable articles are never eligible for editorial drafting.
                if lead.get("detail") == "article_unavailable":
                    continue
                lead.setdefault("published_on", today_str)
                lead.setdefault("channel", "web")
                # Fixed-source leads arrive with detail "listing_summary" from
                # discover(); model_candidates only accepts article_read /
                # search_snippet, so promote listing_summary to search_snippet.
                # article_read (full text fetched) is kept as-is.
                if lead.get("detail") != "article_read":
                    lead["detail"] = "search_snippet"
                url = canonical_url(lead.get("url", ""))
                if url and url not in seen_urls:
                    leads.append(lead)
                    seen_urls.add(url)

    leads, skipped = filter_new_leads(leads, seen_stories, now.date())
    return checks, leads, history, search_stats, skipped


def _collect_search_stats(
    qianfan_news, groq, kilo, openrouter, cloudflare_history=None
):
    search_stats = {}
    for provider, label in (
        (qianfan_news, "Qianfan news"),
        (groq, "Groq"),
        (kilo, "Kilo"),
        (openrouter, "OpenRouter"),
        (cloudflare_history, "Cloudflare history"),
    ):
        if provider is None:
            continue
        for channel, stats in provider.stats.items():
            entry = dict(stats)
            if provider.last_error:
                entry["error"] = provider.last_error
            search_stats[f"{label} {channel}"] = entry
    return search_stats


def _run_cover_phase(items, day, out_dir):
    urls = [item.url for item in items if getattr(item, "url", "")]
    return build_cover(urls, day, out_dir) or random_cover()


def _run_editorial_phase(leads, items, now):
    indices = model_candidates(leads, items)
    candidates = list(indices)
    pool = editorial_pool(leads, indices)
    drafts, model_status = prepare_drafts(
        leads,
        items,
        now.date(),
        pool,
        gemini_key=get_env("GEMINI_API_KEY"),
        openrouter_key=get_env("OPENROUTER_API_KEY"),
        kilo_key=get_env("KILO_API_KEY"),
    )
    return drafts, model_status, pool, candidates


def _stage(name: str, func, *args, **kwargs):
    """Run a pipeline stage, logging its traceback exactly once on failure."""
    started = monotonic()
    try:
        return func(*args, **kwargs)
    except Exception as error:
        logger.exception("%s phase | duration=%.2fs | failed", name, monotonic() - started)
        raise StageFailure(name, error) from error


def _log_phase(name: str, started: float, metrics: dict, detail: str = "") -> None:
    summary = " ".join(f"{key}={value}" for key, value in metrics.items())
    if detail:
        summary = f"{summary} | {detail}" if summary else detail
    logger.info("%s phase | duration=%.2fs | %s", name, monotonic() - started, summary)


def _short_error(error: str) -> str:
    first = error.split("|", 1)[0].strip()
    return re.sub(r"^attempt \d+/\d+:\s*", "", first)


def _search_summary(checks, search_stats) -> str:
    grouped: dict[str, list[tuple[str, dict]]] = {}
    for label, stats in search_stats.items():
        provider, _, channel = label.rpartition(" ")
        if not provider:
            provider, channel = label, ""
        grouped.setdefault(provider, []).append((channel, stats))

    parts = []
    for provider, entries in grouped.items():
        hits = sum(stats.get("hits", 0) for _, stats in entries)
        errors = sum(stats.get("errors", 0) for _, stats in entries)
        channels = " ".join(
            f"{channel}={stats.get('hits', 0)}" for channel, stats in entries if channel
        )
        detail = f"{provider}={hits}"
        if channels:
            detail += f" ({channels})"
        if errors:
            detail += f" errors={errors}"
            error = next((stats["error"] for _, stats in entries if stats.get("error")), "")
            if error:
                detail += f" ({_short_error(error)})"
        parts.append(detail)

    if checks:
        leads = sum(
            int(match.group(1))
            for _, status in checks
            if (match := re.search(r"(\d+) leads", status))
        )
        failed = sum(1 for _, status in checks if status.startswith("Fetch failed"))
        summary = f"{len(checks)} feeds, {leads} leads"
        if failed:
            summary += f", {failed} failed"
        parts.append(f"Sources={summary}")
    return " | ".join(parts) if parts else "no sources"


def _editorial_summary(drafts, model_status) -> str:
    counts = Counter(draft["provider"] for draft in drafts.values())
    summary = (
        "provider=" + " ".join(f"{name}({count})" for name, count in counts.items())
        if counts
        else "provider=none"
    )
    failures: dict[str, list[str]] = {}
    for line in model_status.splitlines():
        line = line.strip()
        if not line.startswith("- "):
            continue
        parts = [part.strip() for part in line[2:].split("·")]
        if len(parts) < 3:
            continue
        provider, status = parts[0], parts[2]
        if status.startswith("Drafted "):
            continue
        failures.setdefault(provider, [])
        if status not in failures[provider]:
            failures[provider].append(status)
    if failures:
        details = "; ".join(
            f"{provider} ({', '.join(statuses)})" for provider, statuses in failures.items()
        )
        summary += f" fallback={details}"
    return summary


def build_edition(options, now) -> EditionResult:
    fixed_sources = load_sources()
    items, problems, seen_stories, prior, skipped_notices, records = _load_confirmed(options, now)
    search_started = monotonic()
    checks, leads, history, search_stats, search_repeats = _stage(
        "Search", _run_search_phase, options, now, fixed_sources, seen_stories
    )
    total_hits = sum(s.get("hits", 0) for s in search_stats.values())
    total_errors = sum(s.get("errors", 0) for s in search_stats.values())
    _log_phase(
        "Search",
        search_started,
        {"leads": len(leads), "hits": total_hits, "errors": total_errors},
        _search_summary(checks, search_stats),
    )

    if not leads:
        raise RuntimeError("No leads available after search phase")

    # Normalize all leads via OpenRouter LLM + Kilo fallback so downstream
    # editorial processing always sees consistent structured records.
    # Any failure here aborts the build (no silent fallback to raw leads).
    before = len(leads)
    normalize_started = monotonic()
    leads, used_provider, normalize_fallback = _stage("Normalize", normalize_leads, leads)
    normalize_summary = f"provider={used_provider}"
    if normalize_fallback:
        normalize_summary += f" fallback={normalize_fallback}"
    _log_phase(
        "Normalize",
        normalize_started,
        {"leads_in": before, "leads_out": len(leads)},
        normalize_summary,
    )

    editorial_started = monotonic()
    drafts, model_status, pool, candidates = _stage(
        "Editorial", _run_editorial_phase, leads, items, now
    )
    draft_summary = _editorial_summary(drafts, model_status)
    _log_phase(
        "Editorial",
        editorial_started,
        {"candidates": len(candidates), "pool": len(pool), "story_drafts": len(drafts)},
        draft_summary,
    )
    model_items, selected = draft_stories(leads, drafts, items)

    if not items and not model_items:
        raise RuntimeError("Editorial drafting produced no stories")

    editorial_failed = bool(
        len(items) < ISSUE_STORY_TARGET and not model_items and pool
    )
    duplicate_count = skipped_notices + search_repeats
    items.extend(model_items)
    cover_started = monotonic()
    cover = _stage("Cover", _run_cover_phase, items, now.date(), options.out)
    if cover["file"] == "cover.jpg":
        cover_source = cover.get("source_url") or "article"
        _log_phase("Cover", cover_started, {"origin": "article", "source": cover_source})
    else:
        _log_phase("Cover", cover_started, {"origin": "catalog", "source": cover["file"]})
    providers = Counter(drafts[i]["provider"] for i in sorted(selected))
    headline = f"{MASTHEAD} · {issue_date(now.date())}"
    article = render_stories(items)

    if history:
        article += "\n" + render_history(now.date(), history)
    else:
        problems.append("No historical events were returned for On This Day.")

    if credit := cover_credit(cover):
        article += f'\n<p style="margin:24px 0 0;color:#52646b;font-size:12px;line-height:1.6">{credit}</p>'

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

    return EditionResult(
        items=items,
        model_items=model_items,
        selected=selected,
        candidates=candidates,
        story_drafts=drafts,
        search_stats=search_stats,
        checks=checks,
        leads=leads,
        problems=problems,
        history=history,
        cover=cover,
        headline=headline,
        article=article,
        providers=providers,
        editorial_failed=editorial_failed,
        duplicate_count=duplicate_count,
        records=records,
        prior=prior,
        skipped_notices=skipped_notices,
        model_status=model_status,
        audit=audit,
        out_dir=options.out,
        redraft=options.redraft,
    )


def _write_outputs(edition: EditionResult, now: datetime):
    wake_proxy()
    output_started = monotonic()
    out_dir = edition.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    if edition.cover["file"] != "cover.jpg":
        cover_file = PROJECT_ROOT / "assets" / edition.cover["file"]
        if cover_file.exists():
            shutil.copyfile(cover_file, out_dir / "cover.jpg")

    (out_dir / "wechat.html").write_text(wechat_html(now.date(), edition.article), encoding="utf-8")
    (out_dir / "preview.html").write_text(
        preview_html(now.date(), edition.items, edition.history, edition.cover), encoding="utf-8"
    )
    (out_dir / "review.md").write_text(
        review_text(
            edition.checks,
            edition.leads,
            edition.problems,
            edition.model_status,
            edition.story_drafts,
            edition.selected,
            edition.candidates,
        ),
        encoding="utf-8",
    )
    (out_dir / "candidates.json").write_text(
        json.dumps(edition.audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if not edition.redraft and edition.items and not edition.editorial_failed:
        sources = {
            edition.leads[i]["url"]: {
                "title": edition.leads[i]["title"],
                "excerpt": candidate_text(edition.leads[i]),
            }
            for i in edition.selected
        }
        today = {}
        for row in edition.records:
            if not isinstance(row, dict):
                continue
            url = row.get("url")
            if url and row.get("day") == str(now.date()):
                today[url] = row
        for item in edition.items:
            today[item.url] = record(now.date(), item, sources.get(item.url))
        rows = edition.prior + list(today.values())
        write_history_file(out_dir / FILENAME, rows)

    (out_dir / "edition.json").write_text(
        json.dumps(
            {
                "title": edition.headline,
                "content": edition.article,
                "date": str(now.date()),
                "entries": len(edition.items),
                "modeled": len(edition.model_items),
                "history": bool(edition.history),
                "candidates": len(edition.candidates),
                "leads": len(edition.leads),
                "editorial_failed": edition.editorial_failed,
                "story_history": len(edition.prior),
                "duplicates": edition.duplicate_count,
                "search": edition.search_stats,
                "providers": dict(edition.providers),
                "cover": edition.cover["file"],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    _log_phase(
        "Export",
        output_started,
        {
            "date": now.date(),
            "stories": len(edition.items),
            "candidates": len(edition.candidates),
            "leads": len(edition.leads),
        },
    )


MIN_GRAM_OVERLAP = 8


def _reread(candidate):
    url = public_url(candidate["url"])
    if not url:
        return None
    body = article_body(url)
    excerpt = candidate["excerpt"]
    if len(body) < MIN_LEAD_TEXT_LEN or len(grams(body) & grams(excerpt)) < MIN_GRAM_OVERLAP:
        return None
    start = max(0, body.find(excerpt[:30]) - 160)
    return {
        "title": candidate["title"],
        "source": candidate["source"],
        "url": url,
        "feed": candidate["source"],
        "channel": candidate["channel"],
        "text": body[start : start + 2200],
        "published_on": candidate["date"],
        "detail": "article_read",
    }


def _replay(path: Path, day):
    previous = json.loads((path / "edition.json").read_text(encoding="utf-8"))
    if previous.get("date") != day.isoformat() or previous.get("demo", False):
        raise ValueError("Redrafting requires a live edition from today.")
    candidates = json.loads((path / "candidates.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(max_workers=6) as pool:
        leads = [r for r in pool.map(_reread, candidates[:30]) if r]
    history = None
    section = BeautifulSoup(previous["content"], "html.parser").select_one("section.history")
    if section:
        stamp = section.select_one("strong")
        date_match = (
            re.fullmatch(r"(公元前)?(\d+)年(\d+)月(\d+)日", stamp.get_text()) if stamp else None
        )
        if date_match:
            year = int(date_match[2]) * (-1 if date_match[1] else 1)
            month, day_of_month = int(date_match[3]), int(date_match[4])
            if (month, day_of_month) == (day.month, day.day) and year != 0 and year < day.year:
                history = OnThisDayEvent(
                    year,
                    str(stamp.next_sibling).lstrip("，"),
                )
    checks = [
        (
            "Same-day redraft",
            f"{len(candidates)} original candidates · {len(leads)} articles reread",
        )
    ]
    return checks, leads, history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date", type=date.fromisoformat, help="Build for the specified date at local midnight"
    )
    parser.add_argument("--redraft", type=Path, help="Re-read a same-day candidate archive")
    parser.add_argument("--story-history", type=Path, help="Selected stories from prior editions")
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "dist")
    options = parser.parse_args()

    now = datetime.now(CHINA)
    if options.date:
        day = options.date
        now = datetime.combine(day, time.min, CHINA)

    try:
        edition = build_edition(options, now)
        _stage("Export", _write_outputs, edition, now)
    except StageFailure:
        raise SystemExit(1) from None
    except Exception:
        logger.exception("Pipeline phase | failed")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
