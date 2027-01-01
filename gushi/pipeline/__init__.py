"""Main orchestration pipeline."""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time
from html import escape
from pathlib import Path
from time import monotonic
from typing import Any

from gushi.config import (
    CHINA,
    ISSUE_STORY_TARGET,
    LEAD_DETAIL_LABELS,
    MASTHEAD,
    ON_THIS_DAY_MAX_TOTAL_SECONDS,
    PROJECT_ROOT,
    SEARCH_MAX_TOTAL_SECONDS,
    validate_config,
)
from gushi.models.drafts import Draft
from gushi.models.leads import Lead, candidate_text, editorial_pool, model_candidates
from gushi.models.notices import Notice, confirmed_notices
from gushi.models.story_index import filter_new_leads
from gushi.providers.base import BaseProvider, ProviderStats
from gushi.providers.errors import strip_attempt_prefix
from gushi.providers.routing import create_route, validate_routes
from gushi.render import (
    issue_date,
    preview_html,
    random_cover,
    render_history,
    render_stories,
    wechat_html,
)
from gushi.services.cover import build_cover
from gushi.services.editorial import (
    EditorialAttempt,
    EditorialOutcome,
    draft_stories,
    prepare_drafts,
)
from gushi.services.normalize import normalize_leads
from gushi.services.search.discovery import find_news
from gushi.services.search.fallback import FallbackSearch
from gushi.services.search.merged import MERGED_SEARCH_PROMPT
from gushi.services.search.on_this_day import OnThisDayEvent, on_this_day_event
from gushi.services.sources import SourceCheck, collect, load_list, load_sources
from gushi.services.story_history import FILENAME, StoryIndex, previous, record, write_history_file
from gushi.utils import canonical_url
from gushi.utils.logging import get_logger
from gushi.utils.wechat_client import wake_proxy

SearchStats = dict[tuple[str, str], ProviderStats]


class StageFailure(RuntimeError):
    """Raised when a pipeline stage fails; carries the stage name."""

    def __init__(self, stage: str, cause: BaseException) -> None:
        self.stage = stage
        self.cause = cause
        super().__init__(f"{stage} phase failed: {cause}")


logger = get_logger("pipeline")


@dataclass
class PipelineOptions:
    date: date | None = None
    story_history: Path | None = None
    out: Path = field(default_factory=lambda: PROJECT_ROOT / "dist")


@dataclass
class EditionResult:
    items: list[Notice]
    model_items: list[Notice]
    selected: set[int]
    candidates: list[int]
    story_drafts: dict[int, Draft]
    search_stats: SearchStats
    checks: list[SourceCheck]
    leads: list[Lead]
    problems: list[str]
    history: OnThisDayEvent | None
    cover: dict
    headline: str
    article: str
    providers: Counter
    editorial_failed: bool
    duplicate_count: int
    records: list[dict]
    prior: list[dict]
    skipped_notices: int
    model_status: str
    audit: list[dict]
    out_dir: Path


def review_text(
    checks: list[SourceCheck],
    leads: list[Lead],
    problems: list[str],
    model_status: str,
    story_drafts: dict[int, Draft],
    selected: set[int],
    candidates: list[int],
) -> str:
    lines = ["# 采集与核对", "", model_status, "", "## 栏目状态", ""]
    for check in checks:
        lines.extend([f"{check.name} · {check.status}", ""])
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


def _load_confirmed(
    options: PipelineOptions, now: datetime
) -> tuple[list[Notice], list[str], StoryIndex, list[dict], int, list[dict]]:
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


def _close_sessions(providers: list[BaseProvider | None]) -> None:
    for p in providers:
        if p is not None:
            p.session.close()


def _run_search_phase(
    now: datetime,
    fixed_sources: list[dict],
    seen_stories: StoryIndex,
) -> tuple[list[SourceCheck], list[Lead], OnThisDayEvent | None, SearchStats, int]:
    checks: list[SourceCheck] = []
    leads: list[Lead] = []
    history = None
    news_stats: dict[str, int] = {}

    news_providers = create_route("news", max_total=SEARCH_MAX_TOTAL_SECONDS)
    history_providers = create_route("history", max_total=ON_THIS_DAY_MAX_TOTAL_SECONDS)

    try:
        history_search = FallbackSearch(
            history_providers[0],
            *history_providers[1:],
            fallback_on_empty=True,
            use_merged=False,
        )
        history = on_this_day_event(now.date(), history_search)

        # Primary route search first; if no route yields results, one merged
        # LLM search fallback built from the remaining route providers.
        news_search = FallbackSearch(
            news_providers[0],
            *news_providers[1:],
            fallback_on_empty=True,
            merged_search_prompt=MERGED_SEARCH_PROMPT,
        )
        leads = find_news(news_search, now.date(), stats=news_stats)
    finally:
        _close_sessions([*news_providers, *history_providers])

    search_stats = _collect_search_stats(*news_providers, *history_providers)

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
    skipped += news_stats.get("duplicates", 0)
    return checks, leads, history, search_stats, skipped


def _collect_search_stats(*providers: BaseProvider | None) -> SearchStats:
    search_stats: SearchStats = {}
    for provider in providers:
        if provider is None:
            continue
        for channel, stats in provider.stats.items():
            entry: ProviderStats = dict(stats)
            if provider.last_error:
                entry["error"] = provider.last_error
            search_stats[(provider.PROVIDER_NAME, channel)] = entry
    return search_stats


def _run_cover_phase(items: list[Notice], day: date, out_dir: Path) -> dict:
    urls = [item.url for item in items if item.url]
    return build_cover(urls, day, out_dir) or random_cover()


def _run_editorial_phase(
    leads: list[Lead], items: list[Notice], now: datetime
) -> tuple[EditorialOutcome, list[int], list[int]]:
    indices = model_candidates(leads, items)
    candidates = list(indices)
    pool = editorial_pool(leads, indices)
    outcome = prepare_drafts(leads, items, now.date(), pool)
    return outcome, pool, candidates


def _stage(name: str, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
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
    return strip_attempt_prefix(first)


def _search_summary(checks: list[SourceCheck], search_stats: SearchStats) -> str:
    grouped: dict[str, list[tuple[str, dict]]] = {}
    for (provider, channel), stats in search_stats.items():
        grouped.setdefault(provider, []).append((channel, stats))

    news_parts = []
    history_parts = []
    for provider, entries in grouped.items():
        hits = sum(stats.get("hits", 0) for _, stats in entries)
        errors = sum(stats.get("errors", 0) for _, stats in entries)
        channels = " ".join(
            f"{channel}={stats.get('hits', 0)}" for channel, stats in entries if channel
        )
        is_history = all(channel == "history" for channel, _ in entries)
        detail = f"{provider}={hits}"
        if channels and not is_history:
            detail += f" ({channels})"
        if errors:
            detail += f" errors={errors}"
            error = next((stats["error"] for _, stats in entries if stats.get("error")), "")
            if error:
                detail += f" ({_short_error(error)})"
        (history_parts if is_history else news_parts).append(detail)

    parts = []
    if news_parts:
        parts.append("news: " + " | ".join(news_parts))
    if history_parts:
        parts.append("history: " + " | ".join(history_parts))
    if checks:
        leads = sum(check.leads for check in checks)
        failed = sum(1 for check in checks if check.failed)
        details = [f"{leads} leads"]
        if failed:
            details.append(f"{failed} failed")
        parts.append(f"sources: {len(checks)} feeds ({', '.join(details)})")
    return " | ".join(parts) if parts else "no sources"


def _editorial_summary(drafts: dict[int, Draft], attempts: list[EditorialAttempt]) -> str:
    counts = Counter(draft["provider"] for draft in drafts.values())
    summary = (
        "provider=" + " ".join(f"{name}({count})" for name, count in counts.items())
        if counts
        else "provider=none"
    )
    failures: dict[str, list[str]] = {}
    for attempt in attempts:
        if attempt.drafted:
            continue
        failures.setdefault(attempt.provider, [])
        if attempt.status not in failures[attempt.provider]:
            failures[attempt.provider].append(attempt.status)
    if failures:
        details = "; ".join(
            f"{provider} ({', '.join(statuses)})" for provider, statuses in failures.items()
        )
        summary += f" fallback_reason={details}"
    return summary


def build_edition(options: PipelineOptions, now: datetime) -> EditionResult:
    fixed_sources = load_sources()
    items, problems, seen_stories, prior, skipped_notices, records = _load_confirmed(options, now)
    search_started = monotonic()
    checks, leads, history, search_stats, search_repeats = _stage(
        "Search", _run_search_phase, now, fixed_sources, seen_stories
    )
    total_errors = sum(s.get("errors", 0) for s in search_stats.values())
    news_hits = sum(
        s.get("hits", 0) for (_, channel), s in search_stats.items() if channel != "history"
    )
    history_hits = sum(
        s.get("hits", 0) for (_, channel), s in search_stats.items() if channel == "history"
    )
    source_leads = sum(check.leads for check in checks)
    duplicate_count = skipped_notices + search_repeats
    _log_phase(
        "Search",
        search_started,
        {
            "final_leads": len(leads),
            "news_hits": news_hits,
            "history_hits": history_hits,
            "source_leads": source_leads,
            "provider_errors": total_errors,
            "duplicates": duplicate_count,
        },
        _search_summary(checks, search_stats),
    )

    if not leads:
        raise RuntimeError("No leads available after search phase")

    # Normalize all leads via OpenRouter LLM + Kilo fallback so downstream
    # editorial processing always sees consistent structured records.
    # Any failure here aborts the build (no silent fallback to raw leads).
    before = len(leads)
    normalize_started = monotonic()
    leads, used_provider, normalize_fallback_reason = _stage("Normalize", normalize_leads, leads)
    normalize_summary = f"provider={used_provider}"
    if normalize_fallback_reason:
        normalize_summary += f" fallback_reason={normalize_fallback_reason}"
    _log_phase(
        "Normalize",
        normalize_started,
        {"leads_in": before, "leads_out": len(leads)},
        normalize_summary,
    )

    editorial_started = monotonic()
    outcome, pool, candidates = _stage("Editorial", _run_editorial_phase, leads, items, now)
    drafts, model_status = outcome.drafts, outcome.status
    draft_summary = _editorial_summary(drafts, outcome.attempts)
    _log_phase(
        "Editorial",
        editorial_started,
        {"candidates": len(candidates), "pool": len(pool), "story_drafts": len(drafts)},
        draft_summary,
    )
    model_items, selected = draft_stories(leads, drafts, items)

    if not items and not model_items:
        raise RuntimeError("Editorial drafting produced no stories")

    editorial_failed = bool(len(items) < ISSUE_STORY_TARGET and not model_items and pool)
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
    )


def _write_outputs(edition: EditionResult, now: datetime) -> None:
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

    if edition.items and not edition.editorial_failed:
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
                "search": {
                    f"{provider} {channel}": stats
                    for (provider, channel), stats in edition.search_stats.items()
                },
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
        },
    )


def main() -> None:
    validate_config()
    validate_routes()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date", type=date.fromisoformat, help="Build for the specified date at local midnight"
    )
    parser.add_argument("--story-history", type=Path, help="Selected stories from prior editions")
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "dist")
    args = parser.parse_args()
    options = PipelineOptions(date=args.date, story_history=args.story_history, out=args.out)

    now = datetime.now(CHINA)
    if options.date:
        day = options.date
        now = datetime.combine(day, time.min, CHINA)

    pipeline_started = monotonic()
    try:
        edition = build_edition(options, now)
        _stage("Export", _write_outputs, edition, now)
    except StageFailure:
        raise SystemExit(1) from None
    except Exception:
        logger.exception(
            "Pipeline | failed | date=%s | duration=%.2fs",
            now.date(),
            monotonic() - pipeline_started,
        )
        raise SystemExit(1) from None
    logger.info(
        "Pipeline | done | date=%s | duration=%.2fs | out=%s | problems=%d",
        now.date(),
        monotonic() - pipeline_started,
        options.out,
        len(edition.problems),
    )


if __name__ == "__main__":
    main()
